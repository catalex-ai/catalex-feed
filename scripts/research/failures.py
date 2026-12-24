"""What failed in a research run, and picking it up again.

research/days/<day>/failures.jsonl is the log. Commands add to it by themselves: capture.mjs for a page that
wouldn't open (scripts/browser/failures.mjs writes the same lines), the collectors for a source that didn't
answer. The run adds what only it can see (an agent that never came back). A line with `fixed` clears its key,
so what is left is what still needs doing. Some failures need no line: they show in the day's own files.

Continue picks a run that died up at its first unfinished step. Repair retries what the log still holds."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import accounts, rank, store

DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WINDOW = timedelta(hours=24)        # older than this, a run's news is stale: start fresh instead
QUIET = 30 * 60                     # a run nobody can look up counts as going while its files keep changing
MAX_REPAIRS = 3                     # a part that failed in this many repair passes is given up
ROLES = ("source", "sweep", "topic", "summarise", "map", "judge", "shots", "follows", "momentum")
PARTS = {"source": "sources", "signed-out": "platforms", "sweep": "platforms", "capture": "posts and searches", "page": "linked articles",
         "topic": "story researchers", "summarise": "article summaries", "map": "story grouping", "judge": "story scoring",
         "shots": "screenshot checks", "follows": "follow suggestions", "momentum": "growth checks"}
# Worth another try: the connection or the site was down. A 404, a paywall or a login page will fail again.
TRANSIENT = re.compile(r"time?d? ?out|net::|HTTP(?: Error)? (?:5\d\d|429|408)|URLError|Connection|nodename|resolve|not read|RemoteDisconnected|SSL|unreachable", re.I)


def transient(why) -> bool:
    return bool(TRANSIENT.search(str(why)))


def _dir(day, root) -> Path:
    return Path(root or store.ROOT) / "research" / "days" / store.check_day(day)


def _run(day, root) -> dict:
    return store._read_json(_dir(day, root) / "run.json", {})


# ---------------------------------------------------------------- the log
def _counts() -> bool:
    """A dig or Find more from the phone has nothing to do with the day's run."""
    return not os.environ.get("FEED_UNATTENDED") or bool(os.environ.get("FEED_SESSION"))


def _add(day, root, **line):
    if not _counts():
        return
    path = _dir(day, root) / "failures.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:           # one short line per write, so commands running at once don't mix
        f.write(json.dumps({"at": store._now_iso(), **line}, ensure_ascii=False) + "\n")


def _lines(day, root) -> list:
    out = []
    try:
        text = (_dir(day, root) / "failures.jsonl").read_text()
    except OSError:
        return out
    for raw in text.splitlines():
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def fail(day, key, why, root=None, **fields):
    _add(day, root, key=key, why=" ".join(str(why or "no reason given").split())[:300], **fields)


def fixed(day, key, root=None):
    if any(d.get("key") == key for d in _lines(day, root)):
        _add(day, root, key=key, fixed=True)


def start_repair(day, root=None):
    _add(day, root, repair=True)


def _safe(url) -> str:
    """A web address that can go between double quotes in a shell command."""
    return re.sub(r"[\"$`\\\s]", lambda m: f"%{ord(m.group(0)):02X}", str(url))


def _retry(day, f) -> str:
    kind, _, name = f["key"].partition("|")
    if kind == "source":
        return f"./feed research {name.split('|')[0]} --day {day}"
    if kind == "capture":
        cmd, plat, o = f.get("cmd"), f.get("platform"), f.get("opts") or {}
        flags = "".join(f" --{k}" if v is True else f" --{k} {v}" for k, v in o.items()
                        if k in ("news", "profile", "scroll", "max", "trending") and re.fullmatch(r"[\w-]+", str(v)))
        go = f'node scripts/browser/capture.mjs {cmd}{"" if cmd == "page" else f" {plat}"} "{_safe(f.get("url"))}" --day {day}{flags}'
        if o.get("profile"):
            return go
        return go + f" | ./feed research add --day {day} " + ("--discovery --show -" if cmd == "list" else "--lead -")
    if kind == "page":
        return f"./feed research expand --day {day}"
    if kind in ("sweep", "signed-out"):
        return f"start the research-platform agent for {name} again (step 2.3)"
    return {"topic": f"continue or start the research-topic agent for {name} (step 5.3)",
            "summarise": f"start a research-summarise agent for {name}'s required pages",
            "judge": "start research-judge: judge the topics with judged false"}.get(kind, f"do the {PARTS[kind]} step again")


