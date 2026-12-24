"""Linked pages: which links are read, the cards Sonnet/Opus see, and Haiku's 300-word summaries."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from research import pages, store  # noqa: E402

DAY = "2026-11-30"
LONG = " ".join(f"word{i}" for i in range(400))


class PagesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_which_links_are_read(self):
        self.assertTrue(pages.worth_fetching("https://www.anthropic.com/news/claude"))
        self.assertTrue(pages.worth_fetching("https://t.co/abc123"))          # a shortener: followed, checked after
        for u in ("https://x.com/a/status/1", "https://www.youtube.com/watch?v=1", "https://www.linkedin.com/posts/x",
                  "https://example.com/pic.png", "https://example.com/unsubscribe?u=1", "mailto:a@b.c", "javascript:x"):
            self.assertFalse(pages.worth_fetching(u), u)
        self.assertEqual(pages._normal_url("https://arxiv.org/pdf/2501.01234v2"), "https://arxiv.org/abs/2501.01234")

    def test_cards_never_show_the_full_text_or_link(self):
        r = pages.register(DAY, "https://example.com/post/1", self.root, text=LONG, title="A post", topics=["t1"])
        c = pages.card(DAY, r, self.root)
        self.assertEqual((c["site"], c["title"], c["words"], c["status"]), ("example.com", "A post", 400, "fetched"))
        self.assertLessEqual(len(c["preview"]), pages.PREVIEW)
        self.assertNotIn("url", c)
        failed = pages.register(DAY, "https://example.com/gone", self.root, error="HTTP 404")
        self.assertEqual(failed["status"], "failed")

    def test_require_then_summarise_makes_a_pool_item(self):
        r = pages.register(DAY, "https://example.com/post/1", self.root, text=LONG, title="A post", topics=["t1"])
        self.assertEqual(pages.mark(DAY, [r["id"], "nope"], "required", self.root, topics=["t2"]),
                         {"marked": [r["id"]], "missing": ["nope"]})
        self.assertEqual([c["id"] for c in pages.list_cards(DAY, self.root, status="required")], [r["id"]])
        got = pages.set_summary(DAY, r["id"], LONG, self.root)          # 400 words in, capped at 300
        self.assertEqual(got["words"], 300)
        it = store.load_pool(DAY, self.root)[got["item"]]
        self.assertEqual((it["platform"], it["kind"], sorted(it["topics"])), ("web", "page", ["t1", "t2"]))
        self.assertEqual(len(it["summary"].split()), 300)
        # the topic view shows the summary as the item's text
        view = store.pool_view(DAY, self.root, ids=[it["id"]])[0]
        self.assertEqual(view["text"], it["summary"])
        self.assertNotIn("summary", view)
        # a summarised page stays summarised if someone marks it again
        pages.mark(DAY, [r["id"]], "skipped", self.root)
        self.assertEqual(pages.list_cards(DAY, self.root)[0]["status"], "summarised")
        with self.assertRaises(ValueError):
            pages.set_summary(DAY, r["id"], "too short", self.root)

    def test_summary_lands_on_the_captured_page_item(self):
        store.add_items(DAY, [{"url": "https://example.com/post/1", "platform": "web", "text": "cropped", "topics": ["t1"]}], root=self.root)
        r = pages.register(DAY, "https://example.com/post/1", self.root, text=LONG)
        got = pages.set_summary(DAY, r["id"], " ".join(["fact"] * 50), self.root)
        self.assertEqual(got["item"], r["id"])
        pool = store.load_pool(DAY, self.root)
        self.assertEqual(len(pool), 1)
        self.assertEqual(pool[r["id"]]["text"], "cropped")
        self.assertTrue(pool[r["id"]]["summary"].startswith("fact"))

    def test_expand_reads_only_feed_topic_links_once(self):
        store.add_items(DAY, [
            {"url": "https://x.com/a/status/1", "platform": "x", "topics": ["t1"], "text": "see",
             "links": ["https://example.com/a", "https://x.com/b", "reply: hi https://example.com/z"]},
            {"url": "https://x.com/a/status/2", "platform": "x", "topics": ["other"], "text": "see",
             "links": ["https://example.com/b"]}], root=self.root)
        store._write_json(store.day_dir(DAY, self.root) / "feed.json", [{"id": "t1"}])
        seen = []

        def fake(urls):
            seen.extend(urls)
            return {u: {"final_url": u, "title": "T", "text": LONG} for u in urls}
        with mock.patch.object(pages, "fetch_many", side_effect=fake):
            self.assertEqual(pages.expand(DAY, self.root), {"tried": 1, "fetched": 1, "failed": 0})
            self.assertEqual(pages.expand(DAY, self.root)["tried"], 0)       # already read
        self.assertEqual(seen, ["https://example.com/a"])

    def test_html_to_text_keeps_the_article(self):
        html = ("<html><head><title>T</title><script>var x=1</script></head><body><nav>Home Menu</nav>"
                "<article><h1>Big news</h1><p>" + LONG + "</p><p>Second &amp; last.</p></article>"
                "<footer>Cookies</footer></body></html>")
        title, text = pages.html_to_text(html)
        self.assertEqual(title, "T")
        self.assertIn("Big news", text)
        self.assertIn("Second & last.", text)
        for junk in ("var x", "Home Menu", "Cookies"):
            self.assertNotIn(junk, text)


class WriterInputTest(unittest.TestCase):
    def test_writers_get_summaries_not_cropped_pages(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import feed_server as fs
        items = [{"platform": "x", "url": f"https://x.com/a/status/{i}", "text": "post"} for i in range(20)]
        items += [{"platform": "web", "url": "https://example.com/a", "text": "cropped", "summary": "the gist " * 40}]
        got = json.loads(fs.items_json(items))
        self.assertEqual(len(got), 13)                       # 12 posts and the page
        self.assertTrue(got[-1]["text"].startswith("the gist"))


if __name__ == "__main__":
    unittest.main()
