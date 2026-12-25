"""Research feed data layer: the day's pool, topics, feed, and the cards built from them."""
import fcntl
import hashlib
import json
import os
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from . import rank

CODE_ROOT = Path(__file__).resolve().parents[2]
# Everything collected lives outside this repo, so the repo can stay public.
ROOT = Path(os.environ.get("FEED_DATA") or CODE_ROOT.parent / "scrollsitter-data").expanduser().resolve()

ITEM_FIELDS = ["id", "url", "platform", "kind", "author", "handle", "followers",
               "posted_at", "seen_at", "views", "likes", "reposts", "comments",
               "title", "text", "transcript", "shot", "topics", "links", "source",
               "crop", "shot_check", "summary", "bookmarks", "history", "measured_at",
               "quotes", "top_reply_likes", "author_views", "trending"]
SHOT_FIELDS = ("shot", "crop", "shot_check")
COUNTS = ("views", "likes", "reposts", "comments", "bookmarks", "quotes", "top_reply_likes")
DROP_PARAMS = {"ref", "s", "t"}


def _root(root):
    return Path(root) if root else ROOT


def _today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def item_id(url: str) -> str:
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
         if not k.startswith("utm_") and k not in DROP_PARAMS]
    norm = urlunsplit((p.scheme, p.netloc.lower(), p.path.rstrip("/"), urlencode(q), ""))
    return hashlib.sha1(norm.encode()).hexdigest()[:12]


DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def check_day(day) -> str:
    """A day is YYYY-MM-DD and nothing else, so no day can point outside research/days/."""
    if not isinstance(day, str) or not DAY_RE.match(day):
        raise ValueError(f"a day is YYYY-MM-DD: {str(day)[:40]!r}")
    return day


def day_dir(day=None, root: Path = None) -> Path:
    d = _root(root) / "research" / "days" / check_day(day or _today())
    (d / "shots").mkdir(parents=True, exist_ok=True)
    (d / "reels").mkdir(parents=True, exist_ok=True)
    return d


def _read_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    os.replace(tmp, path)


@contextmanager
def _lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _union(a, b):
    out = list(a or [])
    out += [x for x in (b or []) if x not in out]
    return out


def _merge(old: dict, new: dict) -> dict:
    out = dict(old)
    for k in ("topics", "links", "trending"):
        out[k] = _union(old.get(k), new.get(k))
    for k in COUNTS:
        vals = [v for v in (old.get(k), new.get(k)) if v is not None]
        out[k] = max(vals) if vals else None
    for k in ITEM_FIELDS:
        if k in ("topics", "links", "trending", "history", *COUNTS):
            continue
        if out.get(k) in (None, "") and new.get(k) not in (None, ""):
            out[k] = new[k]
    return out


def _remeasure(old: dict, new: dict) -> dict:
    """The momentum round re-opened this post: keep the earlier counts as a snapshot, take the new ones."""
    out = dict(old)
    snap = {"at": old.get("measured_at") or old.get("seen_at"), **{k: old.get(k) for k in COUNTS}}
    if any(snap[k] is not None for k in COUNTS):
        out["history"] = (list(old.get("history") or []) + [snap])[-10:]
    for k in COUNTS:
        if new.get(k) is not None:
            out[k] = new[k]
    out["measured_at"] = new.get("seen_at") or datetime.now(timezone.utc).isoformat()
    return out


def _normalise(item: dict) -> dict:
    out = {k: item.get(k) for k in ITEM_FIELDS}
    out["id"] = item_id(item["url"])
    out["topics"] = list(item.get("topics") or [])
    out["links"] = list(item.get("links") or [])
    out["trending"] = [t for t in (item.get("trending") or []) if isinstance(t, str)][:50]
    if not out.get("seen_at"):
        out["seen_at"] = datetime.now(timezone.utc).isoformat()
    return out


def _pool_path(day, root):
    return day_dir(day, root) / "pool.jsonl"


def _read_pool(path):
    pool = {}
    try:
        for line in Path(path).read_text().splitlines():
            if line.strip():
                it = json.loads(line)
                pool[it["id"]] = it
    except OSError:
        pass
    return pool


def add_items(day: str, items: list, root: Path = None, mode: str = None) -> int:
    """Add or merge items. mode "discovery" (list-mode captures) keeps no shot: a list shot can show a
    neighbouring post or an ad. mode "lead" (capture.mjs item on the permalink) replaces any older
    shot, and the new shot waits for its check."""
    if mode not in (None, "discovery", "lead", "momentum"):
        raise ValueError("mode is discovery, lead or momentum")
    path = _pool_path(day, root)
    with _lock(path):
        pool = _read_pool(path)
        new = 0
        for raw in items:
            it = _normalise(raw)
            if mode == "momentum" and it["id"] in pool:
                pool[it["id"]] = _remeasure(pool[it["id"]], it)
                continue
            if mode == "discovery":
                if not (it.get("text") or it.get("title") or "").strip():
                    continue          # an empty page (capture's no-items fallback) tells us nothing
                for k in SHOT_FIELDS:
                    it[k] = None
            else:
                it["shot_check"] = None
            if it["id"] in pool:
                old = pool[it["id"]]
                if mode == "lead" and it.get("shot"):
                    old = {**old, "shot": None, "crop": None, "shot_check": None}
                pool[it["id"]] = _merge(old, it)
                if pool[it["id"]].get("shot") != old.get("shot"):
                    pool[it["id"]]["shot_check"] = None     # a new shot waits for its own check
            else:
                pool[it["id"]] = it
                new += 1
        tmp = path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in pool.values()))
        os.replace(tmp, path)
    return new


def load_pool(day: str, root: Path = None) -> dict:
    return _read_pool(_pool_path(day, root))


def save_topics(day: str, topics: list, root: Path = None):
    d = day_dir(day, root)
    with _lock(d / "topics.json"):
        _write_json(d / "topics.json", topics)


def load_topics(day: str, root: Path = None) -> list:
    return _read_json(day_dir(day, root) / "topics.json", [])


def config(name: str, default, root=None):
    """A settings file: the data folder's own config/<name> if it has one, else this repo's default."""
    mine = _root(root) / "config" / name
    return _read_json(mine if mine.is_file() else CODE_ROOT / "config" / name, default)


def _cfg(root=None):
    return config("research-ranking.json", {}, root)


def _measure_growth(item: dict, since, cfg: dict):
    """Relative growth per hour between the item's last snapshot (taken this run) and now, or None."""
    hist = item.get("history") or []
    if not hist or not item.get("measured_at"):
        return None
    snap = hist[-1]
    t0, t1 = rank.parse_time(snap.get("at")), rank.parse_time(item.get("measured_at"))
    if not t0 or not t1 or (since and t0 < since):
        return None                                   # never compare across runs
    hours = (t1 - t0).total_seconds() / 3600
    if hours * 60 < cfg["momentum"]["min_minutes"]:
        return None
    for keys in (("views",), ("likes", "reposts", "comments", "bookmarks")):
        a = sum(snap.get(k) or 0 for k in keys)
        b = sum(item.get(k) or 0 for k in keys)
        if a or b:
            return max(0.0, (b - a) / max(a, 1)) / hours
    return None


def _momentum(pool: dict, topics: list, cfg: dict, started) -> dict:
    """Per topic: {factor, fading, revived} from the momentum round. Growth is ranked against other
    posts on the same platform only (a Substack post always grows slower than an X post)."""
    since = rank.parse_time(started)
    growth = {}
    for iid, it in pool.items():
        g = _measure_growth(it, since, cfg)
        if g is not None:
            growth[iid] = (it.get("platform"), g)
    by_p = {}
    for p, g in growth.values():
        by_p.setdefault(p, []).append(g)
    def pct(p, g):
        vals = sorted(by_p[p])
        return 0.5 if len(vals) < 2 else sum(1 for v in vals if v < g) / (len(vals) - 1)
    m = cfg["momentum"]
    out = {}
    for t in topics:
        mine = [growth[i] for i in t.get("item_ids", []) if i in growth]
        if not mine:
            continue
        best = max(pct(p, g) for p, g in mine)
        out[t["id"]] = {"factor": m["min"] + (m["max"] - m["min"]) * best,
                        "fading": all(g < m["fading_below"] for _, g in mine),
                        "revived": best >= m["revive_percentile"] and any(g >= m["fading_below"] for _, g in mine)}
    return out


def _earlier_feeds(day: str, root) -> list:
    """Every earlier day's feed entries, newest day first: (day, entry)."""
    out = []
    for d in _feed_days(root):
        if d < day:
            out += [(d, e) for e in _read_json(day_dir(d, root) / "feed.json", [])]
    return out


