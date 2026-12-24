#!/usr/bin/env python3
"""Hill climb the ranking numbers against grades, on days already collected. No model, no new research.

    check            re-score every saved day with today's numbers and compare with its feed.json
    sample [--n 40]  a blind list of stories to grade (no scores, no ranks, shuffled)
    grade --by NAME  save grades from stdin, one "<day>:<id> <0-3>" per line (NAME: me, opus-1, opus-2 ...)
    agree            how often each judge puts two stories in the same order as you do
    climb            change one number at a time, keep what helps, write a proposal
    apply            save the proposal as your config (keeps a dated copy of the old one)

Everything is written to tuning/ in the data folder. Saved days are only read, and nothing but
`apply` touches config/research-ranking.json. The skill is .claude/skills/hill-climb/SKILL.md.
"""
import argparse
import copy
import hashlib
import json
import math
import random
import sys
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from research import rank, store  # noqa: E402

CONFIG = "research-ranking.json"
STEPS = (0.75, 1.25)
MIN_GAIN = 0.002        # a smaller gain is noise: leave the number alone
MIN_GRADED = 5          # a day needs this many graded stories to count
TOP = 10
# The numbers worth moving, with the highest value that still makes sense (None: no limit).
KNOBS = [("fresh_weight", None), ("fresh_shape", None), ("evergreen_factor", 1), ("angle_missing", 1),
         ("audience_power", None), ("saturation", None), ("decency_floor", None), ("cross_platform_boost", None),
         ("references.1", 1), ("references.2", 1), ("confidence.unconfirmed", 1), ("outlier.max_boost", 1),
         ("trending.boost", 1), ("resurge.min_buzz", 1),
         *[(f"weights.{m}", None) for m in rank.METRICS],
         *[(f"windows_hours.{k}", None) for k in ("breaking", "launch", "funding", "regulation", "opinion",
                                                  "report", "explainer", "conference", "evergreen", "default")],
         *[(f"platform_lifespan.{p}", None) for p in rank.FIT_PLATFORMS]]


def tuning_dir(root=None) -> Path:
    d = store._root(root) / "tuning"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get(cfg, path):
    for k in path.split("."):
        if not isinstance(cfg, dict) or k not in cfg:
            return None
        cfg = cfg[k]
    return cfg


def put(cfg, path, value):
    *head, last = path.split(".")
    for k in head:
        cfg = cfg[k]
    cfg[last] = value


def load_days(root=None) -> dict:
    """Each saved day's stories, read once. Stories hidden or repeated from an earlier day are left out."""
    out = {}
    for day in sorted(store._feed_days(root)):
        d = store.day_dir(day, root)
        feed = {e["id"]: e for e in store._read_json(d / "feed.json", []) if e.get("parts")}
        pool, now = store.load_pool(day, root), store.scored_at(root, day)
        topics = store.load_topics(day, root)
        if not feed or not pool or not now:
            continue
        rows = []
        for t in topics:
            items = [pool[i] for i in t.get("item_ids", []) if i in pool]
            e = feed.get(t["id"])
            if items and e:
                rows.append(({**t, "momentum": e["parts"].get("momentum")}, items, e))
        out[day] = {"now": now, "pool": pool, "topics": topics, "rows": rows}
    return out


def score_day(d: dict, cfg: dict, only=None) -> dict:
    """Story id -> score with these numbers, as the day stood when its run finished."""
    typical = store._typical(d["topics"], d["pool"], cfg, d["now"])
    return {t["id"]: rank.story_parts(t, items, cfg, d["now"], typical)["score"]
            for t, items, _ in d["rows"] if only is None or t["id"] in only}


def gradable(d: dict) -> list:
    return [(t, e) for t, _, e in d["rows"] if not e.get("hidden") and not e.get("repeat_of")]


# ---------------------------------------------------------------- grades

def load_grades(root=None) -> dict:
    return store._read_json(tuning_dir(root) / "grades.json", {})


