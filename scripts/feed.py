#!/usr/bin/env python3
"""ScrollSitter: your own research feed. ./feed help

The app lives in this repo. Everything it collects, and every key, lives in a separate data folder
(FEED_DATA, by default ../scrollsitter-data), so this repo can stay public. Standard library only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit(f"The feed needs Python 3.10 or newer, and python3 here is {sys.version.split()[0]}. "
             "Install a newer one (brew install python), then try again.")

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE / "scripts"))


def die(msg: str, code: int = 1):
    print(msg, file=sys.stderr)
    sys.exit(code)


# ---------------------------------------------------------------- the data folder

def init_data(root: Path) -> list:
    """Create what the data folder needs and return what was made. Never overwrites a file."""
    made = []
    for d in ("research/days", "config", "credentials"):
        (root / d).mkdir(parents=True, exist_ok=True)
    os.chmod(root / "credentials", 0o700)
    for name, dest in (("gitignore", ".gitignore"), ("README.md", "README.md"), ("voice.md", "voice.md")):
        if not (root / dest).exists():
            shutil.copyfile(CODE / "templates" / "data" / name, root / dest)
            made.append(dest)
    return made


def cmd_init(a):
    _, store = _research()
    made = init_data(store.ROOT)
    print(f"Data folder: {store.ROOT}" + (f"  (made {', '.join(made)})" if made else "  (already set up)"))
    if not (store.ROOT / ".git").exists():
        subprocess.run(["git", "init", "-q", "-b", "main", str(store.ROOT)], check=True)
        print("It's a git repo now. To back it up, give it a PRIVATE remote, then run ./feed sync:\n"
              f"  cd {store.ROOT} && gh repo create scrollsitter-data --private --source . --remote origin")
    print("Next: ./feed doctor, then ./feed login if you want X, Instagram, Reddit and Substack too")


def cmd_serve(a):
    """The feed for your phone: HTTPS through Tailscale Serve, research routes only."""
    _, store = _research()
    init_data(store.ROOT)
    import feed_server
    feed_server.serve(a.host, a.port)


def node_major():
    """Node's major version, or None when it isn't there or won't say."""
    try:
        out = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.match(r"v(\d+)", out)
    return int(m[1]) if m else None


def claude_signed_in():
    """True or False from `claude auth status`; None when this version can't tell us."""
    try:
        out = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, timeout=20,
                             stdin=subprocess.DEVNULL).stdout
        return bool(json.loads(out)["loggedIn"])
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        return None


def cmd_doctor(a):
    """What this machine has, and which part of the feed needs it."""
    _, store = _research()
    bad = False

    def row(ok, what, fix, need=False):
        nonlocal bad
        bad = bad or (need and not ok)
        print(f"{'ok  ' if ok else 'FIX ' if need else 'note'} {what}" + ("" if ok else f"\n      -> {fix}"))
    row((store.ROOT / "research").is_dir(), f"data folder: {store.ROOT}", "./feed init", True)
    row(bool(shutil.which("claude")), "claude (does the research and writing)", "install Claude Code, then run `claude` once to sign in", True)
    if shutil.which("claude") and claude_signed_in() is False:
        row(False, "claude is signed in", "run `claude` once and sign in", True)
    node = node_major()
    row(bool(node and node >= 20), "node 20 or newer (drives the research browser)",
        f"this is Node {node}: install Node 20 or newer" if node else "install Node 20 or newer (brew install node)", True)
    row((CODE / "scripts/browser/node_modules/playwright-core").is_dir(), "browser packages", "npm ci --prefix scripts/browser", True)
    chrome = Path("/Applications/Google Chrome.app").exists() or bool(shutil.which("google-chrome"))
    row(chrome, "Google Chrome", "install Google Chrome", True)
    from research import accounts
    row(any(s["state"] == "signed_in" for s in accounts.states(store.ROOT)),
        f"research accounts: {accounts.summary(store.ROOT)}", "optional: ./feed login   (docs/research-accounts.md)")
    from feed_server import tailscale_bin
    row(bool(tailscale_bin()), "tailscale (opens the feed on your phone)", "docs/phone.md; without it the feed opens on this machine only")
    tools = [t for t in ("yt-dlp", "ffmpeg", "mlx_whisper") if not shutil.which(t)]
    row(not tools, "yt-dlp, ffmpeg, mlx_whisper (reel transcripts and voice notes)",
        f"missing {', '.join(tools)}: brew install yt-dlp ffmpeg; uv tool install --python 3.13 mlx-whisper (Apple silicon)")
    row(bool(shutil.which("lark-cli")), "lark-cli (reads newsletters from a Lark mailbox)", "optional: without it, RSS still covers most of them")
    print("Fix the lines marked FIX." if bad else "Good to go: ./feed serve")
    if bad:
        sys.exit(1)