def _repeat_of(t: dict, earlier: list):
    """The earlier card this story repeats: the judge's same_as, the same id, or most of the same posts."""
    ids = set(t.get("item_ids") or [])
    if t.get("same_as") and any(f"{d}:{e['id']}" == t["same_as"] for d, e in earlier):
        return t["same_as"]
    for d, e in earlier:
        if e["id"] == t["id"]:
            return f"{d}:{e['id']}"
        theirs = set(e.get("item_ids") or [])
        if ids and theirs and len(ids & theirs) >= 0.5 * min(len(ids), len(theirs)):
            return f"{d}:{e['id']}"
    return None


def _order_for(entries: list, p: str, cfg: dict) -> list:
    """One platform's order: score for that platform, a small nudge against stacking one kind of story,
    and evergreen kept to its share of every prefix."""
    pool = sorted((e for e in entries if e["parts"]["platform"].get(p, 0) > 0),
                  key=lambda e: -e["parts"]["platform"][p])
    nudge, share = cfg.get("type_nudge", 0), cfg.get("evergreen_share", 0.3)
    out, kinds, ever = [], {}, 0
    while pool:
        def adj(e):
            return e["parts"]["platform"][p] * (1 - nudge) ** kinds.get(e.get("kind"), 0)
        pool.sort(key=lambda e: -adj(e))
        pick = pool[0]
        if pick.get("kind") == "evergreen" and (ever + 1) > share * (len(out) + 1):
            news = next((e for e in pool if e.get("kind") != "evergreen"), None)
            pick = news or pick
        pool.remove(pick)
        out.append(pick)
        kinds[pick.get("kind")] = kinds.get(pick.get("kind"), 0) + 1
        ever += pick.get("kind") == "evergreen"
    return out


JUDGED = ("theme", "kind", "event_at", "fit", "interest", "audience", "angle", "new_to_add", "feeling", "goal",
          "confidence", "asks")


def _median(xs: list):
    xs = sorted(xs)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


def _typical(topics: list, pool: dict, cfg: dict, now: datetime) -> dict:
    """The day's median virality, audience fit and age, from the stories where they're known."""
    vs, auds, ages = [], [], []
    for t in topics:
        items = [pool[i] for i in t.get("item_ids", []) if i in pool]
        if not items:
            continue
        if rank.measured(items, cfg):
            vs.append(rank.virality(items, cfg, now))
        if rank.wanted(t) is not None:
            auds.append(rank.wanted(t))
        ev = rank.event_time(t, items)
        if ev:
            ages.append((now - ev).total_seconds() / 3600)
    # a day read only from news sites has no counts at all: a usual day's value, or every story scores 0
    out = {"virality": _median(vs) if vs else cfg.get("virality_unknown", 0.28), "audience": _median(auds), "age_hours": _median(ages)}
    return {k: v for k, v in out.items() if v is not None}


def scored_at(root: Path = None, day: str = None):
    """The moment a day's stories are scored against: that day's research run, not the clock. It's
    the day's run.json `ended`, or, while its run is going, the newest post it has found (seen_at).
    So each day's feed is an edition, ranked as it stood when its run finished. Without `day`: the
    latest run of any day."""
    best = None
    for day in ([day] if day else sorted(set(_feed_days(root) + [_today()]))):
        d = day_dir(day, root)
        times = [rank.parse_time(_read_json(d / "run.json", {}).get("ended"))]
        if (d / "pool.jsonl").is_file():
            times += [rank.parse_time(i.get("seen_at")) for i in load_pool(day, root).values()]
        for t in times:
            if t and (best is None or t > best):
                best = t
    return best


def build_feed(day: str, limit: int = None, root: Path = None, now: datetime = None) -> list:
    """Score every topic of the day (rank.story_parts) and write feed.json. Nothing is dropped except
    a judged hoax or an off-audience story (kept, hidden). Stories already in an earlier day's feed are
    repeats ("seen before") and sort below every new story, unless the momentum round shows them
    climbing again. Every run of the same day merges into one feed, ranked by score. Each platform gets its own order; a story under the bar
    for a platform is marked so. `limit` is unused (each platform keeps every story that fits)."""
    clock = now or datetime.now(timezone.utc)          # when this build happened ("added")
    now = now or min(scored_at(root, day) or clock, clock)  # freshness is measured at this day's run
    cfg = _cfg(root)
    pool = load_pool(day, root)
    d = day_dir(day, root)
    with _lock(d / "topics.json"):
        old = {e["id"]: e for e in _read_json(d / "feed.json", [])}
        topics = load_topics(day, root)
        started = _read_json(d / "run.json", {}).get("started")
        moves = _momentum(pool, topics, cfg, started)
        earlier = _earlier_feeds(day, root)
        themes = {}
        for dd, e in earlier:
            if e.get("theme"):
                themes.setdefault(e["theme"], []).append({"id": e["id"], "day": dd, "headline": e["headline"]})
        now_iso, entries = clock.isoformat(), []
        typical = _typical(topics, pool, cfg, now)
        for t in topics:
            items = [pool[i] for i in t.get("item_ids", []) if i in pool]
            if not items:
                continue
            mo = moves.get(t["id"], {})
            parts = rank.story_parts({**t, "momentum": mo.get("factor")}, items, cfg, now, typical)
            seen = [i.get("posted_at") or i.get("seen_at") for i in items]
            seen = [x for x in seen if x]
            prev = old.get(t["id"], {})
            added = prev.get("added") or now_iso
            repeat = _repeat_of(t, earlier)
            if parts["phase"] == "news_again":
                repeat = None                       # a new wave of talk: it's news again, not a repeat
            if mo.get("revived"):
                repeat = None
            e = {"id": t["id"], "headline": t["headline"],
                 "score": float(f"{parts['score']:.4g}"), "prev_score": prev.get("score"),
                 "platforms": sorted({i["platform"] for i in items if i.get("platform")}),
                 "first_seen": min(seen) if seen else None, "lead_id": t.get("lead_id"),
                 "item_ids": t.get("item_ids", []), "research_md": t.get("research_md") or prev.get("research_md"),
                 "added": added, "repeat_of": repeat, "fading": bool(mo.get("fading")),
                 "hidden": parts["confidence"] == "hoax" or rank.wanted(t) == 0,
                 "parts": {k: (round(v, 4) if isinstance(v, float) else
                               {p: round(x, 4) for p, x in v.items()} if isinstance(v, dict) else v)
                           for k, v in parts.items()},
                 **{k: t.get(k) for k in JUDGED}}
            mine = [x for x in themes.get(t.get("theme"), []) if t.get("theme")]
            same_day = [{"id": o["id"], "day": day, "headline": o["headline"]} for o in topics
                        if t.get("theme") and o["id"] != t["id"] and o.get("theme") == t.get("theme")
                        and (rank.parse_time(o.get("event_at")) or now) < (rank.parse_time(t.get("event_at")) or now)]
            e["earlier"] = (same_day + mine)[:5]
            entries.append(e)
        mapped = {e["id"] for e in entries}
        for oid, o in old.items():          # merged away or no posts left: the card stays, as shown before
            if oid not in mapped:
                o = {**o, "hidden": bool(o.get("hidden"))}
                if (o.get("repeat_of") or "").startswith(f"{day}:"):
                    o["repeat_of"] = None             # an earlier run of the same day is not a repeat
                o.setdefault("repeat_of", None)
                entries.append(o)
        live = [e for e in entries if not e["hidden"] and e.get("parts")]
        bar = cfg.get("bar", 0)
        for p in FIT_PLATFORMS:
            for n, e in enumerate(_order_for(live, p, cfg), 1):
                e.setdefault("fit_rank", {})[p] = n
                e.setdefault("below_bar", {})[p] = e["parts"]["platform"][p] < bar
        entries.sort(key=lambda e: (e["hidden"], bool(e["repeat_of"]), -(e.get("score") or 0)))
        for n, e in enumerate(entries, 1):
            e["rank"] = n
            e.setdefault("fit_rank", {})
            e.setdefault("below_bar", {})
        _write_json(d / "feed.json", entries)
    return entries


def platform_counts(feed: list) -> dict:
    """Per platform: stories that fit and clear the bar, and how many fit at all."""
    out = {}
    for p in FIT_PLATFORMS:
        fits = [e for e in feed if not e.get("hidden") and e.get("parts") and (e.get("fit") is None or p in e["fit"])]
        out[p] = {"above_bar": sum(1 for e in fits if p in (e.get("fit_rank") or {})
                                   and not (e.get("below_bar") or {}).get(p)), "fit": len(fits)}
    return out


def _count(n):
    if n >= 1e6:
        return f"{n / 1e6:.1f}".removesuffix(".0") + "M"
    if n >= 1e3:
        return f"{n / 1e3:.1f}".removesuffix(".0") + "K"
    return str(int(n))


def _age(posted_at, now):
    t = rank.parse_time(posted_at)
    if not t:
        return ""
    h = max((now - t).total_seconds() / 3600, 0)
    if h < 1:
        return f"{int(h * 60)}m"
    if h < 48:
        return f"{int(h)}h"
    return f"{int(h // 24)}d"


