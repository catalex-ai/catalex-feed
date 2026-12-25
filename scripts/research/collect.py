"""Research feed collectors: RSS/Atom feeds, newsletters from the Lark inbox, raw item files."""
import gzip
import html
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import about, accounts, failures, store

UA = "Mozilla/5.0"
SUMMARY_MAX = 1000
BODY_MAX = 20000
LINK_RE = re.compile(r"https?://[^\s<>\"')\]]+")


def _feeds(root=None):
    return about.sources(root).get("rss", [])


def _senders(root=None):
    return [s.lower() for s in store.config("research-sources.json", {}, root).get("newsletter_senders", [])]


def _fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=15) as r:
        raw = r.read()
    if raw[:2] == b"\x1f\x8b":  # some servers gzip even when not asked
        raw = gzip.decompress(raw)
    return raw.decode("utf-8", "replace")


def _strip(s: str) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(s or "")))
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _iso(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat()


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _child(el, *names):
    for c in el:
        if _local(c.tag) in names and (c.text or c.attrib):
            return c
    return None


def parse_feed(xml: str, source: str) -> list:
    root = ET.fromstring(xml)
    out = []
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        title = _child(el, "title")
        link = None
        for c in el:
            if _local(c.tag) == "link":
                if c.attrib.get("href") and c.attrib.get("rel", "alternate") == "alternate":
                    link = c.attrib["href"]
                    break
                if (c.text or "").strip():
                    link = c.text.strip()
                    break
        if not link:
            continue
        summ = _child(el, "description", "summary", "content", "encoded")
        date = _child(el, "pubDate", "published", "updated", "date")
        out.append({
            "url": link, "platform": "rss", "kind": "article",
            "title": _strip(title.text) if title is not None else "",
            "text": _strip(summ.text if summ is not None else "")[:SUMMARY_MAX],
            "posted_at": _iso(date.text if date is not None else None),
            "source": source,
        })
    return out


def _source_failed(day, name, why, root):
    """For Repair, unless it would only fail again (a feed that's gone)."""
    if failures.transient(why):
        failures.fail(day, f"source|{name}", why, root)


def rss(day, since_hours=72, root=None, now=None) -> int:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=since_hours)
    items = []
    for f in _feeds(root):
        try:
            got = parse_feed(_fetch(f["url"]), f["name"])
        except Exception as e:  # one bad feed never stops the rest
            print(f"rss: skipped {f['name']}: {e}", file=sys.stderr)
            _source_failed(day, f"rss|{f['name']}", f"{type(e).__name__}: {e}", root)
            continue
        failures.fixed(day, f"source|rss|{f['name']}", root)
        for it in got:
            if it["posted_at"] and datetime.fromisoformat(it["posted_at"]) >= cutoff:
                items.append(it)
    return store.add_items(day, items, root=root)


def _lark(*args):
    """One read-only lark-cli command as the signed-in user; its data, or RuntimeError."""
    exe = shutil.which("lark-cli")
    if not exe:
        raise RuntimeError("newsletters need lark-cli and a Lark mailbox (optional; RSS works without it)")
    r = subprocess.run([exe, *args, "--as", "user"], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "LARKSUITE_CLI_NO_UPDATE_NOTIFIER": "1"})
    try:
        out = json.loads(r.stdout)
    except ValueError:
        out = None
    if not isinstance(out, dict) or out.get("ok") is False:
        err = (out or {}).get("error") or {} if isinstance(out, dict) else {}
        raise RuntimeError(f"lark-cli {' '.join(args[:2])} failed: "
                           + (err.get("message") or r.stderr.strip() or r.stdout.strip() or "no output"))
    return out.get("data", {}) if "ok" in out else out


def _need(data, key, what):
    if not isinstance(data, dict) or not isinstance(data.get(key), list):
        raise RuntimeError(f"lark-cli {what} returned no '{key}' list (got keys: {sorted(data) if isinstance(data, dict) else type(data).__name__}); "
                           "the output shape changed, so newsletters were not read")
    return data[key]


def newsletters(day, days=3, root=None) -> int:
    """Read newsletters from the Lark inbox, and note how it went for the Status tab."""
    where = root or store.ROOT
    try:
        added, found = _newsletters(day, days, root)
    except RuntimeError as e:
        accounts.record_lark(where, error=str(e))
        if accounts.lark(where)["state"] != "none":          # never set up is a choice, not a failure
            failures.fail(day, "source|newsletters", e, root)
        raise
    accounts.record_lark(where, found)
    failures.fixed(day, "source|newsletters", root)
    return added