def listing(day, root=None) -> list:
    """Everything that failed in the day's latest run and isn't fixed. state: open (worth another try),
    waiting (a person has to sign in first) or gave_up (failed in three repairs)."""
    run = _run(day, root)
    started = rank.parse_time(run.get("started"))
    found, repair = {}, 0
    for d in _lines(day, root):
        at = rank.parse_time(d.get("at"))
        if started and at and at < started:
            continue
        if d.get("repair"):
            repair += 1
        elif d.get("fixed"):
            found.pop(d.get("key"), None)
        elif isinstance(d.get("key"), str) and d["key"].partition("|")[0] in PARTS:
            old = found.get(d["key"]) or {"repairs": set()}
            found[d["key"]] = {**d, "repairs": old["repairs"] | ({repair} if repair else set())}

    def also(key, why, **more):
        found.setdefault(key, {"key": key, "why": why, "repairs": set(), **more})

    pages = store._read_json(_dir(day, root) / "pages.json", {})
    for p in pages.values() if isinstance(pages, dict) else []:
        if p.get("status") == "failed" and transient(p.get("error")):
            also(f"page|{p.get('id')}", p["error"], url=p.get("url"))
    if (run.get("round") or 0) >= 1:            # past the sweep and the first map
        have = {it.get("platform") for it in store.load_pool(day, root).values()}
        skip = set(run.get("limited") or {}) | {k.partition("|")[2] for k in found if k.startswith("signed-out|")}
        for p in agents(run).get("platform") or {}:
            if (p if p != "web-news" else "web") not in have | skip:
                also(f"sweep|{p}", "it brought back nothing")
        n = sum(1 for t in store.load_topics(day, root) if not t.get("kind"))
        if n:
            also("judge|topics", f"{n} stories were never scored")

    signed_in = None
    out = []
    for key, f in found.items():
        kind, _, name = key.partition("|")
        state = "gave_up" if len(f["repairs"]) >= MAX_REPAIRS else "open"
        if kind == "signed-out":
            if signed_in is None:
                signed_in = {a["platform"] for a in accounts.states(Path(root or store.ROOT)) if a["state"] == "signed_in"}
            state = state if name in signed_in else "waiting"
        elif key == "source|newsletters" and accounts.lark(Path(root or store.ROOT))["state"] != "signed_in":
            state = "waiting"
        out.append({"key": key, "part": PARTS[kind], "why": f.get("why"), "state": state, "url": f.get("url"), "retry": _retry(day, f)})
    order = list(PARTS)
    return sorted(out, key=lambda f: order.index(f["key"].partition("|")[0]))


# ---------------------------------------------------------------- is it going, and how did it end
def agents(run) -> dict:
    """The run's agents, with those from before it was continued (their ids no longer work)."""
    out = {}
    for part in (run.get("agents_before") or {}, run.get("agents") or {}):
        for role, slot in part.items():
            out[role] = {**out.get(role, {}), **(slot if isinstance(slot, dict) else {})}
    return out


