"""Ranking for the research feed: plain arithmetic, no agent judgement.

Built like Hacker News and Reddit "hot": time is the main force, reach only has to be decent.

    reach(item)   = sum over views, reposts, comments, likes of  weight * log10(1 + count / ref)
                    (ref = a typical good count for that platform, so platforms compare)
    quality(item) = reach / (reach + saturation)          a curve that flattens: past a point,
                    * min(1, reach / decency_floor)        10x the views is worth little more; below
                                                           the floor (too few eyes yet) it is cut hard
    fresh(item)   = (offset / (age_hours + offset)) ** gravity, and 0 past max_age_hours
                    (Hacker News' age decay, set so a post loses about two thirds of its weight in its
                    first 6 hours and is near zero after 3 days)
    topic score   = sum of the top 5 items' quality * fresh
                    * (1 + cross_platform_boost * (social platforms - 1))

So a story posted this morning with decent reach beats last week's giant, and a story still being
posted about today keeps its place, because each item is aged on its own.
"""
import math
from datetime import datetime, timezone

METRICS = ("views", "reposts", "comments", "likes", "bookmarks", "quotes", "top_reply_likes")
SOCIAL = {"x", "linkedin", "instagram", "reddit", "substack"}


def parse_time(s):
    if not s:
        return None
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def item_reach(item: dict, cfg: dict) -> float:
    refs = cfg.get("ref", {}).get(item.get("platform"), {})
    total = 0.0
    for m in METRICS:
        count = item.get(m)
        if count is None or m not in refs:
            continue
        total += cfg["weights"].get(m, 1.0) * math.log10(1 + count / refs[m])
    return total


def quality(reach: float, cfg: dict) -> float:
    """0 to 1. Flattens above the decency floor; drops fast below it. Always rises with reach."""
    if reach <= 0:
        return 0.0
    q = reach / (reach + cfg["saturation"])
    return q * min(1.0, reach / cfg["decency_floor"])


def freshness(age_hours: float, cfg: dict) -> float:
    if age_hours > cfg["max_age_hours"]:
        return 0.0
    off = cfg["fresh_offset_hours"]
    return (off / (age_hours + off)) ** cfg["gravity"]


def _age_hours(item: dict, now: datetime) -> float:
    t = parse_time(item.get("posted_at")) or parse_time(item.get("seen_at"))
    return max((now - t).total_seconds() / 3600, 0.0) if t else 24.0   # no time: a day old


def item_score(item: dict, cfg: dict, now: datetime) -> float:
    return quality(item_reach(item, cfg), cfg) * freshness(_age_hours(item, now), cfg)


def topic_score(items: list, cfg: dict, now: datetime) -> float:
    """Top 5 of each item's quality times its own freshness, boosted for each extra social platform.
    Freshness is per item, so a live story keeps its score when its first source is older."""
    if not items:
        return 0.0
    top = sorted((item_score(i, cfg, now) for i in items), reverse=True)[:5]
    n_social = max(1, len({i.get("platform") for i in items} & SOCIAL))
    return sum(top) * (1 + cfg["cross_platform_boost"] * (n_social - 1))


# ---------------------------------------------------------------- story score (platform fit)
# The feed's score. A topic is one news event in a running theme. Its score has parts, each 0 to 1, multiplied:
#
#   virality   the best few posts' quality, a post doing far more than its author's following boosted
#   audience   how much this reader wants it (the judge's interest, 0 to 10, against About you; days judged
#              before that have an audience, 0 to 3). Raised to audience_power, then weighed with virality as
#              a geometric mean, so it can never lift a story nobody engaged with (virality 0 -> 0)
#   freshness  from the age of the news event, against a window for its kind, stretched per platform;
#              raised to fresh_weight, so it counts more than the other parts (latest news matters most)
#   angle      1 with a usable angle, else angle_missing (to the bottom)
#   references how many separate authors and sites carry it; a hoax is 0
#   momentum   growth measured in the run's last round, against the same platform only (1 when unmeasured)
#
# The score for a platform is 0 when the story doesn't fit that platform.

