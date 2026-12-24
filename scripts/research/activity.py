"""What a research run is doing right now, for the app's progress sheet.

Claude Code writes a transcript of every session, one JSON line per message, and one more for each agent it
starts. This reads the new lines of those files and turns each action into a short plain sentence. Only
actions named here are shown, never file contents, prompts or paths. The format is Claude Code's own and may
change: then there is simply nothing to show, and the run is not affected."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

SHOWN = 6                # lines in the sheet
KEEP = 60
NAMES = {"x": "X", "instagram": "Instagram", "reddit": "Reddit", "substack": "Substack", "linkedin": "LinkedIn"}
CAPTURE = re.compile(r"capture\.mjs\s+(list|item|page|follow)\s+(.*)")
FEED = re.compile(r"\./feed research ([\w-]+)")
OWN = {
    "newsletters": "Reading newsletters", "rss": "Reading the RSS feeds", "github": "Checking GitHub's trending projects",
    "pool": "Going through the collected posts", "topics": "Going through the stories", "page": "Reading a linked article",
    "summary": "Summarising a linked article", "check": "Checking a screenshot", "feed": "Ranking the feed",
    "leads": "Choosing what to search for next", "sources": "Choosing what to search for next",
}


def _short(s, n=70):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


def _host(url):
    try:
        return (urlsplit(str(url)).hostname or "").removeprefix("www.")
    except ValueError:
        return ""


def _query(url):
    """The words searched for in a site's search address, without filters such as min_faves:200."""
    try:
        u = urlsplit(url)
    except ValueError:
        return ""
    q = (parse_qs(u.query).get("q") or [""])[0]
    if not q and u.path.startswith("/search/"):
        q = unquote(u.path.split("/")[2])
    return _short(re.sub(r"\b\w+:\S+", "", q))


def _browse(verb, rest):
    m = re.search(r"https?://[^\s\"']+", rest)
    url, site = m.group(0) if m else "", NAMES.get(rest.split()[0] if rest.split() else "")
    if verb == "page":
        return f"Opening {_host(url)}" if _host(url) else "Opening a page"
    if not site:
        return None
    if verb == "list":
        if "--news" in rest:
            return f"Reading today's news on {site}"
        q = _query(url)
        return f"Searching {site} for “{q}”" if q else f"Looking through {site}"
    if verb == "follow" or "--profile" in rest:
        return f"Looking at a profile on {site}"
    who = re.match(r"https://x\.com/(\w+)/status/", url)
    return f"Opening @{who.group(1)}'s post on X" if who else f"Opening a post on {site}"


def describe(name: str, inp: dict):
    """One action as a sentence, or None for housekeeping and anything not known here."""
    if not isinstance(inp, dict):
        return None
    if name == "Bash":
        cmd = str(inp.get("command") or "").split("<<", 1)[0]        # what follows is text to save, not a command
        m = CAPTURE.search(cmd)
        if m:
            return _browse(*m.groups())
        m = FEED.search(cmd)
        if m and m.group(1) == "topics" and "--set" in cmd:
            return "Saving stories"
        return OWN.get(m.group(1)) if m else None
    if name == "WebSearch":
        return f"Searching the web for “{_short(inp.get('query'))}”"
    if name == "WebFetch":
        return f"Reading {_host(inp.get('url')) or 'a web page'}"
    if name == "Agent":
        return f"Started an agent: {_short(inp.get('description')) or 'no name'}"
    if name == "Read":
        path = str(inp.get("file_path") or "")
        return OWN["pool"] if path.endswith("/pool.jsonl") else OWN["check"] if "/shots/" in path else None
    return None


class Activity:
    """Follows one session's transcripts, reading only what was added since the last look."""

    def __init__(self, session: str, home: Path = None):
        self.session, self.home = session, home
        self.lock = threading.Lock()
        self.at, self.seen, self.lines = {}, set(), []      # bytes read per file; action ids; (time, sentence)

    def _files(self):
        home = self.home or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        base = Path(home) / "projects"
        return [*base.glob(f"*/{self.session}.jsonl"), *base.glob(f"*/{self.session}/subagents/*.jsonl")]

    def _take(self, raw: bytes):
        if b'"tool_use"' not in raw:
            return
        try:
            d = json.loads(raw)
            content = d["message"]["content"]
        except (ValueError, KeyError, TypeError):
            return
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict) or b.get("type") != "tool_use" or b.get("id") in self.seen:
                continue
            self.seen.add(b.get("id"))
            text = describe(b.get("name"), b.get("input"))
            if text and isinstance(d.get("timestamp"), str):
                self.lines.append((d["timestamp"], text))

    def read(self, now: float = None) -> dict:
        """{quiet: seconds since anything was written (None: nothing yet), lines: newest first}."""
        with self.lock:
            last = None
            for f in self._files():
                try:
                    last = max(last or 0, f.stat().st_mtime)
                    with f.open("rb") as h:
                        h.seek(self.at.get(f, 0))
                        for raw in h:
                            if not raw.endswith(b"\n"):      # still being written: next time
                                break
                            self.at[f] = self.at.get(f, 0) + len(raw)
                            self._take(raw)
                except OSError:
                    continue
            self.lines = sorted(self.lines)[-KEEP:]
            out = []
            for at, text in reversed(self.lines):
                if out and out[-1]["text"] == text:
                    out[-1]["times"] += 1
                else:
                    out.append({"at": at, "text": text, "times": 1})
        return {"quiet": None if last is None else max(0, round((now or time.time()) - last)), "lines": out[:SHOWN]}