def _stats(item, now):
    parts = []
    if item.get("views") is not None:
        parts.append(_count(item["views"]))
    age = _age(item.get("posted_at"), now)
    if age:
        parts.append(age)
    return " · ".join(parts)


def _shot_name(shot):
    """Basename of a safe shot path (bare name or shots/x.png), else None."""
    if not shot or not isinstance(shot, str):
        return None
    p = Path(shot)
    if p.is_absolute() or ".." in p.parts or shot.startswith(("/", "\\")):
        return None
    return p.name or None


def _has_shot(day, item, root):
    name = _shot_name(item.get("shot"))
    return bool(name) and (day_dir(day, root) / "shots" / name).is_file()


def shotless(day: str, top: int = 30, root: Path = None) -> list:
    """(topic id, page to photograph) for the best `top` stories that no card can show yet: none of their
    items has a picture. Social posts are left to the platform's own recapture."""
    pool, out = load_pool(day, root), []
    entries = sorted(_read_json(day_dir(day, root) / "feed.json", []), key=lambda e: e.get("rank") or 0)
    for e in [e for e in entries if not e.get("hidden")][:top]:
        items = [pool[i] for i in e.get("item_ids", []) if i in pool]
        page = next((i for i in items if i.get("platform") in ("web", "rss") and _safe_url(i.get("url"))
                     and i.get("shot_check") != "bad"), None)
        if page and not any(_has_shot(day, i, root) for i in items):
            out.append((e["id"], page["url"]))
    return out


def _safe_url(url):
    """Only http(s) links reach the page; javascript:, data: and the like give no link."""
    url = (url or "").strip()
    return url if url.lower().startswith(("http://", "https://")) else ""


# Platform names reach the page as icon ids and attributes; only these known ones are passed on.
KNOWN_PLATFORMS = ("x", "linkedin", "instagram", "reddit", "substack", "web", "rss", "newsletter", "github")


def _plats(values):
    return [p for p in (values or []) if p in KNOWN_PLATFORMS]


def _link(item):
    return _safe_url(item.get("url"))


def _platform_links(items, cfg):
    """Per platform, the permalink of the topic's most-reached item there (no '#' list fallbacks)."""
    best = {}
    for it in items:
        p, url = it.get("platform"), _safe_url(it.get("url"))
        if p not in KNOWN_PLATFORMS or not url or "#" in url:
            continue
        r = rank.item_reach(it, cfg)
        if p not in best or r > best[p][0]:
            best[p] = (r, url)
    return {p: u for p, (r, u) in sorted(best.items())}


HISTORY_META = ("at", "by", "ask", "style", "instruction", "reverted_from", "verdict")


def _meta(history):
    """The history the page lists: who, when, why; no texts or session ids (GET /api/history has those)."""
    return [{k: h.get(k) for k in HISTORY_META if k in h} for h in history or []]


def _drafts(entry):
    out = {}
    for p, d in (entry.get("drafts") or {}).items():
        if p not in KNOWN_PLATFORMS:
            continue
        out[p] = {"text": d.get("text"), "created_at": d.get("created_at"), "verdict": d.get("verdict"),
                  "history": _meta(d.get("history"))}
    return out


def _rising(entry):
    prev, score = entry.get("prev_score"), entry.get("score")
    return bool(prev and score is not None and prev > 0 and score >= prev * 1.2)


def _topic_card(day, topic_id, headline, platforms, item_ids, lead_id, research_md,
                root, now, actions, drafts=None, pools=None, shotless=False):
    """A card for the page. One with no usable shot is dropped, unless `shotless` (Saved): a saved
    card and its drafts stay, with an empty shot_url, when the shots aren't on this Mac."""
    if pools is None:
        pools = {}
    if day not in pools:
        pools[day] = load_pool(day, root)
    pool = pools[day]
    ids = list(item_ids)
    if lead_id in ids:
        ids.remove(lead_id)
        ids.insert(0, lead_id)
    items = [pool[i] for i in ids if i in pool]
    shot_items = [i for i in items if _has_shot(day, i, root)]
    if not shot_items and not shotless:
        return None
    lead = shot_items[0] if shot_items else (items[0] if items else {})
    card = {
        "id": topic_id,
        "shot_url": f"/shots/{day}/{_shot_name(lead['shot'])}" if shot_items else "",
        "headline": headline,
        "link": _link(lead),
        "stats": _stats(lead, now),
        "views": lead.get("views"),
        "views_label": _count(lead["views"]) if lead.get("views") is not None else None,
        "age": _age(lead.get("posted_at"), now) or None,
        "platforms": _plats(platforms),
        "platform_links": _platform_links(items, _cfg(root)),
        "back_md": research_md,
        "related": [{"shot_url": f"/shots/{day}/{_shot_name(i['shot'])}", "link": _link(i),
                     "headline": i.get("title") or i.get("author") or ""}
                    for i in shot_items[1:]],
        "research_history": _meta(_research_log(day, root, pools).get(topic_id)),
        "actions": actions,
        "meta": {"day": day},
    }
    if drafts is not None:
        card["drafts"] = drafts
    return card


def _find_saved_topic(day, card_id, root):
    for t in load_topics(day, root):
        if t["id"] == card_id:
            return t
    return None


# ---------------------------------------------------------------- profiles
# Each reader has research/profiles/<slug>/: profile.json, saved.json, follows.json
# ({suggestion id: followed|skip}) and seen.json ({"<day>:<card id>": time}). The follow
# suggestions themselves (research/follows.json) stay shared.

PROFILE_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$")
COLORS = ["#3E8E86", "#7C6FC4", "#C27C5A", "#4F7FB8", "#B0677F", "#6E8F4E"]


def _profiles_dir(root):
    return _root(root) / "research" / "profiles"


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:32].strip("-")


def profile_dir(slug, root: Path = None) -> Path:
    """The folder of an existing profile; ValueError for anything that isn't one."""
    if not isinstance(slug, str) or not PROFILE_RE.match(slug):
        raise ValueError("unknown profile")
    d = _profiles_dir(root) / slug
    if not (d / "profile.json").is_file():
        raise ValueError("unknown profile")
    return d


def list_profiles(root: Path = None) -> list:
    base = _profiles_dir(root)
    out = []
    if base.is_dir():
        for d in base.iterdir():
            p = _read_json(d / "profile.json", None)
            if isinstance(p, dict) and PROFILE_RE.match(d.name):
                out.append(p)
    out.sort(key=lambda p: (p.get("created_at") or "", p.get("slug") or ""))
    return [{"slug": p["slug"], "name": p.get("name") or p["slug"], "color": p.get("color")} for p in out]


def create_profile(name: str, root: Path = None) -> str:
    """A new reader's profile; the same name again gives the same profile. The first profile
    takes over the old shared research/saved.json and any follow/skip marks in follows.json."""
    name = " ".join(str(name or "").split())[:40]
    base = slugify(name)
    if not base:
        raise ValueError("a name needs a letter or a number")
    pdir = _profiles_dir(root)
    with _lock(pdir / "index"):
        existing = list_profiles(root)
        for p in existing:
            if p["name"].lower() == name.lower():
                return p["slug"]
        slug, n = base, 2
        taken = {p["slug"] for p in existing}
        while slug in taken or (pdir / slug).exists():
            slug = f"{base[:28]}-{n}"
            n += 1
        d = pdir / slug
        saved, follows = [], {}
        if not existing:
            old = _root(root) / "research" / "saved.json"
            saved = _read_json(old, [])
            for f in _read_json(_root(root) / "research" / "follows.json", []):
                if f.get("status") in ("followed", "skip"):
                    follows[f["id"]] = f["status"]
        _write_json(d / "saved.json", saved)
        _write_json(d / "follows.json", follows)
        _write_json(d / "seen.json", {})
        _write_json(d / "profile.json", {"slug": slug, "name": name, "color": COLORS[len(existing) % len(COLORS)],
                                         "created_at": datetime.now(timezone.utc).isoformat()})
        if not existing:
            (_root(root) / "research" / "saved.json").unlink(missing_ok=True)
    return slug


def _saved_by_others(profile, root):
    """{(day, card id): [names of the other profiles that saved it]}."""
    out = {}
    for p in list_profiles(root):
        if p["slug"] == profile:
            continue
        for e in _read_json(_profiles_dir(root) / p["slug"] / "saved.json", []):
            out.setdefault((e.get("day"), e["id"]), []).append(p["name"])
    return out


def _followers(fol):
    if fol in (None, ""):
        return ""
    if isinstance(fol, (int, float)):
        return f"{_count(fol)} followers"
    s = str(fol).split(" (")[0].strip()
    return s if "follower" in s.lower() else f"{s} followers"


def _feed_days(root: Path = None) -> list:
    """Every day that has a feed.json, newest first."""
    base = _root(root) / "research" / "days"
    if not base.is_dir():
        return []
    return sorted((p.name for p in base.iterdir() if p.is_dir() and DAY_RE.match(p.name)
                   and (p / "feed.json").is_file()), reverse=True)