def merged(grades: dict) -> dict:
    """One grade per story: yours if you gave one, else the judges' average."""
    out = {}
    for key, by in grades.items():
        if "me" in by:
            out[key] = by["me"]
        elif by:
            out[key] = sum(by.values()) / len(by)
    return out


def save_grades(lines, by: str, days: dict, root=None) -> int:
    known = {f"{day}:{t['id']}" for day, d in days.items() for t, _ in gradable(d)}
    new = {}
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        key, _, g = line.strip().rpartition(" ")
        if key.strip() not in known:
            raise ValueError(f"line {n}: no story {key!r}")
        if g not in ("0", "1", "2", "3"):
            raise ValueError(f"line {n}: the grade is 0, 1, 2 or 3")
        new[key.strip()] = int(g)
    grades = load_grades(root)
    for key, g in new.items():
        grades.setdefault(key, {})[by] = g
    store._write_json(tuning_dir(root) / "grades.json", grades)
    return len(new)


def sample(days: dict, n: int, seed: int = 1, skip=()) -> list:
    """About n stories spread evenly over the days, and over the top, middle and bottom of each."""
    rng, picks = random.Random(seed), []
    each = max(MIN_GRADED, math.ceil(n / max(len(days), 1)))
    for day, d in days.items():
        rows = sorted(gradable(d), key=lambda r: -(r[1].get("score") or 0))
        rows = [r for r in rows if f"{day}:{r[0]['id']}" not in skip]
        third = max(1, math.ceil(len(rows) / 3))
        bands, got = [rows[i:i + third] for i in range(0, len(rows), third)], []
        for b in bands:
            rng.shuffle(b)
        while len(got) < min(each, len(rows)):
            for b in bands:
                if b and len(got) < each:
                    got.append(b.pop())
        picks += [{"key": f"{day}:{t['id']}", "headline": t["headline"], "angle": t.get("angle") or "",
                   "unconfirmed": t.get("confidence") == "unconfirmed"}
                  for t, _ in got]
    rng.shuffle(picks)
    return picks


def agreement(grades: dict, judge: str):
    """Of the pairs you graded differently, on the same day, the share the judge orders the same way
    (a tie counts half). (share, pairs); share is None with no pairs."""
    both = [(k, v["me"], v[judge]) for k, v in grades.items() if "me" in v and judge in v]
    good = pairs = 0
    for i, (ka, ma, ja) in enumerate(both):
        for kb, mb, jb in both[i + 1:]:
            if ma == mb or ka.split(":")[0] != kb.split(":")[0]:
                continue
            pairs += 1
            good += 0.5 if ja == jb else float((ma > mb) == (ja > jb))
    return (good / pairs if pairs else None), pairs


# ---------------------------------------------------------------- the measure

def ndcg(scores: dict, want: dict, k: int = TOP):
    """How close the order of `scores` is to the grades, 0 to 1, with the top of the list counting
    most. None when every grade is the same (nothing to order)."""
    ids = [i for i in want if i in scores]
    if len({want[i] for i in ids}) < 2:
        return None
    gain = lambda order: sum((2 ** want[i] - 1) / math.log2(n + 2) for n, i in enumerate(order[:k]))
    best = gain(sorted(ids, key=lambda i: -want[i]))
    return gain(sorted(ids, key=lambda i: (-scores[i], i))) / best


def split(days: dict, want: dict) -> tuple:
    """(tuning, held out, whether whole days are held out): each {day: {story id: grade}}.
    With 3 or more graded days every third day is held out; with fewer, a third of the stories is."""
    per = {}
    for key, g in want.items():
        day, _, i = key.partition(":")
        if day in days:
            per.setdefault(day, {})[i] = g
    per = {d: v for d, v in sorted(per.items()) if len(v) >= MIN_GRADED and len(set(v.values())) > 1}
    if len(per) >= 3:
        held = {d: v for n, (d, v) in enumerate(per.items()) if n % 3 == 1}
        return {d: v for d, v in per.items() if d not in held}, held, True
    third = lambda i: int(hashlib.sha1(i.encode()).hexdigest(), 16) % 3 == 0
    return ({d: {i: g for i, g in v.items() if not third(i)} for d, v in per.items()},
            {d: {i: g for i, g in v.items() if third(i)} for d, v in per.items()}, False)