FIT_PLATFORMS = ("x", "linkedin", "instagram")


def outlier_boost(item: dict, cfg: dict) -> float:
    """A breakout: a post seen by many times what its author usually gets. Best measure: the account's
    usual (median) views on its recent posts (`author_views`), a breakout from baseline_from times that
    (last30days and Vyral both use 2 to 4 times). Else views against followers, from from_ratio.
    Neither known: no boost."""
    o = cfg.get("outlier", {})
    v = item.get("views")
    if v is None:
        return 0.0
    base, f = item.get("author_views"), item.get("followers")
    if base and base > 0:
        ratio, start = v / base, o.get("baseline_from", 2.0)
    elif f and f > 0:
        ratio, start = v / f, o.get("from_ratio", 1.0)
    else:
        return 0.0
    if ratio <= start:
        return 0.0
    return min(o.get("max_boost", 0.5), math.log10(ratio / start) / 2)


def trending(items: list, cfg: dict) -> dict:
    """How high and how long a story stayed on platforms' own trending lists (X's Today's News,
    LinkedIn News, a subreddit's top of the day), after TrendRadar: 0.6 x how high it sat (position 1
    is best, 10 or lower counts as the bottom), 0.3 x how many separate checks found it (10 or more
    count in full), 0.1 x the share of those checks with it in the top `top`. 0 to 1; 0 when never
    on a list. Returns {"score", "lists"}."""
    t = cfg.get("trending", {})
    cap, top = t.get("positions", 10), t.get("top", 5)
    seen = {}
    for i in items:
        for tag in i.get("trending") or []:
            parts = str(tag).split(":")
            if len(parts) < 3 or not parts[1].isdigit():
                continue
            key = (parts[0], ":".join(parts[2:]))
            pos = int(parts[1])
            seen[key] = min(pos, seen.get(key, pos))       # one check, its best position
    if not seen:
        return {"score": 0.0, "lists": []}
    ranks = list(seen.values())
    high = sum((cap + 1 - min(r, cap)) / cap for r in ranks) / len(ranks)
    often = min(len(ranks), cap) / cap
    hot = sum(1 for r in ranks if r <= top) / len(ranks)
    w = t.get("weights", {"position": 0.6, "checks": 0.3, "top": 0.1})
    score = w["position"] * high + w["checks"] * often + w["top"] * hot
    return {"score": max(0.0, min(1.0, score)), "lists": sorted({k[0] for k in seen})}


def virality(items: list, cfg: dict, now: datetime) -> float:
    """Mean of the best `best_items` posts' quality, skipping posts that were already more than
    max_age_hours old when they were found (posts with no time count). Age against now is the job of
    freshness, so an earlier day's feed keeps its virality. Researching a story more adds posts, never score."""
    qs = []
    for i in items:
        t = parse_time(i.get("posted_at"))
        found = min(parse_time(i.get("seen_at")) or now, now)
        if t and (found - t).total_seconds() / 3600 > cfg["max_age_hours"]:
            continue
        q = quality(item_reach(i, cfg), cfg) * (1 + outlier_boost(i, cfg))
        qs.append(min(q, 1.0))
    best = sorted(qs, reverse=True)[:cfg.get("best_items", 3)]
    if not best:
        return 0.0
    v = sum(best) / len(best)
    n_social = max(1, len({i.get("platform") for i in items} & SOCIAL))
    return min(1.0, v * (1 + cfg["cross_platform_boost"] * (n_social - 1)) / (1 + cfg["cross_platform_boost"]))


def event_time(topic: dict, items: list):
    """When the news happened: the judge's event_at, else the earliest post time, else the earliest
    time we found one of its posts."""
    t = parse_time(topic.get("event_at"))
    if t:
        return t
    for field in ("posted_at", "seen_at"):
        ts = [x for x in (parse_time(i.get(field)) for i in items) if x]
        if ts:
            return min(ts)
    return None