def _processes() -> str:
    try:
        return subprocess.run(["ps", "-Awwo", "command="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _ended(run) -> bool:
    a, b = rank.parse_time(run.get("started")), rank.parse_time(run.get("ended"))
    return bool(a and b and b >= a)


def going(day, root=None) -> bool:
    """Is a run for this day still at work? One the app started is looked up by its session id."""
    run = _run(day, root)
    if not run.get("started"):
        return False
    if run.get("session"):
        return f"--session-id {run['session']} " in _processes().replace("\n", " \n")      # the run itself, not a command naming it
    if _ended(run):
        return False
    return time.time() - _touched(day, root) < QUIET


def has_session(day, root=None) -> bool:
    return bool(_run(day, root).get("session"))


def _touched(day, root) -> float:
    last = 0
    for name in ("run.json", "pool.jsonl", "topics.json", "pages.json", "feed.json"):
        try:
            last = max(last, (_dir(day, root) / name).stat().st_mtime)
        except OSError:
            pass
    return last


def last_run(root=None) -> dict:
    """The latest run, for the app: its state (none, running, interrupted, finished) and what can be done."""
    days = Path(root or store.ROOT) / "research" / "days"
    names = sorted((d.name for d in days.iterdir() if DAY_RE.match(d.name)), reverse=True) if days.is_dir() else []
    day = next((n for n in names if _run(n, root).get("started")), None)
    if not day:
        return {"state": "none", "can_continue": False, "can_repair": False}
    run = _run(day, root)
    state = "running" if going(day, root) else "finished" if _ended(run) else "interrupted"
    out = {"day": day, "state": state, "started": run["started"], "ended": run.get("ended") if state == "finished" else None,
           "can_continue": False, "can_repair": False}
    began = rank.parse_time(run["started"])
    if state == "running" or not began or datetime.now(timezone.utc) - began > WINDOW:
        return out
    fs = listing(day, root)
    todo, parts = [f for f in fs if f["state"] == "open"], {}
    for f in todo:
        parts[f["part"]] = parts.get(f["part"], 0) + 1
    out.update(can_continue=state == "interrupted", can_repair=bool(todo), failed=len(todo),
               parts=[{"name": k, "n": n} for k, n in parts.items()], gave_up=sum(f["state"] == "gave_up" for f in fs),
               waiting=[("Newsletters need a Lark login" if f["key"].startswith("source") else
                         f"{accounts.PLATFORMS.get(f['key'].partition('|')[2], 'A site')} needs signing in") for f in fs if f["state"] == "waiting"])
    if state == "interrupted":
        out["why"] = (run.get("stopped") or {}).get("why")
        out["step"] = resume_point(day, root)["title"]
    return out


def stopped(day, session, why, root=None):
    """The server saw this run's process end without finishing."""
    path = _dir(day, root) / "run.json"
    if not path.exists():
        return
    with store._lock(path):
        j = store._read_json(path, {})
        if j.get("session") != session or _ended(j):
            return
        j["stopped"] = {"at": store._now_iso(), "why": str(why)[-300:]}
        store._write_json(path, j)


# ---------------------------------------------------------------- picking it up again
STEPS = {"sweep": 2, "map": 3, "shots": 4, "rounds": 5, "follows": 6, "rank": 7, "end": 8}


def resume_point(day, root=None) -> dict:
    """The first unfinished step, by its number in SKILL.md."""
    p, run = store.run_progress(day, root=root), _run(day, root)
    key = p["current"] or "end"
    out = {"step": STEPS[key], "title": next(s["title"] for s in p["steps"] if s["key"] == key)}
    if key == "sweep":
        out["already_swept"] = sorted(d.split(":", 1)[1] for d in run.get("done") or [] if d.startswith("sweep:"))
    if key == "rounds":
        out["round"] = max(1, run.get("round") or 0)
    return out


def continue_run(day, root=None, session=None) -> dict:
    """Mark a run that died as going again. The hours it worked count towards its limit; the hours it lay
    dead don't, and it always gets at least one more."""
    path = _dir(day, root) / "run.json"
    if not _run(day, root).get("started"):
        raise ValueError("There is no run to continue that day.")
    touched = datetime.fromtimestamp(_touched(day, root), timezone.utc)
    with store._lock(path):
        j = store._read_json(path, {})
        if _ended(j):
            raise ValueError("That run finished: there is nothing to continue.")
        used = store.run_hours(j, touched) or 0
        limit = (j.get("limits") or {}).get("hours") or 3
        j.update(continued_at=store._now_iso(), hours_used=round(max(0, min(used, limit - 1)), 3), agents_before=agents(j))
        for k in ("agents", "stopped", "session"):
            j.pop(k, None)
        if session:
            j["session"] = session
        store._write_json(path, j)
    return j
