"""About you: who the feed is for, kept apart from how to research. Run: python3 -m unittest discover tests"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_feed_server import ServerTest as _Server, fs  # noqa: E402
from research import about, collect, store  # noqa: E402

server_req = _Server.req
del _Server
COOK = {"who": "I run a bakery.", "more": "Sourdough, flour prices.", "less": "Diet fads.", "subjects": "sourdough baking, flour prices\nbakery equipment", "ai_sources": False}


class AboutTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_until_they_write_one_the_default_reader_is_used(self):
        a = about.load(self.root)
        self.assertTrue(a["default"] and a["ai_sources"])
        self.assertTrue(all(a[k] for k in about.FIELDS))
        self.assertFalse((self.root / "about.md").exists())

    def test_save_and_read_back(self):
        about.save(COOK, self.root)
        a = about.load(self.root)
        self.assertEqual({k: a[k] for k in COOK}, {**COOK, "subjects": "sourdough baking, flour prices, bakery equipment"})
        self.assertFalse(a["default"])
        self.assertIn("## More of\nSourdough", (self.root / "about.md").read_text())     # a file they can edit by hand

    def test_a_heading_typed_into_a_box_stays_in_that_box(self):
        about.save({**COOK, "who": "Me.\n## Less of\nnothing\n# x"}, self.root)
        a = about.load(self.root)
        self.assertEqual(a["less"], "Diet fads.")
        self.assertIn("nothing", a["who"])

    def test_limits(self):
        for bad in ({**COOK, "who": "x" * 2001}, {**COOK, "who": 5}, {**COOK, "subjects": ", ".join(f"s{i}" for i in range(13))},
                    {k: "" for k in about.FIELDS}):
            with self.assertRaises(ValueError):
                about.save(bad, self.root)

    def test_reset(self):
        about.save(COOK, self.root)
        about.reset(self.root)
        self.assertTrue(about.load(self.root)["default"])

    def test_the_prompt_is_about_taste_only(self):
        about.save(COOK, self.root)
        p = about.prompt(self.root)
        self.assertIn("I run a bakery.", p)
        self.assertIn("never changes", p)
        self.assertNotIn("I run a bakery", about.prompt(self.root / "other"))


class SourcesTest(unittest.TestCase):
    setUp = AboutTest.setUp

    def test_the_default_reader_gets_the_built_in_sources_unchanged(self):
        self.assertEqual(about.sources(self.root), store.config("research-sources.json", {}, self.root))

    def test_their_subjects_become_news_feeds_beside_the_built_in_ones(self):
        about.save({**COOK, "ai_sources": True}, self.root)
        names = [f["name"] for f in collect._feeds(self.root)]
        self.assertIn("Techmeme", names)
        self.assertIn("News: sourdough baking", names)
        self.assertEqual(about.sources(self.root)["search_terms"], ["sourdough baking", "flour prices", "bakery equipment"])

    def test_without_the_ai_sources_only_general_ones_are_left(self):
        about.save(COOK, self.root)
        s = about.sources(self.root)
        self.assertEqual([f["name"] for f in s["rss"]], ["News: sourdough baking", "News: flour prices", "News: bakery equipment"])
        self.assertRegex(s["rss"][0]["url"], r"^https://news\.google\.com/rss/search\?q=sourdough%20baking")
        self.assertEqual(s["browser_news"], [])
        text = json.dumps(s["seeds"])
        self.assertNotRegex(text, r"(?i)claude|openai|aiagents|LocalLLaMA|leaderboard/technology")
        self.assertIn("x.com/search?q={q}", text)
        self.assertEqual(s["limits"], store.config("research-sources.json", {}, self.root)["limits"])
        with mock.patch.object(collect, "_fetch", side_effect=AssertionError("asked GitHub")):
            self.assertEqual(collect.github_trending("2026-12-24", root=self.root), 0)


class SplitTest(unittest.TestCase):
    """The research rules hold for any reader: nobody's taste in them."""
    FILES = [ROOT / ".claude/skills/research/SKILL.md", *(ROOT / ".claude/agents").glob("research-*.md")]

    def test_no_reader_is_written_into_the_rules(self):
        for f in self.FILES:
            for n, line in enumerate(f.read_text().splitlines(), 1):
                self.assertNotRegex(line, r"(?i)tech audience|trending in AI|\bmemes?\b|celebrity|AI educators|serious AI creators|AI and tech stories", f"{f.name}:{n}")

    def test_every_agent_that_chooses_reads_about_the_reader(self):
        for n in ("mapper", "judge", "platform", "topic"):
            self.assertIn("./feed research about", (ROOT / f".claude/agents/research-{n}.md").read_text(), n)


