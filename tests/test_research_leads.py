"""The search memory (research/search-pool.json) and GitHub trending parsing."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from research import collect, store  # noqa: E402


class LeadsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_same_lead_adds_up_and_ranks_by_hits(self):
        store.add_leads([{"platform": "instagram", "kind": "hashtag", "value": "#AIagents", "hits": "3"},
                         {"platform": "x", "kind": "search", "value": "gemini 4 neon", "hits": 1}], root=self.root, day="2026-11-29")
        r = store.add_leads([{"platform": "instagram", "kind": "hashtag", "value": "#aiagents", "hits": 2, "why": "reels on agents"}],
                            root=self.root, day="2026-11-30")
        self.assertEqual((r["added"], r["updated"]), ([], ["#aiagents"]))
        top = store.list_leads(root=self.root, day="2026-11-30")
        self.assertEqual(top[0]["value"], "#AIagents")
        self.assertEqual((top[0]["hits"], top[0]["last_day"], top[0]["why"]), (5, "2026-11-30", "reels on agents"))
        self.assertEqual([e["value"] for e in store.list_leads(root=self.root, platform="x", day="2026-11-30")], ["gemini 4 neon"])

    def test_old_leads_fade(self):
        store.add_leads([{"platform": "x", "kind": "search", "value": "old", "hits": 8}], root=self.root, day="2026-11-02")
        store.add_leads([{"platform": "x", "kind": "search", "value": "new", "hits": 2}], root=self.root, day="2026-11-30")
        self.assertEqual([e["value"] for e in store.list_leads(root=self.root, day="2026-11-30")], ["new", "old"])

    def test_bad_leads_are_skipped(self):
        r = store.add_leads([{"platform": "myspace", "kind": "search", "value": "a"},
                             {"platform": "x", "kind": "meme", "value": "a"},
                             {"platform": "x", "kind": "search", "value": ""},
                             {"platform": "instagram", "kind": "account", "value": "javascript:alert(1)"},
                             {"platform": "instagram", "kind": "account", "value": "https://www.instagram.com/openai/"}],
                            root=self.root, day="2026-11-30")
        self.assertEqual(len(r["skipped"]), 4)
        self.assertEqual(r["added"], ["https://www.instagram.com/openai/"])


TRENDING = """
<article class="Box-row">
  <h2 class="h3 lh-condensed"><a href="/obra/superpowers" class="Link">obra / superpowers</a></h2>
  <p class="col-9 color-fg-muted my-1 pr-4">An agentic skills framework &amp; methodology.</p>
  <span itemprop="programmingLanguage">Shell</span>
  <a href="/obra/superpowers/stargazers" class="Link"><svg></svg> 330,357</a>
  <span class="d-inline-block float-sm-right"><svg></svg> 910 stars today</span>
</article>
<article class="Box-row"><h2><a href="/a/b">a / b</a></h2></article>
"""


class TrendingTest(unittest.TestCase):
    def test_parses_repos_with_stars_gained(self):
        got = collect.parse_trending(TRENDING, "daily")
        self.assertEqual([g["url"] for g in got], ["https://github.com/obra/superpowers", "https://github.com/a/b"])
        r = got[0]
        self.assertEqual((r["platform"], r["kind"], r["likes"], r["stars"], r["handle"]), ("github", "repo", 910, 330357, "obra"))
        self.assertIn("910 stars today", r["text"])
        self.assertIn("methodology", r["text"])
        self.assertIsNone(got[1]["likes"])


if __name__ == "__main__":
    unittest.main()