def measured(items: list, cfg: dict) -> bool:
    """Whether any post shows a count we can weigh (a page from the web has none)."""
    return any(i.get(m) is not None and m in cfg.get("ref", {}).get(i.get("platform"), {})
               for i in items for m in METRICS)


def window_hours(kind: str, platform: str, cfg: dict) -> float:
    w = cfg["windows_hours"].get(kind or "", cfg["windows_hours"]["default"])
    return w * cfg["platform_lifespan"].get(platform, 1.0)


def event_freshness(age_hours: float, kind: str, platform: str, cfg: dict) -> float:
    """1 when new, a half at the end of the window, about a ninth at two windows."""
    w = window_hours(kind, platform, cfg)
    return 1.0 / (1.0 + (max(age_hours, 0.0) / w) ** cfg.get("fresh_shape", 3))


def phase(topic: dict, items: list, cfg: dict, now: datetime):
    """Where a story sits between news and evergreen, and the time its age counts from.

    news        a recent event (up to resurge.min_age_days old): age from the event, so follow-up
                talk about it never makes it fresh again
    evergreen   judged evergreen (still useful, still shared): age from its newest strong post,
                with the evergreen window
    news_again  evergreen, or an event older than resurge.min_age_days, that many people are talking
                about right now: buzz (the virality of posts from the last resurge.hours, by at least
                resurge.min_authors separate authors) at least resurge.min_buzz. Age from the newest
                strong post, with the window of resurge.window_kind.
    An old event with little talk is news that has faded.
    Returns (phase, buzz, time the age counts from)."""
    r = cfg.get("resurge", {})
    t = event_time(topic, items)
    kind = topic.get("kind")
    old = t is not None and (now - t).total_seconds() / 86400 > r.get("min_age_days", 14)
    if kind != "evergreen" and not old:
        return "news", 0.0, t
    hours = r.get("hours", 48)
    wave = []
    for i in items:
        p = parse_time(i.get("posted_at"))
        found = min(parse_time(i.get("seen_at")) or now, now)
        if p and (found - p).total_seconds() / 3600 <= hours and (t is None or p > t):
            wave.append(i)
    authors = {(i.get("platform"), (i.get("handle") or i.get("author") or "").lower()) for i in wave}
    buzz = virality(wave, cfg, now) if wave else 0.0
    later = [i for i in items if parse_time(i.get("posted_at")) and (t is None or parse_time(i["posted_at"]) > t)]
    strong = [parse_time(i["posted_at"]) for i in later
              if quality(item_reach(i, cfg), cfg) >= r.get("post_quality", 0.3)]
    newest = max(strong) if strong else None
    if buzz >= r.get("min_buzz", 0.3) and len(authors) >= r.get("min_authors", 3):
        return "news_again", buzz, newest or max(parse_time(i["posted_at"]) for i in wave)
    if kind == "evergreen":
        return "evergreen", buzz, newest or t
    return "news", buzz, t


def live_talk(items: list, cfg: dict, now: datetime) -> float:
    """The virality of posts from the last live_hours before now, by at least 2 separate authors."""
    h = cfg.get("live_hours", 48)
    recent = [i for i in items if parse_time(i.get("posted_at"))
              and 0 <= (now - parse_time(i["posted_at"])).total_seconds() / 3600 <= h]
    if len({(i.get("platform"), (i.get("handle") or i.get("author") or "").lower()) for i in recent}) < 2:
        return 0.0
    return virality(recent, cfg, now)


def grade(raw: float, cfg: dict) -> float:
    """Relevance for people to read, 0 to 1, on a log scale: with decades 5, every 0.2 lower is ten
    times less relevant. Keeps the order of the raw score."""
    if not raw or raw <= 0:
        return 0.0
    d = cfg.get("grade", {}).get("decades", 5)
    return max(0.0, min(1.0, 1 + math.log10(raw) / d))