def feed_page(offset: int = 0, limit: int = 20, root: Path = None, profile: str = None,
              now: datetime = None, archived: bool = False, fit: str = None, since: str = None) -> list:
    """The reader's whole feed as one list of daily editions, newest day first; nothing is trimmed.
    Each day is ranked on its own, as scored at the end of its run. Within a day: stories they
    haven't seen first, then the ones they have, so an unseen story is never buried under read ones;
    best first; a story already in an earlier day's feed below the new ones. With `fit` (a
    platform), that platform's stories above the bar come first within the day, then the rest of the
    day fills in (marked `fill`).
    Each day keeps its own stories: a story that comes back on a later day shows in both editions,
    and sorts below that later day's new stories.
    `since` (an ISO time, the moment the phone loaded its first page): stories seen after it keep
    their place, so the order doesn't shift while the reader scrolls and pages are fetched.
    Returns cards[offset:offset+limit]."""
    days = _feed_days(root)
    every = [(day, c) for day in days
             for c in cards("feed", day, root=root, now=now, profile=profile, archived=archived, fit=fit)]
    newest_first = {d: n for n, d in enumerate(days)}
    seen_at = {}
    pd = profile_dir(profile, root) if profile is not None else None
    if pd is not None:
        seen_at = _read_json(pd / "seen.json", {})
    cut = rank.parse_time(since) if since else None
    def read_before(day, c):
        t = rank.parse_time(seen_at.get(f"{day}:{c['id']}"))
        return bool(t) and (cut is None or t < cut)
    order = sorted(range(len(every)), key=lambda n: (
        newest_first[every[n][0]], not archived and read_before(*every[n]), bool(every[n][1].get("fill")),
        every[n][1].get("fits") is False, bool(every[n][1].get("repeat_of")), -(every[n][1].get("raw_score") or 0), n))
    # ids are new every day (the judge links copies with same_as); if two days ever share an id, the
    # phone could act on the wrong card, so only the newest day's copy shows
    out, ids = [], set()
    for n in order:
        day, c = every[n]
        if c["id"] not in ids:
            ids.add(c["id"])
            out.append(c)
    return out[offset:offset + limit]


ARCHIVED = ("archive", "skip")   # follow marks that put a suggestion in the reader's archive


def _follower_counts(root) -> dict:
    """Handles we know the following of (from the follow suggestions), for the reply-now tag."""
    out = {}
    for e in _read_json(_root(root) / "research" / "follows.json", []):
        if e.get("handle") and e.get("followers"):
            out[(e.get("platform"), str(e["handle"]).lower().lstrip("@"))] = e["followers"]
    return out


def _reply_now(items: list, cfg: dict, now: datetime, followers: dict) -> str:
    """The X post worth an early reply or quote: under max_age_hours old, from a big account."""
    r = cfg.get("reply_now") or {}
    for it in items:
        if it.get("platform") != "x":
            continue
        t = rank.parse_time(it.get("posted_at"))
        if not t or (now - t).total_seconds() / 3600 > r.get("max_age_hours", 4):
            continue
        f = it.get("followers") or followers.get(("x", str(it.get("handle") or "").lower().lstrip("@")))
        if f and f >= r.get("min_followers", 100000):
            return _safe_url(it.get("url")) or ""
    return ""


def _prefs(pd, root, cfg) -> dict:
    """What this reader saves and archives, by kind of story, plus the themes they archived.
    Saves push a kind up, archives push it down (learn_strength), smoothed so a few marks move little."""
    if pd is None:
        return {"kind": {}, "themes": set()}
    feeds = {}
    def entry(day, cid):
        if day not in feeds:
            feeds[day] = {e["id"]: e for e in _read_json(day_dir(day, root) / "feed.json", [])} \
                if DAY_RE.match(str(day)) else {}
        return feeds[day].get(cid) or {}
    ups, downs, themes = {}, {}, set()
    for e in _read_json(pd / "saved.json", []):
        k = entry(e.get("day"), e["id"]).get("kind")
        if k:
            ups[k] = ups.get(k, 0) + 1
    for key in _read_json(pd / "feed_archive.json", {}):
        day, _, cid = key.partition(":")
        f = entry(day, cid)
        if f.get("kind"):
            downs[f["kind"]] = downs.get(f["kind"], 0) + 1
        if f.get("theme"):
            themes.add(f["theme"])
    s = cfg.get("learn_strength", 0)
    kinds = {k: 1 + s * (ups.get(k, 0) - downs.get(k, 0)) / (ups.get(k, 0) + downs.get(k, 0) + 3)
             for k in set(ups) | set(downs)}
    return {"kind": kinds, "themes": themes}


def _view_score(e: dict, fit: str, prefs: dict, cfg: dict) -> float:
    parts = e.get("parts") or {}
    base = (parts.get("platform") or {}).get(fit, 0.0) if fit else e.get("score") or 0.0
    base *= prefs["kind"].get(e.get("kind"), 1.0)
    if e.get("theme") and e["theme"] in prefs["themes"]:
        base /= cfg.get("archive_factor", 2.0)        # a new event in a theme they archived
    return base


def _extras(e: dict, view: float, fit: str, items: list, cfg: dict, now: datetime, followers: dict) -> dict:
    parts = e.get("parts") or {}
    fresh = parts.get("freshness") or {}
    below = e.get("below_bar") or {}
    per = parts.get("platform") or {}
    plat = fit or (max(per, key=per.get) if per else None)      # the platform this score is for
    return {
        "fit": e.get("fit"),
        **({"age": _age(parts["aged_from"], now) or None} if parts.get("aged_from") else {}),
        "phase": parts.get("phase"),
        "score": round(rank.grade(view, cfg), 2) if parts else None,   # relevance, 0 to 1 (log scale)
        "raw_score": float(f"{view:.4g}") if parts else None,          # exactly as ranked
        "parts": {"virality": parts.get("virality") or 0,
                  "audience": parts.get("audience") or 0, "interest": parts.get("interest"),
                  "angle": (parts.get("angle") or 0) >= 1,
                  "freshness": fresh.get(plat, 0) if plat else 0,
                  "platform": plat,
                  "window_hours": (parts.get("window") or {}).get(plat),
                  "phase": parts.get("phase"),
                  "fresh_weight": cfg.get("fresh_weight", 1.0),
                  "angle_factor": parts.get("angle") or 0,
                  "evergreen_factor": cfg.get("evergreen_factor", 1.0) if parts.get("phase") == "evergreen" else 1.0,
                  "estimated": parts.get("estimated") or [],
                  "grade_decades": cfg.get("grade", {}).get("decades", 5),
                  "references": parts.get("references") or 0,
                  "reference_factor": parts.get("reference_factor") or 0,
                  "buzz": parts.get("buzz") or 0,
                  "age_hours": parts.get("age_hours"),
                  "momentum": parts.get("momentum") or 1.0,
                  "trending": parts.get("trending") or 0,
                  "trend_factor": parts.get("trend_factor") or 1.0,
                  "trend_lists": parts.get("trend_lists") or []} if parts else None,
        "kind": e.get("kind"), "theme": e.get("theme"), "confidence": e.get("confidence"),
        "angle": e.get("angle"), "new_to_add": e.get("new_to_add"), "asks": e.get("asks") or [],
        "feeling": e.get("feeling"), "goal": e.get("goal"),
        "earlier": e.get("earlier") or [], "fading": bool(e.get("fading")),
        "repeat": bool(e.get("repeat_of")), "repeat_of": e.get("repeat_of"),
        "below_bar": bool(below.get(fit)) if fit else bool(below) and all(below.values()),
        "reply_now": _reply_now(items, cfg, now, followers),
    }