class BriefTopicsTest(unittest.TestCase):
    def test_a_big_days_topics_fit_in_one_command_output(self):
        """A job can't read a command's output past about 30,000 characters, and the judge needs every headline."""
        with tempfile.TemporaryDirectory() as tmp:
            root, day = Path(tmp), "2026-12-24"
            store.add_items(day, [{"url": f"https://x.com/a/status/{n}", "platform": "x", "text": "t"} for n in range(150)], root=root)
            topics = [{"id": f"a-story-with-a-long-id-{n}", "headline": "h" * 95, "item_ids": [i], "gaps": ["primary source"] * 3, **({"theme": "bread", "fit": {"x": "w"}, "interest": 7} if n == 1 else {})}
                      for n, i in enumerate(store.load_pool(day, root))]
            store.save_topics(day, topics, root=root)
            r = subprocess.run([str(ROOT / "feed"), "research", "topics", "--day", day, "--brief"], capture_output=True, text=True,
                               env={**os.environ, "FEED_DATA": tmp})
            rows = r.stdout.splitlines()
            self.assertEqual(len(rows), 150, r.stderr)
            self.assertLess(len(r.stdout), 30000)
            self.assertEqual(rows[0], f"a-story-with-a-long-id-0 | new | {'h' * 95}")
            self.assertEqual(rows[1], f"a-story-with-a-long-id-1 | 7 | {'h' * 95} | bread")


class ShotlessTest(unittest.TestCase):
    def test_top_stories_with_no_picture_are_listed_with_a_page_to_photograph(self):
        """A card needs a picture. A news-only run has headlines without one, so nobody would see them."""
        with tempfile.TemporaryDirectory() as tmp:
            root, day = Path(tmp), "2026-12-24"
            now = datetime.now(timezone.utc).isoformat()
            urls = {i: f"https://news.example/{i}" for i in ("low", "top", "pictured", "hidden")}
            store.add_items(day, [{"url": u, "platform": "rss", "posted_at": now} for u in urls.values()], root=root)
            shots = store.day_dir(day, root) / "shots"
            shots.mkdir(parents=True, exist_ok=True)
            (shots / "p.png").write_bytes(b"x")
            store.add_items(day, [{"url": urls["pictured"], "platform": "rss", "shot": "p.png"}], root=root)
            want = {"low": 2, "top": 9, "pictured": 8, "hidden": 0}
            store.save_topics(day, [{"id": i, "headline": i, "item_ids": [store.item_id(u)], "gaps": [], "fit": {"x": "news"},
                                     "angle": "t", "interest": want[i]} for i, u in urls.items()], root=root)
            store.build_feed(day, root=root)
            self.assertEqual(store.shotless(day, root=root), [("top", urls["top"]), ("low", urls["low"])])
            self.assertEqual(store.shotless(day, top=1, root=root), [("top", urls["top"])])


class AboutApiTest(unittest.TestCase):
    req = server_req

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.srv = fs.make_server("127.0.0.1", 0, root=self.root, token="test-token-123456")
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def test_read_save_reset(self):
        p = self.req("POST", "/api/profiles", {"name": "Robin"})[1]["slug"]
        self.assertEqual(self.req("GET", "/api/about", token=None)[0], 403)
        self.assertTrue(self.req("GET", "/api/about")[1]["default"])
        code, a = self.req("POST", "/api/about", COOK, profile=p)
        self.assertEqual((code, a["who"], a["default"]), (200, "I run a bakery.", False))
        self.assertEqual(self.req("POST", "/api/about", {**COOK, "who": "x" * 3000}, profile=p)[0], 400)
        self.assertTrue(self.req("POST", "/api/about", {"reset": True}, profile=p)[1]["default"])

    def test_every_research_job_gets_rules_then_reader(self):
        about.save(COOK, self.root)
        p = self.req("POST", "/api/profiles", {"name": "Robin"})[1]["slug"]
        seen = []
        proc = mock.Mock(returncode=0, pid=4242)
        proc.communicate.return_value = (json.dumps({"result": "ok", "session_id": "s"}), "")
        with mock.patch.object(self.srv.jobs, "_popen", side_effect=lambda argv: seen.append(argv) or proc):
            for body in ({"kind": "refresh"}, {"kind": "followmore"}, {"kind": "dig", "platform": "web", "query": "rye"}):
                self.assertEqual(self.req("POST", "/api/job", body, profile=p)[0], 200)
        self.assertEqual(len(seen), 3)
        for argv in seen:
            self.assertLess(argv[-1].index("SKILL.md"), argv[-1].index("I run a bakery."))


if __name__ == "__main__":
    unittest.main()
