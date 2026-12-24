"""Linked pages: fetched in full by plain code, summarised by Haiku, read by everyone else as summaries.

The map-reduce for links. Sonnet and Opus never open a page: they see a short card per page (site, title,
words, the first few hundred characters) and mark it `required` or `skipped`. Only the Haiku summariser
reads a page's full text (`./feed research page ID`) and writes a summary of at most 300 words (the gist
and the facts that matter), which becomes the page's item in the day's pool (field `summary`), tagged to
its topics. Opus then reads those summaries and decides what angle is still missing.

Pages are read by scripts/browser/extract.mjs: a headless browser renders them (React pages too) and
Mozilla Readability keeps the article text. PDFs go through pdftotext; plain HTTP is the fallback.

Files: research/days/<day>/pages.json (one record per page) and pages/<id>.txt (the full text).
"""
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import store

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"
MAX_BYTES = 4 * 1024 * 1024
MAX_TEXT = 80000
PREVIEW = 300
SUMMARY_WORDS = 300
EXTRACT = store.CODE_ROOT / "scripts" / "browser" / "extract.mjs"
STATUSES = ("fetched", "required", "skipped", "summarised", "failed")

# Social posts are captured by the browser, not fetched; media and account pages hold no article.
SKIP_HOST = re.compile(r"(^|\.)(x\.com|twitter\.com|instagram\.com|linkedin\.com|lnkd\.in|facebook\.com|fb\.me|"
                       r"tiktok\.com|threads\.net|reddit\.com|redd\.it|youtube\.com|youtu\.be|discord\.(gg|com)|"
                       r"t\.me|apps\.apple\.com|play\.google\.com|bsky\.app)$", re.I)
SKIP_PATH = re.compile(r"\.(png|jpe?g|gif|webp|svg|mp4|mov|mp3|zip|gz|dmg|exe)$|/(unsubscribe|subscribe|login|signin|"
                       r"signup|sign-up|account|preferences|privacy|terms|cart|checkout)(/|$|\?)", re.I)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _dir(day, root):
    return store.day_dir(day, root)


def _records_path(day, root):
    return _dir(day, root) / "pages.json"


def _text_path(day, pid, root):
    return _dir(day, root) / "pages" / f"{pid}.txt"


def worth_fetching(url: str) -> bool:
    try:
        p = urlsplit(url)
    except ValueError:
        return False
    if p.scheme not in ("http", "https") or not p.netloc:
        return False
    path = p.path or "/"
    if path in ("", "/") or re.match(r"^/@[\w.-]+/?$", path):   # a site's home page or a profile: no article
        return False
    return not SKIP_HOST.search(p.hostname or "") and not SKIP_PATH.search(path)


def _normal_url(url: str) -> str:
    """arXiv PDFs become their abstract pages (readable without a PDF tool)."""
    m = re.match(r"https?://arxiv\.org/pdf/([\w.]+?)(v\d+)?(\.pdf)?$", url.strip())
    return f"https://arxiv.org/abs/{m.group(1)}" if m else url.strip()


# ---- HTML to text -------------------------------------------------------------------------------
_DROP = re.compile(r"<(script|style|noscript|svg|nav|header|footer|aside|form|iframe|button|select)\b.*?</\1\s*>", re.S | re.I)
_BLOCK = re.compile(r"<\s*(br|/p|/div|/h[1-6]|/li|/tr|/section|/article|/blockquote|/pre|hr)\b[^>]*>", re.I)


def _largest(tag: str, page: str):
    blocks = re.findall(rf"<{tag}\b[^>]*>(.*?)</{tag}\s*>", page, re.S | re.I)
    return max(blocks, key=len) if blocks else None