def measure(days: dict, part: dict, cfg: dict):
    got = [ndcg(score_day(days[d], cfg, set(want)), want) for d, want in part.items()]
    got = [x for x in got if x is not None]
    return sum(got) / len(got) if got else None


# ---------------------------------------------------------------- the climb

def climb(days: dict, tune: dict, cfg: dict, rounds: int = 3, say=lambda *_: None) -> dict:
    """Up to `rounds` passes over the numbers. A step is kept only when the tuning days improve by
    MIN_GAIN or more. The held-out part is never looked at here."""
    cfg = copy.deepcopy(cfg)
    start = now = measure(days, tune, cfg)
    if start is None:
        raise ValueError("not enough grades yet: some stories need different grades on the same day")
    kept, moved, tried = [], set(), 0
    for r in range(1, rounds + 1):
        better = False
        for path, top in KNOBS:
            old = get(cfg, path)
            if not isinstance(old, (int, float)) or isinstance(old, bool) or old == 0:
                continue
            best = None
            for f in STEPS:
                new = round(old * f, 4)
                if top is not None:
                    new = min(new, top)
                if new == old:
                    continue
                trial = copy.deepcopy(cfg)
                put(trial, path, new)
                got = measure(days, tune, trial)
                tried += 1
                if abs(got - now) > 1e-9:
                    moved.add(path)
                if got >= now + MIN_GAIN and (best is None or got > best[0]):
                    best = (got, new)
            if best:
                put(cfg, path, best[1])
                kept.append({"round": r, "number": path, "old": old, "new": best[1],
                             "before": round(now, 4), "after": round(best[0], 4)})
                say(f"round {r}: {path} {old} -> {best[1]}  ({now:.3f} -> {best[0]:.3f})")
                now, better = best[0], True
        if not better:
            break
    return {"config": cfg, "start": start, "end": now, "kept": kept, "tried": tried,
            "no_effect": [p for p, _ in KNOBS if get(cfg, p) and p not in moved]}


def top_list(d: dict, cfg: dict, n: int = TOP) -> list:
    s, names = score_day(d, cfg), {t["id"]: t["headline"] for t, _ in gradable(d)}
    return [names[i] for i in sorted(names, key=lambda i: -s[i])[:n]]


# ---------------------------------------------------------------- commands

def cmd_check(a, root=None):
    cfg, bad = store._cfg(root), 0
    days = load_days(root)
    for day, d in days.items():
        s = score_day(d, cfg)
        same = sum(math.isclose(s[t["id"]], e.get("score") or 0, rel_tol=0.02, abs_tol=1e-6) for t, _, e in d["rows"])
        bad += same < len(d["rows"])
        print(f"{day}: {len(d['rows'])} stories, {same} score the same as in the feed")
    if not days:
        print("No saved days yet. Run some research first.")
    elif bad:
        print(f"{bad} day(s) differ: they were ranked with other numbers, or before a change to rank.py. "
              "That's fine for tuning.")


def cmd_sample(a, root=None):
    done = {k for k, v in load_grades(root).items() if a.by in v}
    picks = sample(load_days(root), a.n, a.seed, done)
    for p in picks:
        print(f"{p['key']}\t{p['headline']}" + ("\t[unconfirmed]" if p["unconfirmed"] else "") + (f"\t({p['angle']})" if p["angle"] else ""))


def cmd_grade(a, root=None):
    n = save_grades(sys.stdin.read().splitlines(), a.by, load_days(root), root)
    print(f"Saved {n} grades by {a.by}. {len(merged(load_grades(root)))} stories graded in all.")


def cmd_agree(a, root=None):
    g = load_grades(root)
    judges = sorted({b for v in g.values() for b in v} - {"me"})
    if not judges:
        print("No judges' grades yet.")
    for j in judges:
        share, pairs = agreement(g, j)
        print(f"{j}: " + ("no pairs you both graded" if share is None else
                          f"same order as you in {share:.0%} of {pairs} pairs (50% is chance, aim for 75% or more)"))


