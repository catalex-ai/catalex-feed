"""Research feed ranking. Run: python3 -m unittest discover tests"""
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
from research import rank  # noqa: E402

CFG = json.loads((REPO / "config" / "research-ranking.json").read_text())
NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)


class RankTest(unittest.TestCase):
    def test_null_counts_rank_on_what_exists(self):
        item = {"platform": "linkedin", "views": None, "reposts": 100}
        self.assertGreater(rank.item_reach(item, CFG), 0)

    def test_cross_platform_beats_single(self):
        t = "2026-11-28T10:00:00+00:00"
        one = [{"platform": "x", "views": 200000, "likes": 4000, "posted_at": t}]
        two = [{"platform": "x", "views": 100000, "likes": 2000, "posted_at": t},
               {"platform": "instagram", "views": 100000, "likes": 2000, "posted_at": t}]
        self.assertGreater(rank.topic_score(two, CFG, NOW), rank.topic_score(one, CFG, NOW))

    def test_freshness_is_per_item(self):
        old = {"platform": "x", "views": 5000000, "posted_at": "2026-11-19T12:00:00+00:00"}
        fresh = {"platform": "x", "views": 1000000, "posted_at": "2026-11-28T10:00:00+00:00"}
        score = rank.topic_score([old, fresh], CFG, NOW)
        self.assertGreater(score, 0)
        self.assertAlmostEqual(score, rank.item_score(fresh, CFG, NOW))
        self.assertAlmostEqual(score, rank.topic_score([fresh], CFG, NOW))

    def test_today_beats_a_bigger_older_story(self):
        today = [{"platform": "x", "views": 150000, "posted_at": "2026-11-28T10:00:00+00:00"}]
        older = [{"platform": "x", "views": 5000000, "posted_at": "2026-11-26T20:00:00+00:00"}]
        self.assertGreater(rank.topic_score(today, CFG, NOW), rank.topic_score(older, CFG, NOW))

    def test_reach_flattens_above_the_floor_and_drops_below_it(self):
        f = CFG["decency_floor"]
        self.assertLess(rank.quality(10 * f, CFG), 4 * rank.quality(f, CFG))     # 10x reach, far less than 10x
        self.assertLess(rank.quality(f / 2, CFG), rank.quality(f, CFG) / 2)      # under the floor: cut hard
        qs = [rank.quality(r, CFG) for r in (0.01, 0.1, 0.3, 1, 3, 10)]
        self.assertEqual(qs, sorted(qs))                                          # always rises with reach
        self.assertEqual(rank.quality(0, CFG), 0.0)

    def test_item_without_time_counts_as_a_day_old(self):
        self.assertEqual(rank._age_hours({"platform": "x"}, NOW), 24.0)

    def test_freshness(self):
        self.assertEqual(rank.freshness(0, CFG), 1.0)
        self.assertAlmostEqual(rank.freshness(6, CFG), 0.5 ** 1.5)   # loses about two thirds in 6 hours
        self.assertGreater(rank.freshness(24, CFG), rank.freshness(48, CFG))
        self.assertEqual(rank.freshness(100, CFG), 0.0)              # older than 3 days is out


if __name__ == "__main__":
    unittest.main()