def html_to_text(page: str) -> tuple:
    """(title, text) of an HTML page: the largest <article>, else <main>, else <body>, as plain paragraphs."""
    t = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', page, re.I) \
        or re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    title = html.unescape(re.sub(r"\s+", " ", t.group(1))).strip() if t else ""
    page = re.sub(r"<!--.*?-->", " ", page, flags=re.S)
    body = _largest("article", _DROP.sub(" ", page)) or _largest("main", _DROP.sub(" ", page))
    if not body or len(re.sub(r"<[^>]+>", "", body)) < 400:
        b = re.search(r"<body\b[^>]*>(.*)</body\s*>", page, re.S | re.I)
        body = _DROP.sub(" ", b.group(1) if b else page)
    body = _BLOCK.sub("\n", body)
    body = re.sub(r"<\s*h[1-6]\b[^>]*>", "\n\n", body, flags=re.I)
    body = re.sub(r"<\s*li\b[^>]*>", "\n- ", body, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", body))
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.splitlines()]
    out, blank = [], False
    for ln in lines:
        if not ln or ln == "-":
            blank = True
            continue
        if blank and out:
            out.append("")
        out.append(ln)
        blank = False
    return title, "\n".join(out)[:MAX_TEXT]


def _meta_refresh(page: str):
    m = re.search(r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+url=([^"\'>\s]+)', page, re.I)
    return html.unescape(m.group(1)) if m else None


def _pdf_text(data: bytes):
    tool = shutil.which("pdftotext")
    if not tool:
        return None
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(data)
        f.flush()
        r = subprocess.run([tool, "-layout", f.name, "-"], capture_output=True, timeout=60)
    return r.stdout.decode("utf-8", "replace")[:MAX_TEXT] if r.returncode == 0 else None


def fetch_many(urls: list) -> dict:
    """{url: {final_url, title, text} or {error}} for each URL: rendered and read by extract.mjs (Readability);
    PDFs, and every page if the browser can't start, by plain HTTP."""
    urls = [_normal_url(u) for u in urls]
    out = {}
    if urls and EXTRACT.exists() and shutil.which("node"):
        try:
            r = subprocess.run(["node", str(EXTRACT)], input=json.dumps(urls), capture_output=True, text=True,
                               timeout=120 + 20 * len(urls), cwd=str(EXTRACT.parent))
            for line in r.stdout.splitlines():
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if j.get("pdf"):
                    continue                      # read below, by plain HTTP and pdftotext
                if not j.get("error") and not worth_fetching(j.get("final_url") or j["url"]):
                    j = {"url": j["url"], "error": "redirects to a social or media page", "final_url": j.get("final_url")}
                out[j["url"]] = j
        except (subprocess.TimeoutExpired, OSError) as e:
            print(f"pages: the page reader failed ({e}); reading by plain HTTP", file=sys.stderr)
    for u in urls:
        if u not in out:
            out[u] = fetch(u)
    return out


def fetch(url: str, hops: int = 3) -> dict:
    """Fetch one page with plain HTTP (no browser, no model). Returns {final_url, title, text} or {error}."""
    url = _normal_url(url)
    for _ in range(hops):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/pdf;q=0.9,*/*;q=0.5"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                final, ctype = r.geturl(), (r.headers.get("Content-Type") or "").lower()
                data = r.read(MAX_BYTES)
        except Exception as e:  # any network or HTTP failure is just a failed page
            return {"error": f"{type(e).__name__}: {str(e)[:120]}"}
        if not worth_fetching(final):
            return {"error": "redirects to a social or media page", "final_url": final}
        if "pdf" in ctype or data[:4] == b"%PDF":
            text = _pdf_text(data)
            return {"final_url": final, "title": final.rsplit("/", 1)[-1], "text": text} if text else {"error": "a PDF (no pdftotext here)", "final_url": final}
        page = data.decode("utf-8", "replace")
        nxt = _meta_refresh(page)
        if nxt and len(page) < 5000:          # link shorteners (t.co and the like) hand over this way
            url = nxt
            continue
        title, text = html_to_text(page)
        if len(text.split()) < 80:
            return {"error": "too little text (a paywall, an app shell or a login page)", "final_url": final, "title": title}
        return {"final_url": final, "title": title, "text": text}
    return {"error": "too many redirects"}


# ---- records ----------------------------------------------------------------------------------------
def _load(day, root):
    return store._read_json(_records_path(day, root), {})


def register(day, url, root=None, text=None, title=None, topics=(), from_item=None, error=None, final_url=None) -> dict:
    """Add or update a page record; its text goes to pages/<id>.txt. Returns the record."""
    pid = store.item_id(url)
    path = _records_path(day, root)
    with store._lock(path):
        recs = store._read_json(path, {})
        r = recs.get(pid) or {"id": pid, "url": url, "topics": [], "from_items": [], "status": "fetched",
                              "fetched_at": _now()}
        if final_url:
            r["final_url"] = final_url
        if title:
            r["title"] = title[:200]
        r["topics"] = list(dict.fromkeys([*r.get("topics", []), *[t for t in topics if t]]))
        if from_item and from_item not in r["from_items"]:
            r["from_items"].append(from_item)
        if text:
            tp = _text_path(day, pid, root)
            tp.parent.mkdir(parents=True, exist_ok=True)
            tp.write_text(text)
            r["words"] = len(text.split())
            r.pop("error", None)
            if r["status"] == "failed":
                r["status"] = "fetched"
        elif error and r.get("status") in (None, "fetched") and not _text_path(day, pid, root).exists():
            r["status"], r["error"] = "failed", error
        recs[pid] = r
        store._write_json(path, recs)
    return r


def expand(day, root=None, topic=None, in_feed=True, max_pages=60, per_item=4) -> dict:
    """Fetch the links inside the day's items (one topic's, or the ranked feed's topics') that aren't
    fetched yet. Read by code (rendered + Readability); no model reads anything here."""
    pool = store.load_pool(day, root)
    if topic:
        wanted = {topic}
    elif in_feed:
        wanted = {t["id"] for t in store._read_json(store.day_dir(day, root) / "feed.json", [])} \
            or {t["id"] for t in store.load_topics(day, root)}
    else:
        wanted = None
    have = _load(day, root)
    todo = {}
    for it in pool.values():
        tops = [t for t in it.get("topics") or [] if wanted is None or t in wanted]
        if wanted is not None and not tops:
            continue
        links = [l for l in it.get("links") or [] if isinstance(l, str) and not l.startswith("reply:")]
        n = 0
        for l in links:
            if n >= per_item:
                break
            if not worth_fetching(l):
                continue
            pid = store.item_id(_normal_url(l))
            n += 1
            if pid in have and have[pid].get("status") != "failed" or pid in pool and pool[pid].get("summary"):
                continue
            todo.setdefault(_normal_url(l), (tops, it["id"]))
    todo = dict(list(todo.items())[:max_pages])
    got = fetch_many(list(todo))
    ok = 0
    for url, (tops, src) in todo.items():
        g = got.get(url) or {"error": "not read"}
        register(day, url, root, text=g.get("text"), title=g.get("title"), topics=tops, from_item=src,
                 error=g.get("error"), final_url=g.get("final_url"))
        ok += "error" not in g
    return {"tried": len(todo), "fetched": ok, "failed": len(todo) - ok}


def add_url(day, url, root=None, topics=()) -> dict:
    """One page found by a search: fetch it and register it. Returns its card (no full text)."""
    if not worth_fetching(url):
        raise ValueError("that link is a social or media page: capture it with the browser instead")
    got = fetch_many([url]).get(_normal_url(url)) or {"error": "not read"}
    r = register(day, url, root, text=got.get("text"), title=got.get("title"), topics=topics,
                 error=got.get("error"), final_url=got.get("final_url"))
    return card(day, r, root)


def card(day, r, root=None) -> dict:
    """What Sonnet and Opus see: never the URL path or the full text, only enough to judge it."""
    out = {"id": r["id"], "status": r.get("status"), "site": urlsplit(r.get("final_url") or r["url"]).hostname,
           "title": r.get("title", ""), "words": r.get("words"), "topics": r.get("topics", [])}
    if r.get("error"):
        out["error"] = r["error"]
    tp = _text_path(day, r["id"], root)
    if tp.exists() and r.get("status") in ("fetched", "required", "skipped"):
        out["preview"] = re.sub(r"\s+", " ", tp.read_text()[:PREVIEW * 2])[:PREVIEW]
    if r.get("summary_words"):
        out["summary_words"] = r["summary_words"]
    return out


def list_cards(day, root=None, topic=None, status=None) -> list:
    out = []
    for r in _load(day, root).values():
        if (topic and topic not in r.get("topics", [])) or (status and r.get("status") != status):
            continue
        out.append(card(day, r, root))
    return sorted(out, key=lambda c: (c["status"] != "required", -(c.get("words") or 0)))


def mark(day, ids, status, root=None, topics=()) -> dict:
    if status not in ("required", "skipped"):
        raise ValueError("mark pages required or skipped")
    path = _records_path(day, root)
    done, missing = [], []
    with store._lock(path):
        recs = store._read_json(path, {})
        for pid in ids:
            r = recs.get(pid)
            if not r or r.get("status") == "failed":
                missing.append(pid)
                continue
            if r["status"] != "summarised":          # a summarised page stays summarised
                r["status"] = status
            r["topics"] = list(dict.fromkeys([*r.get("topics", []), *topics]))
            done.append(pid)
        store._write_json(path, recs)
    return {"marked": done, "missing": missing}


def full_text(day, pid, root=None) -> tuple:
    """For the Haiku summariser only: the record and its whole text."""
    r = _load(day, root).get(pid)
    tp = _text_path(day, pid, root)
    if not r or not tp.exists():
        raise ValueError(f"no fetched page {pid}")
    return r, tp.read_text()


def _cap_words(text: str, n: int = SUMMARY_WORDS) -> str:
    words = text.split()
    if len(words) <= n:
        return text.strip()
    cut = " ".join(words[:n])
    end = max(cut.rfind(". "), cut.rfind(".\n"))
    return (cut[:end + 1] if end > len(cut) * 0.8 else cut).strip()


def set_summary(day, pid, summary: str, root=None) -> dict:
    """Store a page's summary (at most 300 words) and make it the page's item in the pool, tagged to its
    topics, so the mapper, the card back and Create read the summary instead of a cropped page."""
    summary = _cap_words(summary or "")
    if len(summary.split()) < 25:
        raise ValueError("a summary needs at least 25 words")
    path = _records_path(day, root)
    with store._lock(path):
        recs = store._read_json(path, {})
        r = recs.get(pid)
        if not r:
            raise ValueError(f"no page {pid}")
        r.update(status="summarised", summary_words=len(summary.split()), summarised_at=_now())
        store._write_json(path, recs)
    url = r.get("final_url") or r["url"]
    pool_path = store._pool_path(day, root)
    with store._lock(pool_path):
        pool = store._read_pool(pool_path)
        iid = store.item_id(url)
        it = pool.get(iid) or pool.get(pid) or store._normalise({
            "url": url, "platform": "web", "kind": "page", "title": r.get("title", ""), "source": "page summary"})
        it["summary"] = summary
        it["summarised_at"] = datetime.now(timezone.utc).isoformat()
        it["topics"] = list(dict.fromkeys([*(it.get("topics") or []), *r.get("topics", [])]))
        if not (it.get("text") or "").strip():
            it["text"] = summary[:1000]
        pool[it["id"]] = it
        tmp = pool_path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in pool.values()))
        os.replace(tmp, pool_path)
    return {"id": pid, "item": it["id"], "words": r["summary_words"], "topics": it["topics"]}
