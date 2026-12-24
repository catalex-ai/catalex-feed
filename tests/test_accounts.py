"""The Status tab and ./feed login. Run: python3 -m unittest discover tests"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_feed_cli import CliTest as _Cli  # noqa: E402
from test_feed_server import ServerTest as _Server, fs  # noqa: E402
from research import accounts, collect  # noqa: E402

cli_feed, cli_fake, server_req = _Cli.feed, _Cli.fake, _Server.req
del _Cli, _Server           # so their own tests don't run again here


def save(root, platform, **rec):
    d = root / "credentials" / "research-browser-status"
    d.mkdir(parents=True, exist_ok=True)
    (root / "credentials" / "research-browser").mkdir(exist_ok=True)
    (d / f"{platform}.json").write_text(json.dumps(rec))


class StatesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def states(self):
        return {a["platform"]: a["state"] for a in accounts.states(self.root)}

    def test_nothing_signed_in(self):
        self.assertEqual(set(self.states().values()), {"none"})

    def test_linkedin_is_off_by_default(self):
        self.assertEqual([a["platform"] for a in accounts.states(self.root) if a["off"]], ["linkedin"])

    def test_signed_in_with_times(self):
        save(self.root, "x", signed_in=True, last_login="L", last_fetched="F", last_used="U")
        a = accounts.states(self.root)[0]
        self.assertEqual((a["state"], a["last_login"], a["last_fetched"], a["last_used"]), ("signed_in", "L", "F", "U"))
        self.assertEqual(self.states()["reddit"], "none")

    def test_a_site_found_signed_out(self):
        save(self.root, "x", signed_in=True, last_login="L")
        (self.root / "credentials" / "signed-out.json").write_text('{"x": "2026-12-24T10:00:00Z"}')
        self.assertEqual(self.states()["x"], "signed_out")

    def test_a_newer_sign_in_beats_an_older_sign_out(self):
        (self.root / "credentials").mkdir()
        (self.root / "credentials" / "signed-out.json").write_text('{"x": "2026-12-24T10:00:00.000Z"}')
        save(self.root, "x", signed_in=True, last_checked="2026-12-24T09:00:00.000Z")
        self.assertEqual(self.states()["x"], "signed_out")
        save(self.root, "x", signed_in=True, last_checked="2026-12-24T11:00:00.000Z")
        self.assertEqual(self.states()["x"], "signed_in")

    def test_a_sign_in_never_finished_is_not_signed_out(self):
        save(self.root, "x", signed_in=False, last_checked="C")
        self.assertEqual(self.states()["x"], "none")

    def test_a_browser_from_before_records_is_unknown(self):
        (self.root / "credentials" / "research-browser").mkdir(parents=True)
        self.assertEqual(self.states()["x"], "unknown")

    def test_a_deleted_browser_means_none(self):
        save(self.root, "x", signed_in=True)
        (self.root / "credentials" / "research-browser").rmdir()
        self.assertEqual(self.states()["x"], "none")


def auth(**user):
    return {"identities": {"user": {"openId": "ou_private", "userName": "Private Name", **user}}}


READY = {"status": "ready", "available": True, "tokenStatus": "valid", "grantedAt": "2026-12-24T21:42:47+05:30",
         "refreshExpiresAt": "2026-12-31T21:42:47+05:30"}


class LarkTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def lark(self, status, now="2026-12-25T00:00:00+00:00"):
        with mock.patch.object(accounts, "_lark_auth", return_value=status):
            return accounts.lark(self.root, now=datetime.fromisoformat(now))

    def test_signed_in_says_until_when_and_nothing_personal(self):
        a = self.lark(auth(**READY))
        self.assertEqual((a["state"], a["last_login"], a["expires"]), ("signed_in", READY["grantedAt"], READY["refreshExpiresAt"]))
        self.assertNotIn("rivate", json.dumps(a))

    def test_a_token_lark_can_renew_is_still_signed_in(self):
        a = self.lark(auth(**{**READY, "status": "needs_refresh", "tokenStatus": "needs_refresh"}))
        self.assertEqual(a["state"], "signed_in")

    def test_past_its_end_is_signed_out(self):
        self.assertEqual(self.lark(auth(**READY), now="2027-01-01T00:00:00+00:00")["state"], "signed_out")
        self.assertEqual(self.lark(auth(**{**READY, "status": "expired", "available": False, "tokenStatus": "expired"}))["state"], "signed_out")

    def test_never_set_up_is_not_signed_out(self):
        self.assertEqual(self.lark(None)["state"], "none")
        self.assertEqual(self.lark({"identities": {"user": {"status": "missing", "available": False}}})["state"], "none")

    def test_missing_after_it_was_read_once_is_signed_out(self):
        accounts.record_lark(self.root, 3)
        self.assertEqual(self.lark({"identities": {"user": {"status": "missing", "available": False}}})["state"], "signed_out")

    def test_a_failed_read_keeps_the_last_good_one_until_a_new_login(self):
        accounts.record_lark(self.root, 3)
        good = self.lark(auth(**READY))["last_fetched"]
        accounts.record_lark(self.root, error="no permission")
        a = self.lark(auth(**READY))
        self.assertEqual((a["last_fetched"], a["found"], a["error"]), (good, 3, "no permission"))
        self.assertIsNone(self.lark(auth(**{**READY, "grantedAt": "2099-01-01T00:00:00+00:00"}))["error"])

    def test_reading_newsletters_leaves_a_record(self):
        with mock.patch.object(collect, "_senders", return_value=["a.com"]):
            with mock.patch.object(collect, "_lark", return_value={"messages": []}):
                collect.newsletters("2026-12-24", root=self.root)
            self.assertEqual(self.lark(auth(**READY))["found"], 0)
            with mock.patch.object(collect, "_lark", side_effect=RuntimeError("token expired")), self.assertRaises(RuntimeError):
                collect.newsletters("2026-12-24", root=self.root)
        self.assertEqual(self.lark(auth(**READY))["error"], "token expired")


class FakeLogin:
    def __init__(self, rc=0, err=""):
        self.rc, self.err, self.returncode, self.gate = rc, err, None, threading.Event()

    def communicate(self):
        self.gate.wait(5)
        self.returncode = self.rc
        return None, self.err


class AccountsApiTest(unittest.TestCase):
    req = server_req

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.srv = fs.make_server("127.0.0.1", 0, root=self.root, token="test-token-123456", names=["mac.ts.net"])
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        lark = mock.patch.object(accounts, "_lark_auth", return_value=auth(**READY))   # never this Mac's own login
        lark.start()
        self.addCleanup(lark.stop)
        self.proc = FakeLogin()
        self.addCleanup(self.proc.gate.set)
        p = mock.patch.object(self.srv.logins, "_popen", side_effect=lambda argv: self.argv.append(argv) or self.proc)
        self.argv = []
        p.start()
        self.addCleanup(p.stop)

    def login(self, platform="x", **kw):
        return self.req("POST", "/api/accounts/login", {"platform": platform}, **kw)

    def finish(self):
        self.proc.gate.set()
        self.srv.logins.thread.join(5)

    def test_needs_the_key(self):
        self.assertEqual(self.req("GET", "/api/accounts", token=None)[0], 403)
        self.assertEqual(self.login(token=None)[0], 403)

    def test_lists_accounts_without_a_reader(self):
        code, d = self.req("GET", "/api/accounts")
        self.assertEqual((code, d["local"], d["login"], len(d["accounts"])), (200, True, None, 5))
        self.assertEqual(d["lark"]["last_login"], READY["grantedAt"])

    def test_login_opens_one_site(self):
        code, d = self.login("reddit")
        self.assertEqual((code, d["login"]["platform"], d["login"]["status"]), (200, "reddit", "running"))
        self.assertEqual(self.argv, [["node", "scripts/browser/research.mjs", "login", "reddit"]])
        self.finish()
        self.assertEqual(self.req("GET", "/api/accounts")[1]["login"]["status"], "done")

    def test_a_failed_login_says_why(self):
        self.proc.rc, self.proc.err = 2, "x: opening\nThe window was closed before you signed in.\n"
        self.login()
        self.finish()
        d = self.req("GET", "/api/accounts")[1]["login"]
        self.assertEqual((d["status"], d["error"]), ("error", "The window was closed before you signed in."))

    def test_one_window_at_a_time(self):
        self.login("x")
        self.assertEqual(self.login("reddit")[0], 409)
        self.assertEqual(self.login("x")[0], 200)      # a second tap on the same one is fine
        self.assertEqual(len(self.argv), 1)

    def test_only_from_this_mac(self):
        for h in ({"Host": "mac.ts.net"}, {"X-Forwarded-For": "100.64.0.2"}):
            self.assertFalse(self.req("GET", "/api/accounts", headers=h)[1]["local"])
            code, d = self.login(headers=h)
            self.assertEqual(code, 403)
            self.assertIn("./feed login x", d["error"])
        self.assertEqual(self.argv, [])

    def test_unknown_site(self):
        for p in ("web", "myspace", "--help", None):
            self.assertEqual(self.login(p)[0], 400)

    def test_research_jobs_cannot_open_a_login(self):
        self.assertIn("Bash(./feed login:*)", fs.DENIED)


class LoginCliTest(unittest.TestCase):
    feed, fake = cli_feed, cli_fake

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.data, self.bin = self.base / "data", self.base / "bin"
        self.bin.mkdir()
        self.fake("node", 'if [ "$1" = --version ]; then echo v22.0.0; else echo "$FEED_DATA $@"; exit 2; fi')

    def test_login_runs_the_browser_with_the_data_folder(self):
        r = self.feed("login", "x", "reddit")
        self.assertIn(f"{self.data} ", r.stdout)
        self.assertIn("research.mjs login x reddit", r.stdout)
        self.assertEqual(r.returncode, 2)               # passes on "not everything is signed in"
        self.assertEqual((self.data / "credentials").stat().st_mode & 0o777, 0o700)

    def test_login_refuses_an_unknown_site(self):
        r = self.feed("login", "myspace")
        self.assertNotIn("research.mjs", r.stdout)
        self.assertIn("myspace", r.stderr)

    def test_doctor_points_to_login(self):
        self.feed("init")
        self.assertIn("./feed login", self.feed("doctor").stdout)
        save(self.data, "x", signed_in=True)
        out = self.feed("doctor").stdout
        self.assertIn("ok   research accounts: X signed in", out)
        self.assertIn("not signed in: Instagram, Reddit, Substack", out)


if __name__ == "__main__":
    unittest.main()