def cmd_login(a):
    """Opens Chrome and goes through the sites one by one while you sign in."""
    _, store = _research()
    from research import accounts
    bad = [s for s in a.sites if s != "all" and s not in accounts.PLATFORMS]
    if bad:
        die(f"Unknown site: {', '.join(bad)}. Use {', '.join(accounts.PLATFORMS)} or all.")
    if not shutil.which("node"):
        die("This needs Node 20 or newer: brew install node")
    if not (CODE / "scripts/browser/node_modules/playwright-core").is_dir():
        die(f"The browser packages are missing. In {CODE}, run: npm ci --prefix scripts/browser")
    init_data(store.ROOT)
    try:
        r = subprocess.run(["node", str(CODE / "scripts/browser/research.mjs"), "login", *a.sites],
                           env={**os.environ, "FEED_DATA": str(store.ROOT)})
    except KeyboardInterrupt:
        sys.exit(130)
    sys.exit(r.returncode)


def cmd_sync(a):
    """Commit the data folder and push it to its own remote. Refuses a GitHub remote it can't
    confirm is private: this folder holds your feed key and everything you've saved."""
    _, store = _research()

    def git(*args, check=True):
        r = subprocess.run(["git", "-C", str(store.ROOT), *args], capture_output=True, text=True)
        if check and r.returncode != 0:
            die(f"git {' '.join(args)} failed:\n{r.stderr}{r.stdout}")
        return r
    if not (store.ROOT / ".git").exists():
        die(f"{store.ROOT} isn't a git repo of its own. Run ./feed init first.")
    url = git("remote", "get-url", "--push", "origin", check=False).stdout.strip()
    if url:
        m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url)
        if m:
            r = subprocess.run(["gh", "repo", "view", m[1], "--json", "visibility", "-q", ".visibility"],
                               capture_output=True, text=True) if shutil.which("gh") else None
            seen = r.stdout.strip() if r and r.returncode == 0 else "unknown"
            if seen != "PRIVATE":
                die(f"Not pushing: {m[1]} is {seen.lower()}, and this folder is personal. It needs to be a private repo "
                    "(checked with the GitHub CLI, gh).")
    git("add", "-A")
    if git("diff", "--cached", "--quiet", check=False).returncode != 0:
        git("commit", "-m", a.message or f"Feed data {dt.date.today().isoformat()}")
    if not url:
        print("Committed. There's no remote, so nothing was pushed.")
        return
    if git("ls-remote", "--heads", "origin", "HEAD", "main").stdout.strip():
        git("pull", "--no-rebase", "--no-edit", "origin", "main")
    git("push", "-u", "origin", "HEAD:main")
    print("Synced.")


# ---------------------------------------------------------------- research feed

def _research():
    from research import collect, store
    return collect, store


def _rday(a):
    day = a.day or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        die("--day is YYYY-MM-DD")
    return day


def cmd_research_rss(a):
    collect, store = _research()
    print(f"{collect.rss(_rday(a), since_hours=a.hours, root=store.ROOT)} new rss items")


def cmd_research_github(a):
    collect, store = _research()
    print(f"{collect.github_trending(_rday(a), root=store.ROOT)} new trending repos")


def cmd_research_leads(a):
    _, store = _research()
    if a.add:
        try:
            r = store.add_leads(_read_items(a.add, _rday(a), "leads", records=True), root=store.ROOT, day=_rday(a))
        except ValueError as e:
            die(str(e))
        print(f"{len(r['added'])} new, {len(r['updated'])} updated" + "".join(f"\n  skipped {s}" for s in r["skipped"]))
        return
    for e in store.list_leads(root=store.ROOT, platform=a.platform, kind=a.kind, top=a.top, day=_rday(a)):
        print(json.dumps(e, ensure_ascii=False))


def _pages():
    _, store = _research()
    from research import pages
    return pages, store


def cmd_research_expand(a):
    pages, store = _pages()
    r = pages.expand(_rday(a), root=store.ROOT, topic=a.topic, in_feed=not a.all, max_pages=a.max)
    print(f"{r['fetched']} pages read, {r['failed']} couldn't be read (of {r['tried']} links)")


def cmd_research_pages(a):
    """Page cards for deciding (site, title, words, a short preview): never the full text."""
    pages, store = _pages()
    day = _rday(a)
    topics = [t.strip() for t in (a.topics or "").split(",") if t.strip()]
    if a.add_url:
        try:
            print(json.dumps(pages.add_url(day, a.add_url, root=store.ROOT, topics=topics), ensure_ascii=False))
        except ValueError as e:
            die(str(e))
        return
    for flag, status in ((a.require, "required"), (a.skip, "skipped")):
        if flag:
            ids = [x for x in re.split(r"[\s,]+", flag) if x]
            try:
                r = pages.mark(day, ids, status, root=store.ROOT, topics=topics)
            except ValueError as e:
                die(str(e))
            print(f"{len(r['marked'])} pages {status}" + (f"; not found or unreadable: {' '.join(r['missing'])}" if r["missing"] else ""))
            return
    for c in pages.list_cards(day, root=store.ROOT, topic=a.topic, status=a.status):
        print(json.dumps(c, ensure_ascii=False))