def cards(collection: str, day: str = None, root: Path = None, now: datetime = None,
          profile: str = None, archived: bool = False, fit: str = None) -> list:
    now = now or datetime.now(timezone.utc)
    r = _root(root)
    pd = profile_dir(profile, root) if profile is not None else None
    if pd is None and collection != "feed":
        raise ValueError("unknown profile")
    mine = {e["id"]: e for e in _read_json(pd / "saved.json", [])} if pd else {}
    seen = _read_json(pd / "seen.json", {}) if pd else {}
    arch = _read_json(pd / "feed_archive.json", {}) if pd else {}
    others = _saved_by_others(profile, root)
    out = []
    pools = {}
    if collection == "feed":
        day = day or _today()
        if fit is not None and fit not in FIT_PLATFORMS:
            raise ValueError("unknown platform")
        cfg = _cfg(root)
        prefs = _prefs(pd, root, cfg)
        followers = _follower_counts(root)
        rows = []
        for e in _read_json(day_dir(day, root) / "feed.json", []):
            if archived != (f"{day}:{e['id']}" in arch) or e.get("hidden"):
                continue
            # With a platform: the stories that fit it and are above the bar come first; then the rest
            # of the feed fills in ("fill"): stories under the bar for it, then stories for other platforms.
            fits = not fit or e.get("fit") is None or fit in (e.get("fit") or {})     # not judged: fits all
            top = fits and (not fit or not e.get("parts") or (fit in (e.get("fit_rank") or {})
                                                              and not (e.get("below_bar") or {}).get(fit)))
            view = _view_score(e, fit if fits else None, prefs, cfg)
            rows.append((e, view, fits, top))
        if any(e.get("parts") for e, *_ in rows):
            rows.sort(key=lambda r: (not r[3], not r[2], bool(r[0].get("repeat_of")), -r[1]))
        for e, view, fits, top in rows:
            c = _topic_card(day, e["id"], e["headline"], e.get("platforms", []),
                            e.get("item_ids", []), e.get("lead_id"), e.get("research_md"),
                            root, now, ["unarchive"] if archived else ["save", "archive"], pools=pools)
            if c:
                items = [pools[day][i] for i in e.get("item_ids", []) if i in pools[day]]
                c.update(_extras(e, view, fit if fits else None, items, cfg, now, followers))
                if fit:
                    c.update(fill=not top, fits=fits)
                s = mine.get(e["id"]) if (mine.get(e["id"]) or {}).get("day") == day else None
                c.update(seen=f"{day}:{e['id']}" in seen, rising=_rising(e),
                         saved_platforms=_plats((s or {}).get("platforms")), note=(s or {}).get("note") or "",
                         saved_by=others.get((day, e["id"]), []))
                out.append(c)
    elif collection == "saved":
        for e in mine.values():
            d = e["day"]
            t = _find_saved_topic(d, e["id"], root) or {}
            feed = {f["id"]: f for f in _read_json(day_dir(d, root) / "feed.json", [])}
            md = t.get("research_md") or feed.get(e["id"], {}).get("research_md")
            ids = t.get("item_ids") or feed.get(e["id"], {}).get("item_ids") or [e["id"]]
            lead = t.get("lead_id") or feed.get(e["id"], {}).get("lead_id")
            c = _topic_card(d, e["id"], e["headline"], e.get("platforms", []), ids, lead, md,
                            root, now, ["unsave", "research", "draft"], _drafts(e), pools=pools, shotless=True)
            if c:
                c.update(seen=True, rising=False, saved_platforms=_plats(e.get("platforms")),
                         note=e.get("note") or "", saved_by=others.get((d, e["id"]), []))
                out.append(c)
    elif collection == "follow":
        done = _read_json(pd / "follows.json", {})
        seen_keys = set()
        for e in _read_json(r / "research" / "follows.json", []):
            if archived != (done.get(e["id"]) in ARCHIVED) or (not archived and e["id"] in done):
                continue
            key = str(e.get("url") or "").rstrip("/").lower()      # one card per account, never twice
            if key in seen_keys or (e.get("handle") and _handle_key(e) in seen_keys):
                continue
            seen_keys.add(key)
            if e.get("handle"):
                seen_keys.add(_handle_key(e))
            name = _shot_name(e.get("shot"))
            if not name or not DAY_RE.match(str(e.get("day"))) or not (day_dir(e["day"], root) / "shots" / name).is_file():
                continue
            out.append({
                "id": e["id"],
                "shot_url": f"/shots/{e['day']}/{name}",
                "headline": e.get("name") or e.get("handle") or "",
                "link": _safe_url(e.get("url")),
                "stats": _followers(e.get("followers")),
                "platforms": _plats([e.get("platform")]),
                "back_md": e.get("why"),
                "related": [],
                "actions": ["unarchive"] if archived else ["followed", "archive"],
                "meta": {"handle": e.get("handle"), "day": e["day"]},
            })
    return out


def _research_log(day, root, cache=None):
    """research/days/<day>/research.json: {topic id: [every version of the back]}. Its own file,
    so a refresh that rewrites topics.json never loses it."""
    key = ("research", day)
    if cache is not None and key in cache:
        return cache[key]
    log = _read_json(day_dir(day, root) / "research.json", {})
    if cache is not None:
        cache[key] = log
    return log


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _set_current(d, topic_id, md):
    topics = _read_json(d / "topics.json", [])
    for t in topics:
        if t["id"] == topic_id:
            t["research_md"] = md
    _write_json(d / "topics.json", topics)
    feed = _read_json(d / "feed.json", [])
    for e in feed:
        if e["id"] == topic_id:
            e["research_md"] = md
    _write_json(d / "feed.json", feed)


def set_research(day: str, topic_id: str, md: str, root: Path = None, by: str = None,
                 ask: str = None, session_id: str = None):
    """Make md the card's back and add it to the shared history (the latest entry is current)."""
    d = day_dir(day, root)
    with _lock(d / "topics.json"):
        _set_current(d, topic_id, md)
        log = _read_json(d / "research.json", {})
        log.setdefault(topic_id, []).append({"text": md, "at": _now_iso(), "by": by, "ask": ask,
                                             "session_id": session_id})
        _write_json(d / "research.json", log)


def revert_research(day: str, topic_id: str, index: int, root: Path = None, by: str = None):
    """Bring back an older version by appending a copy of it; nothing in the history is lost."""
    d = day_dir(day, root)
    with _lock(d / "topics.json"):
        log = _read_json(d / "research.json", {})
        hist = log.get(topic_id) or []
        if not isinstance(index, int) or not 0 <= index < len(hist):
            raise IndexError("no such version")
        old = hist[index]
        hist.append({"text": old["text"], "at": _now_iso(), "by": by, "ask": old.get("ask"),
                     "session_id": old.get("session_id"), "reverted_from": index})
        log[topic_id] = hist
        _write_json(d / "research.json", log)
        _set_current(d, topic_id, old["text"])


def research_session(day: str, topic_id: str, root: Path = None):
    """The session id of the current back, to resume it for a question."""
    hist = _read_json(day_dir(day, root) / "research.json", {}).get(topic_id) or []
    return hist[-1].get("session_id") if hist else None


def history_entry(kind: str, index: int, day: str = None, card_id: str = None, platform: str = None,
                  profile: str = None, root: Path = None) -> dict:
    if kind == "research":
        hist = _read_json(day_dir(day, root) / "research.json", {}).get(card_id) or []
    elif kind == "draft":
        e = saved_entry(card_id, profile, root) or {}
        hist = ((e.get("drafts") or {}).get(platform) or {}).get("history") or []
    else:
        raise ValueError("kind is research or draft")
    if not isinstance(index, int) or not 0 <= index < len(hist):
        raise IndexError("no such version")
    return {k: v for k, v in hist[index].items() if k != "session_id"}


def saved_entry(card_id: str, profile: str, root: Path = None):
    for e in _read_json(profile_dir(profile, root) / "saved.json", []):
        if e["id"] == card_id:
            return e
    return None


def set_draft(card_id: str, platform: str, text: str, session_id: str, root: Path = None,
              profile: str = None, style: str = None, instruction: str = None, verdict: dict = None):
    """The current draft for a platform, with every version kept in its history."""
    path = profile_dir(profile, root) / "saved.json"
    with _lock(path):
        saved = _read_json(path, [])
        for e in saved:
            if e["id"] == card_id:
                drafts = e.setdefault("drafts", {})
                now = _now_iso()
                hist = (drafts.get(platform) or {}).get("history") or []
                h = {"text": text, "at": now, "session_id": session_id}
                if style:
                    h["style"] = style
                if instruction:
                    h["instruction"] = instruction
                if verdict is not None:
                    h["verdict"] = verdict
                drafts[platform] = {"text": text, "session_id": session_id, "created_at": now,
                                    "verdict": verdict, "history": hist + [h]}
                _write_json(path, saved)
                return
    raise KeyError(f"{card_id} is not saved")


def revert_draft(card_id: str, platform: str, index: int, profile: str = None, root: Path = None):
    path = profile_dir(profile, root) / "saved.json"
    with _lock(path):
        saved = _read_json(path, [])
        for e in saved:
            d = (e.get("drafts") or {}).get(platform) if e["id"] == card_id else None
            if d is None:
                continue
            hist = d.get("history") or []
            if not isinstance(index, int) or not 0 <= index < len(hist):
                raise IndexError("no such version")
            old = dict(hist[index])
            old.update(at=_now_iso(), reverted_from=index)
            hist.append(old)
            d.update(text=old["text"], session_id=old.get("session_id"), created_at=old["at"], history=hist,
                     verdict=old.get("verdict"))
            _write_json(path, saved)
            return
    raise KeyError(f"no {platform} draft for {card_id}")


def _find_feed_entry(card_id, day, root):
    days = [check_day(day)] if day else [_today()]
    base = _root(root) / "research" / "days"
    if not day and base.is_dir():
        days += sorted((p.name for p in base.iterdir() if p.is_dir()), reverse=True)
    for d in days:
        for e in _read_json(base / d / "feed.json", []):
            if e["id"] == card_id:
                return d, e
    return None, None


