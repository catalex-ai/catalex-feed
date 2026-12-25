"""About you: who the feed is for. The research rules (.claude/skills/research, .claude/agents/research-*)
hold for any reader; this is the other half, and a run gets both.

It's about.md in the data folder, one heading per box in the app's About you tab, so it can be edited
by hand too. Until there is one, templates/data/about.md is used. One per data folder, not per reader:
everyone on this feed shares the same research.
"""
import copy
import re
from pathlib import Path
from urllib.parse import quote

from . import store

NAME = "about.md"
DEFAULT = store.CODE_ROOT / "templates" / "data" / NAME
FIELDS = {"who": "Who I am", "more": "More of", "less": "Less of", "subjects": "Subjects"}
AI_SOURCES = "Built-in AI sources"
MAX_FIELD, MAX_SUBJECTS, MAX_SUBJECT = 2000, 12, 80
INTRO = "# About you\n\nResearch reads this to choose and rank your stories. Edit it here, or in the app's About you tab.\n"
NEWS = "https://news.google.com/rss/search?q={q}%20when%3A1d&hl=en-US&gl=US&ceid=US:en"
GENERAL_SEEDS = ("https://x.com/home", "https://www.linkedin.com/feed/", "https://www.instagram.com/",
                 "https://www.instagram.com/explore/", "https://substack.com/notes")


def _path(root=None) -> Path:
    return store._root(root) / NAME


def _parse(text: str) -> dict:
    parts = re.split(r"(?m)^## +(.+?)[ \t]*$", text)
    got = {parts[i].strip().lower(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    out = {k: got.get(title.lower(), "") for k, title in FIELDS.items()}
    out["ai_sources"] = got.get(AI_SOURCES.lower(), "yes").strip().lower() not in ("no", "off", "false")
    return out


def load(root=None) -> dict:
    """{who, more, less, subjects, ai_sources, default}; `default` while they haven't written their own."""
    try:
        text, mine = _path(root).read_text(encoding="utf-8"), True
    except (OSError, UnicodeDecodeError):
        text, mine = DEFAULT.read_text(encoding="utf-8"), False
    return {**_parse(text), "default": not mine}


def subjects(a: dict) -> list:
    return list(dict.fromkeys(s for s in (" ".join(x.split()) for x in re.split(r"[,\n]", a["subjects"])) if s))


def save(p: dict, root=None) -> dict:
    a = {}
    for k, title in FIELDS.items():
        v = p.get(k) or ""
        if not isinstance(v, str):
            raise ValueError(f"{title} is text.")
        v = re.sub(r"(?m)^\s*#+\s*", "", v.replace("\r\n", "\n")).strip()      # a heading would start another box
        if len(v) > MAX_FIELD:
            raise ValueError(f"{title} is too long: keep it under {MAX_FIELD} characters.")
        a[k] = v
    names = subjects(a)
    if len(names) > MAX_SUBJECTS or any(len(s) > MAX_SUBJECT for s in names):
        raise ValueError(f"Up to {MAX_SUBJECTS} subjects, each under {MAX_SUBJECT} characters.")
    if not any(a.values()):
        raise ValueError("Write something first.")
    a["subjects"] = ", ".join(names)
    body = "".join(f"\n## {title}\n{a[k]}\n" for k, title in FIELDS.items())
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(f"{INTRO}{body}\n## {AI_SOURCES}\n{'yes' if p.get('ai_sources', True) else 'no'}\n", encoding="utf-8")
    tmp.replace(path)
    return load(root)


def reset(root=None) -> dict:
    _path(root).unlink(missing_ok=True)
    return load(root)


def prompt(root=None) -> str:
    """The reader's half of a run's prompt."""
    a = load(root)
    return ("ABOUT YOU: the reader this feed is for. It decides which stories matter, how much, and what to search "
            "for. It never changes how the research is done: the sources, the facts, the commands and the safety rules.\n\n"
            + "\n\n".join(f"{title}:\n{a[k].strip()[:MAX_FIELD]}" for k, title in FIELDS.items() if a[k].strip()))


def sources(root=None) -> dict:
    """config/research-sources.json, plus this reader's subjects. Without the built-in AI sources, only
    the searches and home pages that suit any subject are left."""
    s, a = store.config("research-sources.json", {}, root), load(root)
    if a["default"]:
        return s
    s, names = copy.deepcopy(s), subjects(a)
    news = [{"name": f"News: {n}", "url": NEWS.format(q=quote(n))} for n in names]
    if not a["ai_sources"]:
        s["rss"], s["browser_news"] = [], []
        s["seeds"] = {p: [u for u in urls if "{q}" in u or "{tag}" in u or u in GENERAL_SEEDS]
                      for p, urls in (s.get("seeds") or {}).items()}
    s["rss"] = (s.get("rss") or []) + news
    s["search_terms"] = names
    if names:
        s["linkedin_search_terms"] = names
    return s