def cmd_research_page(a):
    """The Haiku summariser's view of one page: its link and whole text."""
    pages, store = _pages()
    try:
        r, text = pages.full_text(_rday(a), a.page_id, root=store.ROOT)
    except ValueError as e:
        die(str(e))
    words = text.split()
    if len(words) > 12000:   # a book-length page: the first 12,000 words carry the gist, and Haiku can hold them
        text = " ".join(words[:12000]) + f"\n\n[cut: the page goes on for {len(words) - 12000} more words]"
    print(f"URL: {r.get('final_url') or r['url']}\nTITLE: {r.get('title', '')}\nTOPICS: {', '.join(r.get('topics', []))}\n\n{text}")


def cmd_research_summary(a):
    pages, store = _pages()
    try:
        r = pages.set_summary(_rday(a), a.page_id, _input_text(a.file, _rday(a)), root=store.ROOT)
    except ValueError as e:
        die(str(e))
    print(f"summary saved: {r['words']} words, item {r['item']}, topics {', '.join(r['topics']) or 'none'}")


def cmd_research_newsletters(a):
    collect, store = _research()
    try:
        n = collect.newsletters(_rday(a), root=store.ROOT)
    except RuntimeError as e:
        die(str(e))
    print(f"{n} new newsletters")


RECORD_KEYS = {"items": "item_ids", "lead": "lead_id", "gap": "gaps", "topic": "topics", "ask": "asks",
               "event": "event_at", "same": "same_as"}
RECORD_LISTS = {"item_ids", "topics"}


def _count_value(v: str):
    """"1.9M" -> 1900000; anything that isn't a clean count stays as written."""
    m = re.fullmatch(r"([\d.,]+)\s*([KkMmBb]?)", v.strip())
    if not m:
        return v
    try:
        n = float(m.group(1).replace(",", "")) * {"k": 1e3, "m": 1e6, "b": 1e9}.get(m.group(2).lower(), 1)
    except ValueError:
        return v
    return int(round(n))


def _read_records(text: str) -> list:
    """Records as `key: value` lines, one blank line between records. The agents' shell refuses a
    heredoc holding braces with quotes, so they write topics and follows this way instead of JSON.
    `items:` and `topics:` take ids split by spaces or commas; each `gap:` line adds one gap
    (`gap: none` for no gaps)."""
    out, cur = [], {}
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            if cur:
                out.append(cur)
                cur = {}
            continue
        if ":" not in line:
            die(f"line {n} isn't `key: value`")
        k, v = line.split(":", 1)
        k, v = k.strip().lower(), v.strip()
        k = RECORD_KEYS.get(k, k)
        if k in RECORD_LISTS:
            cur[k] = cur.get(k, []) + [x for x in re.split(r"[\s,]+", v) if x]
        elif k in ("gaps", "asks"):
            cur.setdefault(k, [])
            if v.lower() not in ("none", "-", ""):
                cur[k].append(v)
        elif k == "fit":
            # `fit: x | why it works on X` (one line per platform), or `fit: none`
            cur.setdefault("fit", {})
            if v.lower() not in ("none", "-", ""):
                plat, _, why = v.partition("|")
                plat = plat.strip().lower()
                if not why.strip():
                    die(f"line {n}: fit is `platform | reason`")
                cur["fit"][plat] = why.strip()
        elif k in ("angle", "new_to_add"):
            cur[k] = "" if v.lower() in ("none", "-") else v
        elif k == "followers":
            cur[k] = _count_value(v)
        else:
            cur[k] = v
    if cur:
        out.append(cur)
    return out


def _input_text(src: str, day: str) -> str:
    """Input for the run's commands: - (stdin), or a file inside research/days/<day>/. Nothing else,
    so these commands can't read files a job's own Read rules keep from it (~/.config, data/, ~/.ssh)."""
    if src == "-":
        return sys.stdin.read()
    _, store = _research()
    base = store.day_dir(day, store.ROOT).resolve()
    path = Path(src).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        die(f"input is - (stdin) or a file inside research/days/{day}/")
    return path.read_text()


def _read_items(src: str, day: str, what: str = "items", records: bool = False) -> list:
    """A JSON list, one JSON object or JSON lines (what capture.mjs prints); with records, also
    `key: value` records (topics --set and follows --add). Errors name the line, never its text."""
    text = _input_text(src, day).strip()
    if not text:
        return []
    if text[0] not in "[{":
        if records:
            return _read_records(text)
        die(f"expected JSON ({what}): a list, an object or JSON lines")
    try:
        data = json.loads(text)
        return data if isinstance(data, list) else [data]
    except ValueError:
        pass
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                die(f"line {n} isn't JSON")
    if not all(isinstance(x, dict) for x in out):
        die(f"expected JSON objects ({what})")
    return out