def references(items: list) -> int:
    """Separate sources: distinct authors on social platforms, distinct sites on the web."""
    seen = set()
    for i in items:
        p = i.get("platform")
        if p in ("web", "rss", "newsletter", "substack"):
            try:
                from urllib.parse import urlsplit
                host = urlsplit(i.get("url") or "").netloc.lower().removeprefix("www.")
            except ValueError:
                host = ""
            key = ("site", host or i.get("author"))
        else:
            key = (p, (i.get("handle") or i.get("author") or i.get("url") or "").lower())
        if key[1]:
            seen.add(key)
    return len(seen)


def wanted(topic: dict):
    """How much the reader wants it, 0 to 1, or None when it isn't judged yet."""
    for key, top in (("interest", 10), ("audience", 3)):
        if topic.get(key) is not None:
            return max(0, min(top, int(topic[key]))) / top
    return None


def story_parts(topic: dict, items: list, cfg: dict, now: datetime, typical: dict = None) -> dict:
    """Every part of the score, for the card's popup and for ranking. A part that can't be measured
    takes the day's typical (median) value from `typical`, and is listed in "estimated"."""
    typical = typical or {}
    estimated = []
    if measured(items, cfg) or "virality" not in typical:
        v = virality(items, cfg, now)
    else:
        v, _ = typical["virality"], estimated.append("virality")
    a = wanted(topic)
    if a is None:
        a = typical.get("audience", cfg.get("audience_unknown", 0.67))
        estimated.append("audience")
    a = a ** cfg.get("audience_power", 1.0)         # >1: a loosely related story sinks further
    angle = topic.get("angle")
    g = 1.0 if angle is None or str(angle).strip() else cfg["angle_missing"]   # None: not judged yet
    n = references(items)
    r = cfg["references"][str(min(n, 3))] if n else cfg["references"]["1"]
    conf = topic.get("confidence") or "confirmed"
    r *= cfg["confidence"].get(conf, 1.0)
    m = topic.get("momentum") or 1.0
    live = live_talk(items, cfg, now)
    m *= 1 + cfg.get("live_boost", 0.0) * live      # people talking about it in the last hours
    tr = trending(items, cfg)
    tf = 1 + cfg.get("trending", {}).get("boost", 0.0) * tr["score"]   # the platforms themselves picked it
    ph, buzz, t = phase(topic, items, cfg, now)
    if t:
        age = (now - t).total_seconds() / 3600
    else:
        age = typical.get("age_hours", 24.0)
        estimated.append("age")
    kind = topic.get("kind")
    if ph == "news_again":
        kind = cfg.get("resurge", {}).get("window_kind", "opinion")
    fresh = {p: event_freshness(age, kind, p, cfg) for p in FIT_PLATFORMS}
    core = math.sqrt(v * a)
    if ph == "evergreen":
        core *= cfg.get("evergreen_factor", 1.0)     # evergreen fills gaps; today's news comes first
    fit = topic.get("fit")
    per = {}
    for p in FIT_PLATFORMS:
        fits = fit is None or bool((fit or {}).get(p))      # not judged yet: counts for all
        per[p] = core * fresh[p] ** cfg.get("fresh_weight", 1.5) * g * r * m * tf if fits else 0.0
    return {"virality": v, "audience": a, "interest": topic.get("interest"), "angle": g, "references": n, "reference_factor": r,
            "confidence": conf, "momentum": m, "age_hours": age, "freshness": fresh,
            "trending": tr["score"], "trend_factor": tf, "trend_lists": tr["lists"],
            "phase": ph, "buzz": buzz, "live": live, "estimated": estimated,
            "window": {p: window_hours(kind, p, cfg) for p in FIT_PLATFORMS}, "aged_from": t.isoformat() if t else None,
            "platform": per, "score": max(per.values()) if per else 0.0}