def mark(collection: str, card_id: str, action: str, platforms: list = None,
         root: Path = None, day: str = None, profile: str = None, note: str = None):
    pd = profile_dir(profile, root)
    if collection == "follow" or action in ("followed", "skip", "archive", "unarchive") and collection != "feed":
        path = pd / "follows.json"
        with _lock(path):
            done = _read_json(path, {})
            if action == "unarchive":
                done.pop(card_id, None)
            else:
                done[card_id] = action
            _write_json(path, done)
        return
    if action in ("archive", "unarchive"):
        d, entry = _find_feed_entry(card_id, day, root)
        if not entry:
            raise KeyError(f"no feed card {card_id}")
        path = pd / "feed_archive.json"
        with _lock(path):
            arch = _read_json(path, {})
            if action == "archive":
                arch.setdefault(f"{d}:{card_id}", _now_iso())
            else:
                arch.pop(f"{d}:{card_id}", None)
            _write_json(path, arch)
        return
    if action in ("seen", "skip"):
        d, entry = _find_feed_entry(card_id, day, root)
        if not entry:
            raise KeyError(f"no feed card {card_id}")
        path = pd / "seen.json"
        with _lock(path):
            seen = _read_json(path, {})
            seen.setdefault(f"{d}:{card_id}", datetime.now(timezone.utc).isoformat())
            _write_json(path, seen)
        return
    path = pd / "saved.json"
    with _lock(path):
        saved = _read_json(path, [])
        if action == "unsave":
            saved = [e for e in saved if e["id"] != card_id]
        elif action == "save":
            now = datetime.now(timezone.utc).isoformat()
            for e in saved:
                if e["id"] == card_id:
                    if platforms is not None:
                        e["platforms"] = platforms
                    if note is not None:
                        e["note"] = note
                    break
            else:
                d, entry = _find_feed_entry(card_id, day, root)
                if not entry:
                    raise KeyError(f"no feed card {card_id}")
                saved.append({"id": card_id, "day": d, "headline": entry["headline"],
                              "platforms": platforms if platforms is not None else entry.get("platforms", []),
                              "note": note or "", "saved_at": now, "drafts": {}})
        else:
            raise ValueError(f"unknown action {action}")
        _write_json(path, saved)


# ---------------------------------------------------------------- the /research run
# The run's agents have no file-writing tools: everything they record goes through ./feed research.

TOPIC_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
TOPIC_KEYS = ("id", "headline", "item_ids", "lead_id", "gaps", "status",
              # the judge's fields (plan: research-feed gap analysis)
              "theme", "kind", "event_at", "fit", "interest", "audience", "angle", "new_to_add", "feeling", "goal",
              "confidence", "asks", "same_as")
SAME_AS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}:[a-z0-9][a-z0-9-]*$")
FIT_PLATFORMS = rank.FIT_PLATFORMS
KINDS = ("breaking", "launch", "funding", "regulation", "report", "conference", "opinion", "explainer", "evergreen")
GOALS = ("save", "send", "discuss")
CONFIDENCE = ("confirmed", "unconfirmed", "hoax")


def _clean_judged(t: dict) -> dict:
    """Check the judge's fields; refuse what the ranker can't use, naming the topic and field."""
    tid = t.get("id")
    def bad(field, why):
        raise ValueError(f"topic {tid}: {field} {why}")
    if t.get("theme") is not None and not TOPIC_ID_RE.match(str(t["theme"])):
        bad("theme", "is lowercase words and hyphens")
    if t.get("same_as") and not SAME_AS_RE.match(str(t["same_as"])):
        bad("same_as", "is <day>:<topic id> of an earlier day's card, like 2026-11-28:mcp-turns-two-skills")
    if t.get("kind") is not None and t["kind"] not in KINDS:
        bad("kind", f"is one of {', '.join(KINDS)}")
    if t.get("goal") is not None and t["goal"] not in GOALS:
        bad("goal", f"is one of {', '.join(GOALS)}")
    if t.get("confidence") is not None and t["confidence"] not in CONFIDENCE:
        bad("confidence", f"is one of {', '.join(CONFIDENCE)}")
    if t.get("event_at") is not None and not rank.parse_time(t["event_at"]):
        bad("event_at", "is a date or ISO time")
    for k, top in (("interest", 10), ("audience", 3)):
        if t.get(k) is not None:
            try:
                t[k] = int(t[k])
            except (TypeError, ValueError):
                bad(k, f"is 0 to {top}")
            if not 0 <= t[k] <= top:
                bad(k, f"is 0 to {top}")
    if t.get("fit") is not None:
        if not isinstance(t["fit"], dict) or set(t["fit"]) - set(FIT_PLATFORMS):
            bad("fit", f"is platform -> reason for {', '.join(FIT_PLATFORMS)}")
        t["fit"] = {k: str(v).strip()[:240] for k, v in t["fit"].items() if str(v or "").strip()}
    if t.get("asks") is not None:
        if not isinstance(t["asks"], list):
            bad("asks", "is a list")
        t["asks"] = [str(a).strip()[:200] for a in t["asks"] if str(a).strip()][:5]
    for k in ("angle", "new_to_add", "feeling"):
        if t.get(k) is not None:
            t[k] = str(t[k]).strip()[:300]
    return t
FOLLOW_KEYS = ("platform", "name", "handle", "url", "followers", "why", "shot", "day")


def _write_pool(path, pool):
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in pool.values()))
    os.replace(tmp, path)


def check_shot(day: str, iid: str, ok: bool, root: Path = None) -> dict:
    """The shot check's answer: ok keeps the shot; not ok clears it, so no card leads with it."""
    path = _pool_path(day, root)
    with _lock(path):
        pool = _read_pool(path)
        if iid not in pool:
            raise KeyError(f"no item {iid} in {day}'s pool")
        it = pool[iid]
        if ok:
            if not it.get("shot"):
                raise ValueError(f"{iid} has no shot to pass")
            it["shot_check"] = "ok"
        else:
            it.update(shot=None, crop=None, shot_check="bad")
        _write_pool(path, pool)
    return it


def set_topics(day: str, topics: list, root: Path = None, partial: bool = False) -> dict:
    """The mapper's topics. Item ids not in the pool are dropped, a topic left with no items is
    dropped, and a topic's research text (written on flip) is never lost: an existing topic keeps
    any field the new one leaves out, and a researched topic missing from a full map stays. partial
    updates only the topics given. Every item is tagged with each topic that lists it."""
    if not isinstance(topics, list):
        raise ValueError("expected a JSON list of topics")
    d = day_dir(day, root)
    path = _pool_path(day, root)
    with _lock(path), _lock(d / "topics.json"):
        pool = _read_pool(path)
        old = {t["id"]: t for t in _read_json(d / "topics.json", [])}
        out, seen, dropped = [], set(), []
        for t in topics:
            if not isinstance(t, dict) or not TOPIC_ID_RE.match(str(t.get("id", ""))):
                raise ValueError(f"topic {len(seen) + 1} needs an id of lowercase words and hyphens")
            t = _clean_judged({k: v for k, v in t.items() if k in TOPIC_KEYS})   # never the research text
            if not isinstance(t.get("headline", old.get(t["id"], {}).get("headline")), str):
                raise ValueError(f"topic {t['id']} needs a headline")
            if t["id"] in seen:
                raise ValueError(f"topic {t['id']} is listed twice")
            seen.add(t["id"])
            merged = {**old.get(t["id"], {}), **{k: v for k, v in t.items() if v is not None}}
            merged["item_ids"] = list(dict.fromkeys(i for i in merged.get("item_ids") or [] if i in pool))
            if not merged["item_ids"]:
                dropped.append(t["id"])
                continue
            if merged.get("lead_id") not in merged["item_ids"]:
                merged["lead_id"] = merged["item_ids"][0]
            merged.setdefault("gaps", [])
            merged.setdefault("status", "open")
            merged.setdefault("research_md", None)
            out.append(merged)
        for tid, t in old.items():
            if tid not in seen and (partial or t.get("research_md")):
                out.append(t)
        given = {t["id"] for t in out} & seen
        for t in out:
            for i in t["item_ids"]:
                if t["id"] not in pool[i]["topics"]:
                    pool[i]["topics"].append(t["id"])
        for t in out:                    # an item the map took out of a topic loses that tag
            if t["id"] in given:
                keep = set(t["item_ids"])
                for iid, it in pool.items():
                    if iid not in keep and t["id"] in it["topics"]:
                        it["topics"].remove(t["id"])
        _write_pool(path, pool)
        _write_json(d / "topics.json", out)
    return {"topics": len(out), "dropped": dropped}