def cmd_research_add(a):
    _, store = _research()
    items = _read_items(a.file, _rday(a))
    if not all(isinstance(x, dict) and x.get("url") for x in items):
        die("every item needs a url")
    mode = "discovery" if a.discovery else "lead" if a.lead else "momentum" if a.momentum else None
    tags = [t.strip() for t in (a.topics or "").split(",") if t.strip()]
    for it in items:
        it["topics"] = list(dict.fromkeys(list(it.get("topics") or []) + tags))
    print(f"{store.add_items(_rday(a), items, root=store.ROOT, mode=mode)} new items")
    # a page capture carries the page's whole text: keep it as a page, for the Haiku summariser
    from research import pages
    for it in items:
        if it.get("full_text") and it.get("platform") == "web":
            pages.register(_rday(a), it["url"], root=store.ROOT, text=it["full_text"], title=it.get("title"),
                           topics=it.get("topics") or [])
    if a.show:
        ids = [store.item_id(it["url"]) for it in items]
        for it in store.pool_view(_rday(a), root=store.ROOT, ids=ids, brief=True):
            it["text"] = it["text"][:160]
            print(json.dumps(it, ensure_ascii=False))


def cmd_research_shotless(a):
    _, store = _research()
    for tid, url in store.shotless(_rday(a), a.top, root=store.ROOT):
        print(f"{tid} | {url}")


def cmd_research_check(a):
    _, store = _research()
    if a.ok == a.bad:
        die("say --ok or --bad")
    try:
        it = store.check_shot(_rday(a), a.item_id, a.ok, root=store.ROOT)
    except (KeyError, ValueError) as e:
        die(str(e.args[0]))
    print(f"{a.item_id}: shot {'ok' if a.ok else 'cleared'} ({it.get('platform')} {it.get('url')})")


def cmd_research_pool(a):
    _, store = _research()
    ids = [x for x in (a.ids or "").split(",") if x]
    for it in store.pool_view(_rday(a), root=store.ROOT, topic=a.topic, platform=a.platform,
                              unchecked=a.unchecked, brief=a.brief, in_feed=a.in_feed, ids=ids, new=a.new):
        print(json.dumps(it, ensure_ascii=False))


