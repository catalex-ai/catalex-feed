"""The research accounts, for ./feed doctor and the app's Status tab: which are signed in, and when each was
last signed in, read and used. scripts/browser/accounts.mjs writes the records; nothing here opens a browser.
Also the Lark login that newsletters are read with: lark-cli keeps that one, so it is asked each time."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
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


def _lark_auth():
    """What lark-cli says about its login (read on this Mac, no network), or None: not installed or not set up."""
    exe = shutil.which("lark-cli")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "auth", "status", "--json"], capture_output=True, text=True, timeout=10,
                           env={**os.environ, "LARKSUITE_CLI_NO_UPDATE_NOTIFIER": "1"})
        out = json.loads(r.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return out if isinstance(out, dict) and out.get("ok") is not False else None


def _time(s):
    try:
        d = datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _lark_record(root):
    return config_dir(root) / "research-browser-status" / "lark.json"


def record_lark(root: Path, found: int = None, error: str = None):
    """Called after each try at reading newsletters. A failure keeps the last good read."""
    path, now = _lark_record(root), datetime.now(timezone.utc).isoformat()
    if error is None:
        store._write_json(path, {"last_fetched": now, "found": found})
    else:
        store._write_json(path, {**store._read_json(path, {}), "error": str(error)[:300], "failed_at": now})


def lark(root: Path, now: datetime = None) -> dict:
    """The Lark login. state: signed_in, signed_out (it was signed in once) or none (never set up).
    Only the state and times leave here, never whose login it is."""
    now = now or datetime.now(timezone.utc)
    rec = store._read_json(_lark_record(root), {})
    user = ((_lark_auth() or {}).get("identities") or {}).get("user") or {}
    granted, expires = user.get("grantedAt"), user.get("refreshExpiresAt")
    ends = _time(expires)
    # lark-cli renews a short-lived token by itself until the login ends: needs_refresh is still signed in
    ok = user.get("status") in ("ready", "needs_refresh") and not (ends and ends <= now)
    state = "signed_in" if ok else "signed_out" if granted or rec.get("last_fetched") else "none"
    failed, login = _time(rec.get("failed_at")), _time(granted)
    stale = failed and login and login > failed         # that failure was before this login
    return {"state": state, "last_login": granted, "expires": expires, "last_fetched": rec.get("last_fetched"),
            "found": rec.get("found"), "error": None if stale else rec.get("error")}


def summary(root: Path) -> str:
    """One line, leaving out sites that are switched off unless they're signed in."""
    rows = states(root)
    yes = [s["name"] for s in rows if s["state"] == "signed_in"]
    no = [s["name"] for s in rows if s["state"] != "signed_in" and not s["off"]]
    if not yes:
        return "none signed in (optional). To add X, Instagram, Reddit and Substack: ./feed login"
    return f"{', '.join(yes)} signed in" + (f"; not signed in: {', '.join(no)}. Run ./feed login" if no else "")