def cmd_climb(a, root=None):
    days, cfg, grades = load_days(root), store._cfg(root), load_grades(root)
    if a.without:
        grades = {k: {b: g for b, g in v.items() if b not in a.without} for k, v in grades.items()}
    tune, held, whole = split(days, merged(grades))
    out = climb(days, tune, cfg, a.rounds, print)
    before, after = measure(days, held, cfg), measure(days, held, out["config"])
    known = before is not None
    good = bool(out["kept"]) and known and after > before + 1e-9     # a tie proves nothing
    print(f"\ntried {out['tried']} changes, kept {len(out['kept'])}")
    print(f"tuning   {out['start']:.3f} -> {out['end']:.3f}")
    print(f"held out {before:.3f} -> {after:.3f}" if known else "held out: too few grades to measure")
    if not whole:
        print("Fewer than 3 graded days, so stories were held out instead of days: treat this as a rough guess.")
    print("no effect on these days: " + (", ".join(out["no_effect"]) or "none"))
    path = tuning_dir(root) / "proposal.json"
    if not good:
        path.unlink(missing_ok=True)
        print("\nNo proposal: " + ("nothing helped." if not out["kept"] else "too few grades to check it. Grade some more stories." if not known
                                   else "the held-out part got no better.")
              + " Your numbers stay as they are.")
        return
    changes = {}
    for k in out["kept"]:
        changes.setdefault(k["number"], {"old": k["old"]})["new"] = k["new"]
    note = {"at": datetime.now().strftime("%Y-%m-%d %H:%M"), "changes": changes,
            "tuning": [round(out["start"], 4), round(out["end"], 4)], "held_out": [round(before, 4), round(after, 4)],
            "graded": sum(len(v) for v in (*tune.values(), *held.values())), "whole_days_held_out": whole,
            "no_effect": out["no_effect"]}
    store._write_json(path, {"note": note, "config": out["config"]})
    day = max(days)
    print(f"\nProposal saved. The top {TOP} of {day}:")
    for label, c in (("now", cfg), ("proposed", out["config"])):
        print(f"  {label}")
        for n, h in enumerate(top_list(days[day], c), 1):
            print(f"  {n:>2}. {h}")


def cmd_apply(a, root=None):
    path = tuning_dir(root) / "proposal.json"
    p = store._read_json(path, None)
    if not p:
        raise SystemExit("There's no proposal to apply. Run climb first.")
    mine = store._root(root) / "config" / CONFIG
    if mine.is_file():
        keep = tuning_dir(root) / f"{mine.stem}-{datetime.now():%Y%m%d-%H%M%S}.json"
        keep.write_text(mine.read_text())
        print(f"Kept your old numbers in {keep}")
    mine.parent.mkdir(parents=True, exist_ok=True)
    store._write_json(mine, {**p["config"], "_tuned": p["note"]})
    path.unlink()
    print(f"Saved {mine}. New runs use it. To re-rank a day you have: ./feed research feed --day <day>")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)
    sp.add_parser("check").set_defaults(f=cmd_check)
    s = sp.add_parser("sample"); s.add_argument("--n", type=int, default=40); s.add_argument("--seed", type=int, default=1)
    s.add_argument("--by", default="me", help="leave out what this grader already graded"); s.set_defaults(f=cmd_sample)
    s = sp.add_parser("grade"); s.add_argument("--by", default="me"); s.set_defaults(f=cmd_grade)
    sp.add_parser("agree").set_defaults(f=cmd_agree)
    s = sp.add_parser("climb"); s.add_argument("--rounds", type=int, default=3)
    s.add_argument("--without", action="append", default=[], help="ignore this judge's grades"); s.set_defaults(f=cmd_climb)
    sp.add_parser("apply").set_defaults(f=cmd_apply)
    a = p.parse_args(argv)
    try:
        a.f(a)
    except ValueError as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    main()
