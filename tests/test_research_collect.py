import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from research import collect, store  # noqa: E402

RSS2 = """<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>
<item><title>Hello AI</title><link>https://ex.com/a</link>
<pubDate>Fri, 27 Nov 2026 10:00:00 GMT</pubDate>
<description>&lt;p&gt;Body &lt;b&gt;text&lt;/b&gt; here&lt;/p&gt;</description></item></channel></rss>"""

ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>T</title>
<entry><title>Atom post</title><link rel="alternate" href="https://ex.com/b"/>
<updated>2026-11-27T08:30:00Z</updated><summary>Plain summary</summary></entry></feed>"""


class ParseTests(unittest.TestCase):
    def test_parse_rss2(self):
        [it] = collect.parse_feed(RSS2, "Feed")
        self.assertEqual(it["url"], "https://ex.com/a")
        self.assertEqual(it["title"], "Hello AI")
        self.assertEqual(it["posted_at"][:16], "2026-11-27T10:00")
        self.assertEqual((it["platform"], it["kind"], it["source"]), ("rss", "article", "Feed"))

    def test_parse_atom(self):
        [it] = collect.parse_feed(ATOM, "A")
        self.assertEqual(it["url"], "https://ex.com/b")
        self.assertEqual(it["posted_at"][:16], "2026-11-27T08:30")
        self.assertEqual(it["text"], "Plain summary")

    def test_html_stripped_from_summary(self):
        [it] = collect.parse_feed(RSS2, "Feed")
        self.assertEqual(it["text"], "Body text here")

    def test_summary_capped(self):
        big = RSS2.replace("Body &lt;b&gt;text&lt;/b&gt; here", "x" * 3000)
        [it] = collect.parse_feed(big, "Feed")
        self.assertLessEqual(len(it["text"]), 1000)


class NewsletterTests(unittest.TestCase):
    def _run(self, tmp, senders, triage, messages):
        calls = []

        def fake_lark(*args, **kw):
            calls.append(args)
            return triage if "+triage" in args else messages

        with mock.patch.object(collect, "_lark", fake_lark), \
             mock.patch.object(collect, "_senders", lambda *a: senders):
            n = collect.newsletters("2026-11-28", root=tmp)
        return n, calls

    def test_newsletters_filters_senders_and_batches(self):
        tmp = tempfile.mkdtemp()
        triage = {"count": 3, "messages": [
            {"message_id": "m1", "from": "Ben <hi@bensbites.com>", "subject": "Issue 5"},
            {"message_id": "m2", "from": "Bob <bob@x.com>", "subject": "Lunch?"},
            {"message_id": "m3", "from": "Run <a@therundown.ai>", "subject": "Issue 6"}]}
        msgs = {"total": 2, "messages": [
            {"message_id": "m1", "subject": "Issue 5", "body_plain_text": "Read https://ex.com/story and more"},
            {"message_id": "m3", "subject": "Issue 6", "body_plain_text": "Other"}]}
        n, calls = self._run(tmp, ["bensbites.com", "therundown.ai"], triage, msgs)
        self.assertEqual(n, 2)
        pool = store.load_pool("2026-11-28", root=tmp)
        it = pool[store.item_id("lark:m1")]
        self.assertEqual(it["kind"], "newsletter")
        self.assertIn("https://ex.com/story", it["links"])
        body_calls = [c for c in calls if "+messages" in c]
        self.assertEqual(len(body_calls), 1)  # one batched call, not one per email
        self.assertIn("m1,m3", body_calls[0])
        self.assertIn("--html=false", body_calls[0])
        flat = " ".join(" ".join(map(str, c)) for c in calls).lower()
        for bad in ("mark", "modify", "+send", "+reply", "+forward", "trash", "+message "):
            self.assertNotIn(bad, flat)

    def test_listing_without_messages_key_is_an_error(self):
        with self.assertRaises(RuntimeError):
            self._run(tempfile.mkdtemp(), ["x.com"], {"items": []}, {})

    def test_no_senders_is_an_error(self):
        with self.assertRaises(RuntimeError):
            self._run(tempfile.mkdtemp(), [], {"messages": []}, {})

    def test_feed_data_env_is_honoured(self):
        tmp = tempfile.mkdtemp()
        env = {**os.environ, "FEED_DATA": tmp}
        import subprocess
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "feed.py"), "research", "status", "--day", "2026-01-01"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((Path(tmp) / "research" / "days" / "2026-01-01").exists())


class RssRunTests(unittest.TestCase):
    def test_rss_adds_recent_only(self):
        tmp = tempfile.mkdtemp()
        old = RSS2.replace("2026-11-27", "2020-01-01").replace("Fri, 27 Nov 2026", "Wed, 01 Jan 2020")
        with mock.patch.object(collect, "_feeds", lambda *a: [{"name": "F", "url": "u1"}, {"name": "G", "url": "u2"}]), \
             mock.patch.object(collect, "_fetch", lambda u: RSS2 if u == "u1" else old):
            n = collect.rss("2026-11-28", since_hours=24 * 365 * 10, root=tmp, now=collect.datetime(2026, 11, 28, tzinfo=collect.timezone.utc))
            self.assertEqual(n, 1)

    def test_config_from_the_data_folder_wins(self):
        tmp, seen = tempfile.mkdtemp(), []

        def fetch(u):
            seen.append(u)
            return RSS2
        with mock.patch.object(collect, "_fetch", fetch):
            collect.rss("2026-11-28", root=tmp)                 # no config/ in the data folder: this repo's feeds
            self.assertEqual(len(seen), 18)
            seen.clear()
            (Path(tmp) / "config").mkdir()
            (Path(tmp) / "config" / "research-sources.json").write_text(json.dumps({"rss": [{"name": "Mine", "url": "mine"}]}))
            collect.rss("2026-11-28", root=tmp)
        self.assertEqual(seen, ["mine"])

    def test_rss_skips_failures(self):
        tmp = tempfile.mkdtemp()

        def boom(u):
            raise OSError("down")
        with mock.patch.object(collect, "_feeds", lambda *a: [{"name": "F", "url": "u1"}]), \
             mock.patch.object(collect, "_fetch", boom):
            self.assertEqual(collect.rss("2026-11-28", root=tmp), 0)

    def test_add_raw_jsonl(self):
        tmp = tempfile.mkdtemp()
        f = Path(tmp) / "x.jsonl"
        f.write_text(json.dumps({"url": "https://x.com/a/1", "platform": "x", "kind": "post", "text": "hi"}) + "\n\n")
        self.assertEqual(collect.add_raw("2026-11-28", [str(f)], root=tmp), 1)


if __name__ == "__main__":
    unittest.main()