def pool_view(day: str, root: Path = None, topic: str = None, platform: str = None,
              unchecked: bool = False, brief: bool = False, in_feed: bool = False, ids: list = None,
              new: bool = False) -> list:
    """Pool items for an agent to read: one topic's, one platform's, the feed's, the shots still to check,
    or (new) what was added or summarised since the last map."""
    items = list(load_pool(day, root).values())
    if new:
        since = _read_json(day_dir(day, root) / "run.json", {}).get("mapped_at") or ""
        items = [i for i in items if (i.get("seen_at") or "") > since or (i.get("summarised_at") or "") > since]
    if ids:
        want = set(ids)
        items = [i for i in items if i["id"] in want]
    if in_feed:
        feed_ids = {i for e in _read_json(day_dir(day, root) / "feed.json", []) for i in e.get("item_ids") or []}
        items = [i for i in items if i["id"] in feed_ids]
    if topic:
        t = next((x for x in load_topics(day, root) if x["id"] == topic), None)
        ids = (t or {}).get("item_ids") or []
        by = {i["id"]: i for i in items}
        items = [by[i] for i in ids if i in by] + [i for i in items if topic in i["topics"] and i["id"] not in ids]
    if platform:
        items = [i for i in items if i.get("platform") == platform]
    if unchecked:
        items = [i for i in items if i.get("shot") and not i.get("shot_check") and _has_shot(day, i, root)]
    shots = day_dir(day, root) / "shots"
    out = []
    for i in items:
        if brief:
            keep = ("id", "platform", "url", "author", "handle", "followers", "posted_at", *COUNTS, "topics", "shot_check")
            i = {**{k: i.get(k) for k in keep if i.get(k) not in (None, [], "")},
                 "title": (i.get("title") or "")[:140], "text": (i.get("summary") or i.get("text") or "")[:400],
                 **({"shot": i["shot"]} if i.get("shot") else {})}
        else:
            i = dict(i)
            if i.get("summary"):              # a linked page: its summary replaces the cropped page text
                i["text"] = i.pop("summary")
        if _shot_name(i.get("shot")):
            i["shot_path"] = str(shots / _shot_name(i["shot"]))    # absolute, for the Read tool
        out.append(i)
    return out


def absorb_tags(day: str, root: Path = None) -> int:
    """Items an agent tagged with an existing topic (add --topics) join that topic's item_ids."""
    d = day_dir(day, root)
    pool = load_pool(day, root)
    n = 0
    with _lock(d / "topics.json"):
        topics = _read_json(d / "topics.json", [])
        for t in topics:
            ids = t.setdefault("item_ids", [])
            for iid, it in pool.items():
                if t["id"] in (it.get("topics") or []) and iid not in ids:
                    ids.append(iid)
                    n += 1
        _write_json(d / "topics.json", topics)
    return n


def note_agent(day: str, role: str, key: str, agent_id: str, root: Path = None) -> dict:
    """run.json agents[role][key] = {id, uses}: the agent that works this story, platform or job, so a
    later round continues it (SendMessage) instead of starting a new one. A new id resets the count."""
    path = day_dir(day, root) / "run.json"
    with _lock(path):
        j = _read_json(path, {})
        slot = j.setdefault("agents", {}).setdefault(role, {})
        old = slot.get(key) or {}
        slot[key] = {"id": agent_id, "uses": old.get("uses", 0) + 1 if old.get("id") == agent_id else 1}
        _write_json(path, j)
    return slot[key]


def run_state(day: str, root: Path = None, **updates) -> dict:
    """research/days/<day>/run.json: limits, round, notes. capture.mjs keeps its page loads here too."""
    path = day_dir(day, root) / "run.json"
    with _lock(path):
        j = _read_json(path, {})
        for k in updates.pop("drop", ()):
            j.pop(k, None)
        for k, v in updates.items():
            if v is None:
                continue
            if k == "limits":
                j["limits"] = {**(j.get("limits") or {}), **{a: b for a, b in v.items() if b is not None}}
            elif k == "done":
                j["done"] = sorted({*(j.get("done") or []), v})
            elif k == "note":
                j.setdefault("notes", []).append({"at": _now_iso(), "text": v})
            else:
                j[k] = v
        _write_json(path, j)
    return j


def run_hours(run: dict, now=None):
    """Hours a run has worked. One that was continued counts the time before it died, not the gap."""
    began = rank.parse_time(run.get("continued_at") or run.get("started"))
    if not began:
        return None
    ended = rank.parse_time(run.get("ended"))
    until = ended if ended and ended >= began else now or datetime.now(timezone.utc)
    return round((run.get("hours_used") or 0 if run.get("continued_at") else 0) + max(0, (until - began).total_seconds()) / 3600, 2)


def run_progress(day: str, root: Path = None, notes: int = 6) -> dict:
    """What a research run has done so far, for the phone's progress sheet. Read-only.
    `steps`: the run's stages in order (SKILL.md "The full run"), each done, active, pending or skipped,
    with a plain detail line; the deep rounds also list each round's state. `platforms`: posts found and
    page loads per platform, and whether it was skipped or rate limited. `stories`: how many, judged, and
    strong stories (above the bar) per platform against the 30 a platform needs. `notes`: this run's
    latest notes, newest first."""
    d = day_dir(day, root)
    run = _read_json(d / "run.json", {})
    started = rank.parse_time(run.get("started"))
    ended = rank.parse_time(run.get("ended"))
    if ended and started and ended < started:
        ended = None                                   # an earlier run's end: this one is still going
    now = datetime.now(timezone.utc)
    after = lambda t: not started or ((rank.parse_time(t) or started) >= started)
    mine = [n for n in run.get("notes") or [] if after(n.get("at"))]
    texts = [str(n.get("text") or "") for n in mine]
    said = lambda pat: any(re.search(pat, t, re.I) for t in texts)
    limits, rnd = run.get("limits") or {}, run.get("round")
    agents = {r: {**((run.get("agents_before") or {}).get(r) or {}), **((run.get("agents") or {}).get(r) or {})}
              for r in {**(run.get("agents_before") or {}), **(run.get("agents") or {})}}
    limited = sorted((run.get("limited") or {}).keys())

    pool = load_pool(day, root)
    topics = load_topics(day, root)
    feed = _read_json(d / "feed.json", [])
    pages = _read_json(d / "pages.json", {})
    pages = list(pages.values()) if isinstance(pages, dict) else list(pages or [])

    per, checked, bad, measured = {}, 0, 0, 0
    for it in pool.values():
        p = it.get("platform") or "other"
        per[p] = per.get(p, 0) + 1
        sc = it.get("shot_check")
        sc = sc.get("ok") if isinstance(sc, dict) else sc
        checked += sc in ("ok", "bad")
        bad += sc == "bad"
        measured += bool(it.get("measured_at")) and after(it.get("measured_at"))
    pstat = {}
    for pg in pages:
        pstat[pg.get("status") or "?"] = pstat.get(pg.get("status") or "?", 0) + 1

    # ---- stages
    swept = (rnd or 0) >= 1 or said(r"round 0 (done|skipped)")
    mapped = bool(run.get("mapped_at")) and after(run.get("mapped_at")) or (swept and bool(topics) and (rnd or 0) >= 1)
    judged = sum(1 for t in topics if t.get("kind"))
    stopped = said(r"stopped after round|stopped short|stop(ped)? at the hour") or bool(ended)
    done_rounds = {int(m) for t in texts for m in re.findall(r"round (\d+) (?:done|frontier done)", t, re.I) if int(m) >= 1}
    followed = "follows" in run and swept and stopped or said(r"follow (clicks|suggestions)|suggestions recorded")
    R = limits.get("rounds") or 0
    rounds = []
    for r in range(1, max(R, rnd or 0) + 1):
        st = ("done" if r in done_rounds or (rnd or 0) > r or (stopped and (rnd or 0) >= r)
              else "skipped" if stopped else "active" if (rnd or 0) == r and swept else "pending")
        rounds.append({"n": r, "status": st})
    plats = sorted((agents.get("platform") or {}).keys())
    skipped_p = sorted({m.group(1) for t in texts for m in [re.match(r"(\w[\w-]*) skipped", t)] if m})
    nice = lambda ps: ", ".join({"x": "X", "linkedin": "LinkedIn", "web-news": "news sites", "web": "news sites"}
                                .get(x, x.capitalize()) for x in ps)
    steps = [
        {"key": "sweep", "title": "Sweep every platform for today's stories",
         "done": swept, "detail": (f"{len(plats)} platform{'' if len(plats) == 1 else 's'}: {nice(plats)}" if plats else "Starting the platform sweeps")
                                   + (f". Skipped: {nice(skipped_p)}" if skipped_p else "")},
        {"key": "map", "title": "Group posts into stories and judge each one",
         "done": mapped and judged >= len(topics) > 0,
         "detail": f"{len(topics)} stories, {judged} judged" if topics
                   else f"Reading {len(pool):,} posts and grouping them. This takes several minutes" if swept else "Waiting for the sweep"},
        {"key": "shots", "title": "Check every card's screenshot",
         "done": checked > 0 and (rnd or 0) >= 1,
         "detail": f"{checked - bad} good, {bad} bad" if checked else "Waiting for the stories"},
        {"key": "rounds", "title": "Dig deeper, round by round",
         "done": stopped and (rnd or 0) >= 1,
         "detail": (f"Round {rnd} of up to {R}" + (f" (at least {limits['min_rounds']})" if limits.get("min_rounds") else "")
                    + f", {len(agents.get('topic') or {})} story researchers so far") if (rnd or 0) >= 1 else
                   f"Up to {R} round{'' if R == 1 else 's'}" if R else "After the first pass",
         "rounds": rounds},
        {"key": "follows", "title": "Suggest accounts worth following", "done": bool(followed), "detail": ""},
        {"key": "rank", "title": "Re-check how posts are growing, then rank",
         "done": bool(ended) or measured > 0 and stopped,
         "detail": f"{measured} posts re-measured" if measured else ""},
        {"key": "end", "title": "Finish and publish the feed", "done": bool(ended), "detail": ""},
    ]
    if (rnd or 0) >= 1:                  # the deep rounds only start once the sweep, map and checks ran
        for s_ in steps[:3]:
            s_["done"] = True
    current = None
    for s_ in steps:
        if s_["done"]:
            s_["status"] = "done"
        elif ended:
            s_["status"] = "skipped"
        elif current is None and started:
            s_["status"], current = "active", s_["key"]
        else:
            s_["status"] = "pending"
        del s_["done"]
    reading = pstat.get("required", 0) + pstat.get("fetched", 0)
    side = {"key": "pages", "title": "Read the linked articles and papers",
            "status": "active" if reading and not ended else "done" if pages else "pending",
            "detail": ", ".join(f"{n} {w}" for w, n in (("read", pstat.get("summarised", 0)),
                                                       ("waiting", reading), ("skipped", pstat.get("skipped", 0)),
                                                       ("couldn't open", pstat.get("failed", 0))) if n)}

    loads = run.get("loads") or {}
    names = set(per) | set(loads) | {p if p != "web-news" else "web" for p in plats} | set(skipped_p) | set(limited)
    platforms = []
    for p in sorted(names, key=lambda x: (-per.get(x, 0), x)):
        st = ("rate limited" if p in limited else "skipped" if p in skipped_p else
              "done" if swept else "sweeping" if p in plats or p == "web" and "web-news" in plats else "")
        platforms.append({"platform": p, "posts": per.get(p, 0), "loads": loads.get(p), "status": st})
    counts = platform_counts(feed)
    return {
        "day": day, "started": run.get("started"), "ended": ended.isoformat() if ended else None,
        "round": rnd, "limits": limits,
        "elapsed_hours": run_hours(run, now),
        "current": current, "steps": steps, "side": side,
        "platforms": platforms, "posts": {x["platform"]: x["posts"] for x in platforms if x["posts"]},
        "posts_total": sum(per.values()),
        "topics": len(topics),
        "stories": {"total": len(topics), "judged": judged, "target": 30,
                    "above_bar": {p: v["above_bar"] for p, v in counts.items()},
                    "fit": {p: v["fit"] for p, v in counts.items()}},
        "above_bar": {p: v["above_bar"] for p, v in counts.items()},
        "agents": sum(len(v) for v in agents.values() if isinstance(v, dict)),
        "limited": limited,
        "notes": [{"at": n.get("at"), "text": str(n.get("text") or "")[:400]} for n in reversed(mine[-notes:])],
    }