def _newsletters(day, days, root) -> tuple:
    """Read newsletters from the Lark inbox. Only read calls are used (+triage to list,
    +messages --html=false for bodies): nothing marks mail read, moves it or sends.
    Real shapes (lark-cli 1.0.99): +triage -> {messages:[{message_id, from, subject, date}]};
    +messages -> {messages:[{message_id, subject, body_plain_text, head_from, ...}]}.
    The API exposes no List-Unsubscribe header, so only newsletter_senders can select mail."""
    senders = _senders(root)
    if not senders:
        raise RuntimeError("config/research-sources.json has no newsletter_senders; add the sender domains to read")
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    flt = json.dumps({"folder": "inbox", "time_range": {"start_time": since}})
    listing = _need(_lark("mail", "+triage", "--filter", flt, "--max", "200", "--json"), "messages", "mail +triage")
    keep = [m for m in listing if any(s in (m.get("from") or "").lower() for s in senders)]
    items = []
    for i in range(0, len(keep), 20):
        chunk = keep[i:i + 20]
        ids = ",".join(m["message_id"] for m in chunk)
        got = _need(_lark("mail", "+messages", "--message-ids", ids, "--html=false", "--json"), "messages", "mail +messages")
        by_id = {g.get("message_id"): g for g in got}
        for m in chunk:
            g = by_id.get(m["message_id"])
            if not g:
                print(f"newsletters: no body returned for {m['message_id']}", file=sys.stderr)
                continue
            body = g.get("body_plain_text") or ""
            items.append({
                "url": "lark:" + m["message_id"], "platform": "newsletter", "kind": "newsletter",
                "title": g.get("subject") or m.get("subject", ""), "text": body[:BODY_MAX],
                "links": list(dict.fromkeys(LINK_RE.findall(body)))[:60],
                "author": m.get("from", ""), "source": "newsletter",
            })
    return store.add_items(day, items, root=root), len(items)


TRENDING = "https://github.com/trending?since={since}"


def _int(s):
    try:
        return int((s or "").replace(",", ""))
    except ValueError:
        return None


def parse_trending(page: str, since: str = "daily") -> list:
    """GitHub's trending page (public, no sign-in): each repo with its stars gained in the window."""
    out = []
    for art in re.findall(r'<article class="Box-row">(.*?)</article>', page, re.S):
        repo = re.search(r'<h2[^>]*>\s*<a[^>]*href="/([\w.-]+/[\w.-]+)"', art, re.S)
        if not repo:
            continue
        desc = re.search(r'<p class="col-9[^"]*"[^>]*>(.*?)</p>', art, re.S)
        gained = re.search(r'([\d,]+)\s+stars? (?:today|this week|this month)', art)
        total = re.search(r'href="/[^"]+/stargazers"[^>]*>.*?</svg>\s*([\d,]+)', art, re.S)
        lang = re.search(r'itemprop="programmingLanguage">([^<]+)<', art)
        name, about = repo.group(1), _strip(desc.group(1)) if desc else ""
        stars, today = _int(total and total.group(1)), _int(gained and gained.group(1))
        window = {"daily": "today", "weekly": "this week", "monthly": "this month"}.get(since, since)
        out.append({
            "url": f"https://github.com/{name}", "platform": "github", "kind": "repo", "title": name,
            "text": " · ".join(x for x in (about, lang and lang.group(1).strip(),
                                           f"{stars:,} stars" if stars else "",
                                           f"{today:,} stars {window}" if today else "") if x)[:SUMMARY_MAX],
            "likes": today, "stars": stars, "handle": name.split("/")[0], "author": name.split("/")[0],
            "source": f"github trending ({since})",
        })
    return out


def github_trending(day, root=None, since=("daily", "weekly")) -> int:
    """Trending repos from github.com/trending, daily and weekly. A repo in both keeps the first."""
    if not about.load(root)["ai_sources"]:
        return 0            # it keeps only the AI repos
    items, seen = [], set()
    for s in since:
        try:
            got = parse_trending(_fetch(TRENDING.format(since=s)), s)
        except Exception as e:  # one failed page never stops the other
            print(f"github: skipped {s}: {e}", file=sys.stderr)
            _source_failed(day, f"github|{s}", f"{type(e).__name__}: {e}", root)
            continue
        failures.fixed(day, f"source|github|{s}", root)
        for it in got:
            if it["url"] not in seen:
                seen.add(it["url"]); items.append(it)
    return store.add_items(day, items, root=root)


def add_raw(day, files, root=None) -> int:
    items = []
    for f in files:
        for line in Path(f).read_text().splitlines():
            if line.strip():
                items.append(json.loads(line))
    return store.add_items(day, items, root=root)
