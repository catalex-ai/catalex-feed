"""What failed in a run, and whether it can be continued or repaired. Run: python3 -m unittest discover tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from research import accounts, collect, failures, store  # noqa: E402

DAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")
SID = "11111111-2222-3333-4444-555555555555"
ago = lambda **kw: (datetime.now(timezone.utc) - timedelta(**kw)).isoformat(timespec="seconds")
CAP = dict(cmd="item", platform="x", url="https://x.com/a/status/1")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live = False
        for p in (mock.patch.object(failures, "_processes", side_effect=lambda: f"claude -p --session-id {SID}" if self.live else ""),
                  mock.patch.object(accounts, "lark", side_effect=lambda *a, **k: {"state": self.lark}),
                  mock.patch.dict(os.environ)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("FEED_UNATTENDED", None)
        os.environ.pop("FEED_SESSION", None)
        self.lark = "signed_in"

    def run_json(self, day=DAY, **kw):
        store._write_json(store.day_dir(day, self.root) / "run.json", {"started": ago(hours=1), "session": SID, "limits": {"hours": 3, "rounds": 6}, **kw})

    def fail(self_, key="capture|item|x|https://x.com/a/status/1", why="Timeout", **kw):
        failures.fail(DAY, key, why, root=self_.root, **kw)

    def keys(self, state="open"):
        return [f["key"] for f in failures.listing(DAY, self.root) if f["state"] == state]


class LogTest(Base):
    def test_a_failure_stays_until_it_is_fixed(self):
        self.run_json()
        self.fail(), self.fail(why="busy")
        [f] = failures.listing(DAY, self.root)
        self.assertEqual((f["state"], f["why"]), ("open", "busy"))
        failures.fixed(DAY, f["key"], root=self.root)
        self.assertEqual(failures.listing(DAY, self.root), [])

    def test_an_earlier_run_the_same_day_does_not_count(self):
        self.run_json()
        self.fail()
        self.run_json(started=(datetime.now(timezone.utc) + timedelta(seconds=2)).isoformat())
        self.assertEqual(self.keys(), [])

    def test_given_up_only_after_three_repairs_not_during_the_run(self):
        self.run_json()
        for _ in range(9):
            self.fail()
        self.assertEqual(len(self.keys()), 1)
        for _ in range(3):
            self.assertEqual(len(self.keys()), 1)
            failures.start_repair(DAY, root=self.root)
            self.fail()
        self.assertEqual((self.keys(), len(self.keys("gave_up"))), ([], 1))

    def test_a_dig_from_the_phone_is_not_part_of_the_run(self):
        self.run_json()
        os.environ["FEED_UNATTENDED"] = "1"
        self.fail()
        self.assertEqual(self.keys(), [])
        os.environ["FEED_SESSION"] = SID
        self.fail()
        self.assertEqual(len(self.keys()), 1)

    def test_a_signed_out_site_waits_for_a_person(self):
        self.run_json()
        self.fail("signed-out|x", "x is signed out")
        with mock.patch.object(accounts, "states", return_value=[{"platform": "x", "state": "signed_out"}]):
            self.assertEqual((self.keys(), self.keys("waiting")), ([], ["signed-out|x"]))
        with mock.patch.object(accounts, "states", return_value=[{"platform": "x", "state": "signed_in"}]):
            self.assertEqual(self.keys(), ["signed-out|x"])

    def test_only_pages_worth_another_try(self):
        self.run_json()
        store._write_json(store.day_dir(DAY, self.root) / "pages.json", {str(i): {"id": str(i), "url": f"https://e.com/{i}", "status": "failed", "error": e}
                          for i, e in enumerate(["HTTP 404", "HTTP 403", "too little text (a paywall)", "HTTP 520", "page.goto: Timeout 30000ms exceeded.",
                                                 "URLError: <urlopen error [Errno 8] nodename nor servname provided>", "page.goto: net::ERR_INTERNET_DISCONNECTED"])})
        self.assertEqual(self.keys(), ["page|3", "page|4", "page|5", "page|6"])

    def test_a_platform_that_gave_nothing_and_unjudged_stories(self):
        self.run_json(round=1, agents={"platform": {"x": {"id": "a"}, "web-news": {"id": "b"}}})
        store.add_items(DAY, [{"url": "https://ex.com/1", "platform": "web"}], root=self.root)
        store._write_json(store.day_dir(DAY, self.root) / "topics.json", [{"id": "t", "headline": "H", "item_ids": []}])
        self.assertEqual(self.keys(), ["sweep|x", "judge|topics"])

    def test_commands_cannot_smuggle_shell_in(self):
        self.run_json()
        self.fail('capture|item|web|u', url='https://e.com/"$(rm -rf ~)`x`\\', cmd="page", platform="web")
        [f] = failures.listing(DAY, self.root)
        url = f["retry"].split('page "')[1].split('" --day')[0]
        for c in '"$`\\ ':
            self.assertNotIn(c, url)


class SourcesTest(Base):
    def test_newsletters(self):
        self.run_json()
        with mock.patch.object(collect, "_senders", return_value=["a.com"]):
            with mock.patch.object(collect, "_lark", side_effect=RuntimeError("token expired")):
                for self.lark, want in (("none", ([], [])), ("signed_out", ([], ["source|newsletters"])), ("signed_in", (["source|newsletters"], []))):
                    with self.assertRaises(RuntimeError):
                        collect.newsletters(DAY, root=self.root)
                    self.assertEqual((self.keys(), self.keys("waiting")), want)
            with mock.patch.object(collect, "_lark", return_value={"messages": []}):
                collect.newsletters(DAY, root=self.root)
        self.assertEqual(self.keys(), [])

    def test_a_feed_that_timed_out_but_not_one_that_is_gone(self):
        self.run_json()
        feeds = [{"name": "Slow", "url": "s"}, {"name": "Gone", "url": "g"}]
        errs = {"s": TimeoutError("timed out"), "g": RuntimeError("HTTP Error 404: Not Found")}
        with mock.patch.object(collect, "_feeds", return_value=feeds), mock.patch("sys.stderr"):
            def broken(url):
                raise errs[url]
            with mock.patch.object(collect, "_fetch", side_effect=broken):
                collect.rss(DAY, root=self.root)
            self.assertEqual(self.keys(), ["source|rss|Slow"])
            with mock.patch.object(collect, "_fetch", return_value="<rss><channel></channel></rss>"):
                collect.rss(DAY, root=self.root)
        self.assertEqual(self.keys(), [])


class HealthTest(Base):
    def last(self):
        return failures.last_run(self.root)

    def can(self):
        h = self.last()
        return h["state"], h["can_continue"], h["can_repair"]

    def test_no_run_yet(self):
        self.assertEqual(self.can(), ("none", False, False))

    def test_going(self):
        self.run_json()
        self.live = True
        self.fail()
        self.assertEqual(self.can(), ("running", False, False))

    def test_a_command_that_only_mentions_the_run_is_not_the_run(self):
        self.run_json()
        with mock.patch.object(failures, "_processes", return_value=f"grep {SID} run.json\n"):
            self.assertEqual(self.can()[0], "interrupted")

    def test_died(self):
        self.run_json(stopped={"at": ago(minutes=5), "why": "API error"})
        self.assertEqual(self.can(), ("interrupted", True, False))
        self.assertEqual((self.last()["why"], self.last()["day"]), ("API error", DAY))
        self.fail()
        self.assertEqual(self.can(), ("interrupted", True, True))

    def test_finished_clean_or_with_failures(self):
        self.run_json(ended=ago(minutes=1))
        self.assertEqual(self.can(), ("finished", False, False))
        self.fail()
        self.assertEqual(self.can(), ("finished", False, True))
        self.assertEqual(self.last()["failed"], 1)

    def test_only_the_latest_run_counts_and_only_for_a_day(self):
        y = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
        self.run_json(day=y, started=ago(hours=20))
        self.assertEqual((self.last()["day"], self.last()["can_continue"]), (y, True))
        self.run_json(day=y, started=ago(hours=30))
        self.assertFalse(self.last()["can_continue"])
        self.run_json(ended=ago(minutes=1))
        self.assertEqual((self.last()["day"], self.last()["can_continue"]), (DAY, False))

    def test_a_run_without_a_session_is_going_while_it_writes(self):
        self.run_json(session=None)
        self.assertEqual(self.can()[0], "running")
        for f in (self.root / "research" / "days" / DAY).glob("*.json"):
            os.utime(f, (1000, 1000))
        self.assertEqual(self.can()[0], "interrupted")


class ContinueTest(Base):
    def test_time_used_counts_but_leaves_an_hour(self):
        self.run_json(started=ago(hours=9), agents={"platform": {"x": {"id": "old1"}}, "topic": {"t": {"id": "old2"}}}, round=2)
        p = store.day_dir(DAY, self.root) / "run.json"
        crash = (datetime.now(timezone.utc) - timedelta(hours=7.5)).timestamp()
        os.utime(p, (crash, crash))
        j = failures.continue_run(DAY, root=self.root, session="new")
        self.assertAlmostEqual(store.run_hours(j), 1.5, delta=0.1)
        self.assertEqual((j["session"], j["round"], j.get("agents")), ("new", 2, None))
        r = store.run_progress(DAY, root=self.root)
        self.assertAlmostEqual(r["elapsed_hours"], 1.5, delta=0.1)
        self.assertIn("X", r["steps"][0]["detail"])            # still says what the first part read
        self.run_json(started=ago(hours=3))
        self.assertAlmostEqual(store.run_hours(failures.continue_run(DAY, root=self.root)), 2, delta=0.1)

    def test_where_to_pick_up(self):
        step = lambda **kw: (self.run_json(**kw), failures.resume_point(DAY, self.root))[1]
        self.assertEqual(step(done=["sweep:reddit"], agents={"platform": {"x": {}, "reddit": {}}})["step"], 2)
        self.assertEqual(step(done=["sweep:reddit"])["already_swept"], ["reddit"])
        self.assertEqual(step(notes=[{"at": ago(minutes=1), "text": "round 0 done"}])["step"], 3)
        self.assertEqual({k: v for k, v in step(round=2).items() if k in ("step", "round")}, {"step": 5, "round": 2})
        self.assertEqual(step(round=3, notes=[{"at": ago(minutes=1), "text": "stopped after round 3: nothing new"}])["step"], 6)

    def test_nothing_to_continue(self):
        self.run_json(ended=ago(minutes=1))
        with self.assertRaises(ValueError):
            failures.continue_run(DAY, root=self.root)


class CliTest(Base):
    def cli(self, *args, **env):
        return subprocess.run([sys.executable, str(ROOT / "scripts/feed.py"), "research", *args, "--day", DAY], capture_output=True, text=True,
                              env={**os.environ, "FEED_DATA": str(self.root), **env})

    def test_a_run_from_start_to_repair(self):
        j = json.loads(self.cli("run", "--start", FEED_SESSION=SID).stdout)
        self.assertEqual((j["session"], j["round"]), (SID, 0))
        self.cli("run", "--done", "sweep:x")
        r = self.cli("run", "--continue", FEED_SESSION="s2")
        j = json.loads(r.stdout)
        self.assertEqual((j["session"], j["resume"]["step"], j["resume"]["already_swept"]), ("s2", 2, ["x"]), r.stderr)
        self.cli("failures", "--fail", "topic:grok-bots", "--why", "the agent never came back")
        out = self.cli("failures", "--repair").stdout
        self.assertIn("topic|grok-bots", out)
        self.assertIn("the agent never came back", out)
        self.cli("failures", "--fixed", "topic:grok-bots")
        self.assertIn("Nothing to repair", self.cli("failures").stdout)
        self.assertNotEqual(self.cli("failures", "--fail", "rm -rf", "--why", "x").returncode, 0)
        self.cli("run", "--end")
        j = json.loads(self.cli("run", "--start").stdout)          # a fresh run starts clean
        self.assertEqual([j.get(k) for k in ("session", "done", "continued_at", "agents")], [None] * 4)


if __name__ == "__main__":
    unittest.main()
