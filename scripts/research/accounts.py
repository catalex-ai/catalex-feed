"""The research accounts, for ./feed doctor and the app's Status tab: which are signed in, and when each was
last signed in, read and used. scripts/browser/accounts.mjs writes the records; nothing here opens a browser."""
from __future__ import annotations

import os
from pathlib import Path

from . import store

PLATFORMS = {"x": "X", "instagram": "Instagram", "reddit": "Reddit", "substack": "Substack", "linkedin": "LinkedIn"}
TIMES = ("last_login", "last_fetched", "last_used", "last_checked")


def config_dir(root: Path) -> Path:
    return Path(os.environ.get("FEED_CONFIG_DIR") or Path(root) / "credentials")


def states(root: Path) -> list:
    """One dict per site. state: signed_in, signed_out (it was signed in once), none (never signed in),
    or unknown (a browser from before these records existed; ./feed login checks it)."""
    base = config_dir(root)
    off = store.config("research-sources.json", {}, root).get("off_platforms") or []
    out = store._read_json(base / "signed-out.json", {})
    recs = {p: store._read_json(base / "research-browser-status" / f"{p}.json", {}) for p in PLATFORMS}
    browser = (base / "research-browser").is_dir()
    known = any(recs.values())

    def state(p):
        r = recs[p]
        if not browser:
            return "none"
        if p in out and not (r.get("signed_in") and (r.get("last_checked") or "") > str(out[p])):
            return "signed_out"
        if r.get("signed_in"):
            return "signed_in"
        if r.get("last_login") or r.get("last_used"):
            return "signed_out"
        return "none" if known else "unknown"

    return [{"platform": p, "name": n, "state": state(p), "off": p in off, **{t: recs[p].get(t) for t in TIMES}}
            for p, n in PLATFORMS.items()]


def summary(root: Path) -> str:
    """One line, leaving out sites that are switched off unless they're signed in."""
    rows = states(root)
    yes = [s["name"] for s in rows if s["state"] == "signed_in"]
    no = [s["name"] for s in rows if s["state"] != "signed_in" and not s["off"]]
    if not yes:
        return "none signed in (optional). To add X, Instagram, Reddit and Substack: ./feed login"
    return f"{', '.join(yes)} signed in" + (f"; not signed in: {', '.join(no)}. Run ./feed login" if no else "")