def _handle_key(e):
    return (str(e.get("platform") or "").lower(), str(e.get("handle") or "").lower().lstrip("@").strip())


def add_follows(entries: list, root: Path = None, day: str = None) -> dict:
    """New follow suggestions. One already in research/follows.json (same id, url, or platform and
    handle) is skipped whatever its status; so is one whose shot isn't in the day's shots."""
    if not isinstance(entries, list):
        raise ValueError("expected a JSON list of follow suggestions")
    path = _root(root) / "research" / "follows.json"
    added, skipped = [], []
    with _lock(path):
        cur = _read_json(path, [])
        ids = {e["id"] for e in cur}
        urls = {str(e.get("url") or "").rstrip("/").lower() for e in cur}
        handles = {_handle_key(e) for e in cur if e.get("handle")}
        for n, e in enumerate(entries, 1):
            if not isinstance(e, dict) or not _safe_url(e.get("url")) or e.get("platform") not in KNOWN_PLATFORMS:
                skipped.append(f"entry {n} (needs a platform and an http(s) url)")
                continue
            e = {k: v for k, v in e.items() if k in FOLLOW_KEYS}
            e["day"] = e.get("day") or day or _today()
            if not isinstance(e["day"], str) or not DAY_RE.match(e["day"]):
                skipped.append(f"entry {n} (day is not YYYY-MM-DD)")
                continue
            e.update(status="new", id=item_id(e["url"]))
            url = e["url"].rstrip("/").lower()
            if e["id"] in ids or url in urls or (e.get("handle") and _handle_key(e) in handles):
                skipped.append(f"{e.get('handle') or e['url']} (already listed)")
                continue
            name = _shot_name(e.get("shot"))
            if not name or not (day_dir(e["day"], root) / "shots" / name).is_file():
                skipped.append(f"{e.get('handle') or e['url']} (no shot)")
                continue
            e["shot"] = name
            cur.append(e)
            ids.add(e["id"]); urls.add(url); handles.add(_handle_key(e))
            added.append(e["id"])
        _write_json(path, cur)
    return {"added": added, "skipped": skipped}


# ---- the search memory: starting points that worked, kept across days --------------------------
# research/search-pool.json. Each run records the hashtags, searches and accounts that turned up real
# material (`hits`: how many useful items or topics), and the next run starts from the best of them.
LEAD_KINDS = ("hashtag", "search", "account")
LEAD_HALF_LIFE_DAYS = 7


def _lead_key(e):
    return (e["platform"], e["kind"], e["value"].lower())


def add_leads(entries: list, root: Path = None, day: str = None) -> dict:
    """Merge starting points into the search memory. The same platform, kind and value (any case) adds
    its hits to the old entry. A value is one line under 200 characters; an account is its profile URL."""
    if not isinstance(entries, list):
        raise ValueError("expected a list of leads")
    day = day or _today()
    path = _root(root) / "research" / "search-pool.json"
    added, updated, skipped = [], [], []
    with _lock(path):
        cur = _read_json(path, [])
        by_key = {_lead_key(e): e for e in cur}
        for n, e in enumerate(entries, 1):
            if not isinstance(e, dict):
                skipped.append(f"entry {n} (not a record)"); continue
            plat, kind = str(e.get("platform") or "").lower(), str(e.get("kind") or "").lower()
            value = " ".join(str(e.get("value") or "").split())
            if plat not in KNOWN_PLATFORMS or kind not in LEAD_KINDS or not value or len(value) > 200:
                skipped.append(f"entry {n} (needs a known platform, a kind of {'/'.join(LEAD_KINDS)} and a value)"); continue
            if kind == "account" and not _safe_url(value):
                skipped.append(f"entry {n} (an account's value is its profile URL)"); continue
            try:
                hits = max(0, int(str(e.get("hits", 1)).strip() or 1))
            except ValueError:
                hits = 1
            why = " ".join(str(e.get("why") or "").split())[:300]
            k = (plat, kind, value.lower())
            if k in by_key:
                old = by_key[k]
                old["hits"] = old.get("hits", 0) + hits
                old["last_day"] = max(old.get("last_day") or day, day)
                if day not in old.setdefault("days", []):
                    old["days"] = (old["days"] + [day])[-30:]
                if why:
                    old["why"] = why
                updated.append(value)
            else:
                new = {"platform": plat, "kind": kind, "value": value, "hits": hits, "why": why,
                       "first_day": day, "last_day": day, "days": [day]}
                cur.append(new); by_key[k] = new; added.append(value)
        _write_json(path, cur)
    return {"added": added, "updated": updated, "skipped": skipped}


def list_leads(root: Path = None, platform: str = None, kind: str = None, top: int = None, day: str = None) -> list:
    """The search memory, best first: hits, halved for every week since it last found something."""
    today = datetime.fromisoformat(day or _today())
    out = []
    for e in _read_json(_root(root) / "research" / "search-pool.json", []):
        if (platform and e.get("platform") != platform) or (kind and e.get("kind") != kind):
            continue
        try:
            age = max(0, (today - datetime.fromisoformat(e.get("last_day"))).days)
        except (TypeError, ValueError):
            age = 30
        out.append({**{k: e.get(k) for k in ("platform", "kind", "value", "hits", "why", "last_day")},
                    "score": round(e.get("hits", 0) * 0.5 ** (age / LEAD_HALF_LIFE_DAYS), 2)})
    out.sort(key=lambda e: -e["score"])
    return out[:top] if top else out


def list_follows(root: Path = None) -> list:
    return [{k: e.get(k) for k in ("id", "platform", "handle", "name", "url", "status")}
            for e in _read_json(_root(root) / "research" / "follows.json", [])]