def cmd_research_topics(a):
    _, store = _research()
    day = _rday(a)
    if a.absorb:
        print(f"{store.absorb_tags(day, root=store.ROOT)} tagged items joined their topics")
        return
    if a.set:
        try:
            r = store.set_topics(day, _read_items(a.set, day, "topics", records=True), root=store.ROOT, partial=a.partial)
        except ValueError as e:
            die(str(e))
        store.run_state(day, root=store.ROOT, mapped_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
        print(f"{r['topics']} topics" + (f"; dropped (no pool items): {', '.join(r['dropped'])}" if r["dropped"] else ""))
        return
    if a.brief:                 # every headline in one go: a job can't read a longer output back
        for t in store.load_topics(day, root=store.ROOT):
            how = t.get("interest") if t.get("interest") is not None else "judged"
            print(f"{t['id']} | {how if t.get('fit') is not None else 'new'} | {t.get('headline')}" + (f" | {t['theme']}" if t.get("theme") else ""))
        return
    scores = {e["id"]: e for e in json.loads((store.day_dir(day, store.ROOT) / "feed.json").read_text() or "[]")} \
        if (store.day_dir(day, store.ROOT) / "feed.json").is_file() else {}
    pool = store.load_pool(day, root=store.ROOT)
    for t in store.load_topics(day, root=store.ROOT):
        items = [pool[i] for i in t.get("item_ids", []) if i in pool]
        tagged = sum(1 for k, it in pool.items() if t["id"] in (it.get("topics") or []) and k not in t.get("item_ids", []))
        print(json.dumps({"id": t["id"], "headline": t.get("headline"), "score": scores.get(t["id"], {}).get("score"),
                          "tagged_not_listed": tagged,
                          "rank": scores.get(t["id"], {}).get("rank"), "items": len(items),
                          "platforms": sorted({i.get("platform") for i in items if i.get("platform")}),
                          "lead_id": t.get("lead_id"), "gaps": t.get("gaps") or [], "status": t.get("status"),
                          "researched": bool(t.get("research_md")),
                          "theme": t.get("theme"), "kind": t.get("kind"), "event_at": t.get("event_at"),
                          "fits": sorted((t.get("fit") or {}).keys()) if t.get("fit") is not None else None,
                          "interest": t.get("interest"), "audience": t.get("audience"), "confidence": t.get("confidence"),
                          "judged": t.get("fit") is not None}, ensure_ascii=False))


FRESH = ("continued_at", "hours_used", "stopped", "done", "agents", "agents_before", "session")


def cmd_research_run(a):
    _, store = _research()
    from research import failures
    session = os.environ.get("FEED_SESSION")
    if a.go_on:
        try:
            failures.continue_run(_rday(a), root=store.ROOT, session=session)
        except ValueError as e:
            die(str(e))
    if a.done and not re.fullmatch(r"sweep:[\w-]{1,40}", a.done):
        die("--done is sweep:PLATFORM (e.g. sweep:reddit)")
    updates = {"limits": {"rounds": a.rounds, "min_rounds": a.min_rounds, "hours": a.hours, "topic_agents": a.topic_agents},
               "round": a.round, "note": a.note, "done": a.done}
    if a.start:
        updates["started"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        updates["round"] = a.round if a.round is not None else 0
        defaults = {"rounds": 6, "min_rounds": 3, "hours": 3, "topic_agents": 6}
        updates["limits"] = {k: v if v is not None else defaults[k] for k, v in updates["limits"].items()}
        updates["limits"]["min_rounds"] = min(updates["limits"]["min_rounds"], updates["limits"]["rounds"])
        updates["drop"] = FRESH              # nothing of an earlier run that day
        updates["session"] = session
    if a.end:
        updates["ended"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    if a.agent:
        m = re.fullmatch(r"(topic|summarise|mapper|judge|platform):([\w.-]{1,80})=([\w-]{4,80})", a.agent.strip())
        if not m:
            die("--agent is ROLE:KEY=ID, ROLE one of topic, summarise, mapper, judge, platform (e.g. topic:grok-bots=a1b2c3d4)")
        store.note_agent(_rday(a), m[1], m[2], m[3], root=store.ROOT)
    j = store.run_state(_rday(a), root=store.ROOT, **updates)
    now = dt.datetime.now(dt.timezone.utc)
    j["now"] = now.isoformat(timespec="seconds")
    if j.get("started"):
        j["elapsed_hours"] = store.run_hours(j, now)
    if a.go_on:
        j["resume"] = failures.resume_point(_rday(a), store.ROOT)
    print(json.dumps(j, indent=1))


def cmd_research_failures(a):
    _, store = _research()
    from research import failures
    day, root = _rday(a), store.ROOT
    for flag in (a.fail, a.fixed):
        if flag and not re.fullmatch(rf"({'|'.join(failures.ROLES)}):[\w.:-]{{1,80}}", flag):
            die(f"Name the part as ROLE:NAME, ROLE one of {', '.join(failures.ROLES)} (e.g. topic:grok-bots, sweep:reddit)")
    if a.fail:
        failures.fail(day, a.fail.replace(":", "|", 1), a.why, root)
    if a.fixed:
        failures.fixed(day, a.fixed.replace(":", "|", 1), root)
    if a.repair:
        store.run_state(day, root=root, session=os.environ.get("FEED_SESSION"))
        failures.start_repair(day, root)
    fs = failures.listing(day, root)
    todo = [f for f in fs if f["state"] == "open"]
    print(f"{len(todo)} to repair" if todo else "Nothing to repair")
    done = set()
    for f in todo:
        print(f"\n{f['key']}\n  failed: {f['why']}" + (f"\n  again:  {f['retry']}" if f["retry"] not in done else "\n  again:  the same command as above"))
        done.add(f["retry"])
    for f in fs:
        if f["state"] != "open":
            print(f"\n{f['key']}: {'a person has to sign in first' if f['state'] == 'waiting' else 'given up after 3 repairs'}, leave it")


def cmd_research_follows(a):
    _, store = _research()
    if a.add:
        try:
            r = store.add_follows(_read_items(a.add, _rday(a), "follow suggestions", records=True), root=store.ROOT, day=a.day)
        except ValueError as e:
            die(str(e))
        print(f"{len(r['added'])} follow suggestions added" + "".join(f"\n  skipped {s}" for s in r["skipped"]))
        return
    for e in store.list_follows(root=store.ROOT):
        print(json.dumps(e, ensure_ascii=False))


def cmd_research_add_raw(a):
    collect, store = _research()
    day = _rday(a)
    base = store.day_dir(day, store.ROOT).resolve()
    if any(not Path(f).resolve().is_relative_to(base) for f in a.files):
        die(f"add-raw reads files inside research/days/{day}/ only")
    print(f"{collect.add_raw(day, a.files, root=store.ROOT)} new items")


def cmd_research_feed(a):
    _, store = _research()
    feed = store.build_feed(_rday(a), limit=a.limit, root=store.ROOT)
    for e in [e for e in feed if not e.get("hidden")][:10]:
        fit = ",".join(p for p in store.FIT_PLATFORMS if (e.get("fit") or {}).get(p)) or ("?" if e.get("fit") is None else "-")
        flag = " (repeat)" if e.get("repeat_of") else ""
        print(f"{e['rank']:>2}  {e['score']:.3f}  {e['headline']}  [fits {fit}]{flag}")
    need = a.limit or store._cfg(store.ROOT).get("per_platform", 30)
    counts = store.platform_counts(feed)
    print("per platform (above the bar / fit): " + "  ".join(
        f"{p} {c['above_bar']}/{c['fit']}" + (" SHORT" if c["above_bar"] < need else "") for p, c in counts.items()))
    unjudged = sum(1 for e in feed if not e.get("hidden") and e.get("fit") is None)
    if unjudged:
        print(f"{unjudged} stories not judged yet (no fit): run the judge")


def cmd_research_momentum(a):
    """The momentum round's list: the lead post of the top stories on each platform, to re-open with
    `capture.mjs item ... | ./feed research add --momentum`. `wait` says how many minutes are left
    before a second measurement counts (min_minutes after this run's first one)."""
    _, store = _research()
    day = _rday(a)
    cfg = store._cfg(store.ROOT)
    feed = json.loads((store.day_dir(day, store.ROOT) / "feed.json").read_text() or "[]")
    pool = store.load_pool(day, root=store.ROOT)
    started = store.rank.parse_time(store._read_json(store.day_dir(day, store.ROOT) / "run.json", {}).get("started"))
    n = a.top or 2 * cfg.get("per_platform", 30)
    want = {}
    for p in store.FIT_PLATFORMS:
        rows = sorted((e for e in feed if not e.get("hidden") and (e.get("parts") or {}).get("platform", {}).get(p)),
                      key=lambda e: -e["parts"]["platform"][p])[:n]
        for e in rows:
            want.setdefault(e["id"], e)
    now = dt.datetime.now(dt.timezone.utc)
    for tid, e in want.items():
        social = [pool[i] for i in e.get("item_ids", []) if i in pool and pool[i].get("platform") in store.rank.SOCIAL
                  and "#" not in (pool[i].get("url") or "")]
        if not social:
            continue
        lead = pool.get(e.get("lead_id")) if e.get("lead_id") in pool and pool[e["lead_id"]] in social else \
            max(social, key=lambda i: store.rank.item_reach(i, cfg))
        last = store.rank.parse_time(lead.get("measured_at") or lead.get("seen_at"))
        this_run = bool(last and started and last >= started)
        wait = max(0, cfg["momentum"]["min_minutes"] - (now - last).total_seconds() / 60) if this_run else None
        print(json.dumps({"topic": tid, "platform": lead.get("platform"), "url": lead.get("url"), "item": lead["id"],
                          "first_measure_this_run": this_run, "wait_minutes": round(wait) if wait is not None else None},
                         ensure_ascii=False))


def cmd_research_status(a):
    _, store = _research()
    day = _rday(a)
    pool = store.load_pool(day, root=store.ROOT)
    by = {}
    for it in pool.values():
        by[it.get("platform") or "?"] = by.get(it.get("platform") or "?", 0) + 1
    topics = store.load_topics(day, root=store.ROOT)
    done = sum(1 for t in topics if t.get("research_md"))
    noshot = sum(1 for it in pool.values() if it.get("platform") not in ("rss", "newsletter") and not it.get("shot"))
    print(f"{day}: {len(pool)} items  " + "  ".join(f"{k} {v}" for k, v in sorted(by.items())))
    print(f"topics: {len(topics) - done} open, {done} done;  {noshot} social items without a shot")
    shots = [it for it in pool.values() if it.get("shot")]
    ok = sum(1 for it in shots if it.get("shot_check") == "ok")
    cards = store.cards("feed", day, root=store.ROOT)
    checked = {Path(it["shot"]).name for it in shots if it.get("shot_check") == "ok"}
    leads_ok = sum(1 for c in cards if c["shot_url"].rsplit("/", 1)[-1] in checked)
    print(f"shots: {len(shots)} ({ok} checked ok, {len(shots) - ok} not checked);  cards: {len(cards)} with a shot, "
          f"{leads_ok} of them led by a checked shot")
    fol = json.loads((store.ROOT / "research" / "follows.json").read_text() or "[]") \
        if (store.ROOT / "research" / "follows.json").is_file() else []
    print(f"follow suggestions: {len(fol)} ({sum(1 for f in fol if f.get('day') == day)} from {day})")

def cmd_research_reel(a):
    _, store = _research()
    from research import reel
    day = _rday(a)
    item = store.load_pool(day, root=store.ROOT).get(a.item_id)
    if not item:
        die(f"no item {a.item_id} in {day}'s pool")
    if item.get("platform") != "instagram":
        die(f"{a.item_id} is not an instagram reel")
    missing = reel.missing_tools()
    if missing:
        die("missing " + ", ".join(missing) + ": brew install yt-dlp ffmpeg; uv tool install --python 3.13 mlx-whisper")
    try:
        out = reel.transcribe(day, a.item_id, item["url"], root=store.ROOT)
    except RuntimeError as e:
        die(str(e))
    print(f"{len(out['transcript'].split())} words, {len(out['frames'])} frames")
    print(out["transcript"][:400])



def cmd_research_sources(a):
    """The sources in force: the data folder's config/research-sources.json if it has one, else this repo's,
    with the subjects from About you."""
    from research import about
    print(json.dumps(about.sources(), indent=1, ensure_ascii=False))


def cmd_research_about(a):
    """Who the feed is for: the reader's half of the prompt (about.md in the data folder)."""
    from research import about
    print(about.prompt())


# ---------------------------------------------------------------- cli

def main(argv=None):
    p = argparse.ArgumentParser(prog="feed", description="Your own research feed")
    sp = p.add_subparsers(dest="cmd")
    s = sp.add_parser("init", help="set up the data folder (FEED_DATA, default ../scrollsitter-data)"); s.set_defaults(f=cmd_init)
    s = sp.add_parser("doctor", help="check what this machine has and what's missing"); s.set_defaults(f=cmd_doctor)
    s = sp.add_parser("login", help="sign in to the research accounts in a Chrome window (no names: every site that's on)")
    s.add_argument("sites", nargs="*", metavar="site", help="x, instagram, reddit, substack, linkedin or all"); s.set_defaults(f=cmd_login)
    s = sp.add_parser("serve", help="serve the feed to this machine and, through Tailscale, your phone")
    s.add_argument("--host", help="bind this address instead (testing); skips Tailscale Serve")
    s.add_argument("--port", type=int, default=8788); s.set_defaults(f=cmd_serve)
    s = sp.add_parser("sync", help="commit the data folder and push it to its private repo")
    s.add_argument("-m", "--message"); s.set_defaults(f=cmd_sync)
    s = sp.add_parser("help", help="this list"); s.set_defaults(f=lambda a: p.print_help())

    r = sp.add_parser("research", help="research feed: collect, add, rank, status")
    rs = r.add_subparsers(dest="rcmd", required=True)
    s = rs.add_parser("rss", help="pull the RSS feeds"); s.add_argument("--day"); s.add_argument("--hours", type=int, default=72); s.set_defaults(f=cmd_research_rss)
    s = rs.add_parser("newsletters", help="read newsletters from the Lark inbox (never marks mail read)"); s.add_argument("--day"); s.set_defaults(f=cmd_research_newsletters)
    s = rs.add_parser("expand", help="read the links inside the day's items (rendered + Readability; no model)")
    s.add_argument("--day"); s.add_argument("--topic"); s.add_argument("--all", action="store_true", help="every item, not just the ranked feed's topics")
    s.add_argument("--max", type=int, default=60); s.set_defaults(f=cmd_research_expand)
    s = rs.add_parser("pages", help="page cards (site, title, words, preview); --require/--skip ids; --add-url a page a search found")
    s.add_argument("--day"); s.add_argument("--topic"); s.add_argument("--status", choices=("fetched", "required", "skipped", "summarised", "failed"))
    s.add_argument("--require", metavar="IDS"); s.add_argument("--skip", metavar="IDS"); s.add_argument("--add-url", metavar="URL")
    s.add_argument("--topics", help="comma-separated topic ids to tag the pages with"); s.set_defaults(f=cmd_research_pages)
    s = rs.add_parser("page", help="one page's link and whole text (for the Haiku summariser only)"); s.add_argument("page_id"); s.add_argument("--day")
    s.set_defaults(f=cmd_research_page)
    s = rs.add_parser("summary", help="save a page's summary, at most 300 words (FILE or -)"); s.add_argument("page_id"); s.add_argument("file"); s.add_argument("--day")
    s.set_defaults(f=cmd_research_summary)
    s = rs.add_parser("github", help="pull GitHub's trending repos (daily and weekly; no sign-in)"); s.add_argument("--day"); s.set_defaults(f=cmd_research_github)
    s = rs.add_parser("leads", help="the search memory: hashtags, searches and accounts that found material; --add new ones (FILE or -)")
    s.add_argument("--day"); s.add_argument("--platform"); s.add_argument("--kind", choices=("hashtag", "search", "account"))
    s.add_argument("--top", type=int); s.add_argument("--add", metavar="FILE"); s.set_defaults(f=cmd_research_leads)
    s = rs.add_parser("add", help="add items: a JSON list or capture.mjs JSON lines (FILE or -)"); s.add_argument("--day"); s.add_argument("file")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--discovery", action="store_true", help="list-mode captures: keep no shot (list shots can show the wrong post)")
    g.add_argument("--lead", action="store_true", help="capture.mjs item on the permalink: its shot replaces any older one")
    g.add_argument("--momentum", action="store_true", help="the momentum round's re-measure: keeps the old counts as a snapshot")
    s.add_argument("--topics", help="comma-separated topic ids to tag every item with")
    s.add_argument("--show", action="store_true", help="print each added item, briefly")
    s.set_defaults(f=cmd_research_add)
    s = rs.add_parser("shotless", help="top stories no card can show yet, each with a page to photograph"); s.add_argument("--day")
    s.add_argument("--top", type=int, default=30); s.set_defaults(f=cmd_research_shotless)
    s = rs.add_parser("check", help="record a shot check: --ok keeps the shot, --bad clears it"); s.add_argument("item_id"); s.add_argument("--day")
    s.add_argument("--ok", action="store_true"); s.add_argument("--bad", action="store_true"); s.set_defaults(f=cmd_research_check)
    s = rs.add_parser("pool", help="print pool items as JSON lines"); s.add_argument("--day"); s.add_argument("--topic"); s.add_argument("--platform")
    s.add_argument("--unchecked", action="store_true", help="only items whose shot isn't checked yet"); s.add_argument("--brief", action="store_true", help="short text, for mapping")
    s.add_argument("--in-feed", action="store_true", help="only items of the ranked feed's topics"); s.add_argument("--ids", help="comma-separated item ids")
    s.add_argument("--new", action="store_true", help="only items added or summarised since the last map (for a continued mapper)")
    s.set_defaults(f=cmd_research_pool)
    s = rs.add_parser("topics", help="print the day's topics, or --set them from a JSON list (FILE or -)"); s.add_argument("--day")
    s.add_argument("--set", metavar="FILE"); s.add_argument("--partial", action="store_true", help="update only the topics given")
    s.add_argument("--brief", action="store_true", help="one line each: id | interest, or new | headline | theme")
    s.add_argument("--absorb", action="store_true", help="add items tagged with a topic (add --topics) to its item_ids"); s.set_defaults(f=cmd_research_topics)
    s = rs.add_parser("run", help="the run's state (run.json): --start, --round N, --note TEXT, --end"); s.add_argument("--day")
    s.add_argument("--start", action="store_true"); s.add_argument("--end", action="store_true"); s.add_argument("--round", type=int)
    s.add_argument("--rounds", type=int); s.add_argument("--min-rounds", type=int); s.add_argument("--hours", type=float)
    s.add_argument("--topic-agents", type=int); s.add_argument("--note")
    s.add_argument("--continue", dest="go_on", action="store_true", help="pick up a run that died; prints where (`resume`)")
    s.add_argument("--done", metavar="sweep:PLATFORM", help="this platform's sweep is finished: a continued run skips it")
    s.add_argument("--agent", metavar="ROLE:KEY=ID", help="remember which agent works a story, platform or job, to continue it next round")
    s.set_defaults(f=cmd_research_run)
    s = rs.add_parser("failures", help="what failed in the day's run and how to retry it"); s.add_argument("--day")
    s.add_argument("--repair", action="store_true", help="start a repair pass, then list")
    s.add_argument("--fail", metavar="ROLE:NAME", help="log a part that failed, with --why"); s.add_argument("--why")
    s.add_argument("--fixed", metavar="ROLE:NAME", help="that part is done now"); s.set_defaults(f=cmd_research_failures)
    s = rs.add_parser("follows", help="list follow suggestions, or --add new ones from a JSON list (FILE or -)"); s.add_argument("--day")
    s.add_argument("--add", metavar="FILE"); s.set_defaults(f=cmd_research_follows)
    s = rs.add_parser("add-raw", help="add items from JSONL files (one item per line)"); s.add_argument("--day"); s.add_argument("files", nargs="+"); s.set_defaults(f=cmd_research_add_raw)
    s = rs.add_parser("feed", help="rank the day's topics, print the top 10 and each platform's count"); s.add_argument("--day")
    s.add_argument("--limit", type=int, help="stories each platform needs above the bar (default: per_platform in config)"); s.set_defaults(f=cmd_research_feed)
    s = rs.add_parser("momentum", help="the lead posts to re-measure in the momentum round"); s.add_argument("--day")
    s.add_argument("--top", type=int, help="stories per platform (default 2 x per_platform)"); s.set_defaults(f=cmd_research_momentum)
    s = rs.add_parser("status", help="counts for the day"); s.add_argument("--day"); s.set_defaults(f=cmd_research_status)
    s = rs.add_parser("reel", help="transcribe a reel in the pool (keeps frames, deletes the video)"); s.add_argument("item_id"); s.add_argument("--day"); s.set_defaults(f=cmd_research_reel)

    s = rs.add_parser("about", help="print who the feed is for (About you)"); s.set_defaults(f=cmd_research_about)
    s = rs.add_parser("sources", help="print the sources in force (seeds, feeds, limits)"); s.set_defaults(f=cmd_research_sources)

    a = p.parse_args(argv)
    if not getattr(a, "f", None):
        p.print_help()
        return
    a.f(a)


if __name__ == "__main__":
    main()
