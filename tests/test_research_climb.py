"""The hill climb: reproduces saved scores, moves the numbers towards the grades, and changes nothing until apply."""
import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from research import climb, store  # noqa: E402

DAYS = ("2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08")


def make_day(root, day, n=12):
    """n stories: the newer ones are small, the older ones are big."""
    end = datetime.fromisoformat(day + "T20:00:00+00:00")
    items, topics = [], []
    for i in range(n):
        at = (end - timedelta(hours=2 + 4 * i)).isoformat()
        url = f"https://example.com/{day}/{i}"
        items.append({"url": url, "platform": "x", "author": f"a{i}", "handle": f"a{i}", "title": "t", "text": "t",
                      "views": 20000 * (i + 1) ** 2, "likes": 200 * (i + 1) ** 2, "posted_at": at, "seen_at": end.isoformat()})
        topics.append({"id": f"d{day[-1]}s{i}", "headline": f"Story {i} of {day}", "item_ids": [store.item_id(url)], "kind": "launch",
                       "event_at": at, "audience": 3, "confidence": "confirmed", "angle": "a", "fit": {"x": "y"}})
    store.add_items(day, items, root=root, mode="lead")
    store.set_topics(day, topics, root=root)
    store._write_json(store.day_dir(day, root) / "run.json", {"ended": end.isoformat()})
    store.build_feed(day, root=root, now=end)


class Climb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for d in DAYS:
            make_day(self.root, d)
        self.days = climb.load_days(self.root)

    def grade_big(self, days=DAYS):
        """A reader who likes the big, older stories: the opposite of the default."""
        climb.save_grades([f"{d}:d{d[-1]}s{i} {min(3, i // 3)}" for d in days for i in range(12)], "me", self.days, self.root)

    def run_cmd(self, *argv):
        out = io.StringIO()
        args = {"climb": climb.cmd_climb, "apply": climb.cmd_apply}[argv[0]]
        with contextlib.redirect_stdout(out):
            args(type("A", (), {"rounds": 3, "without": []}), self.root)
        return out.getvalue()

    def test_scores_match_the_saved_feed(self):
        for d in self.days.values():
            s = climb.score_day(d, store._cfg(self.root))
            self.assertEqual(len(d["rows"]), 12)
            for t, _, e in d["rows"]:
                self.assertAlmostEqual(s[t["id"]], e["score"], delta=0.02 * e["score"] + 1e-6)

    def test_sample_is_blind_and_skips_graded(self):
        picks = climb.sample(self.days, 24)
        self.assertEqual(set(picks[0]), {"key", "headline", "angle", "unconfirmed"})
        self.assertEqual({p["key"].split(":")[0] for p in picks}, set(DAYS))
        first = picks[0]["key"]
        self.assertNotIn(first, [p["key"] for p in climb.sample(self.days, 100, skip={first})])

    def test_grades_are_checked_and_yours_wins(self):
        for bad in ("2026-01-05:nope 2", "2026-01-05:d5s1 4", "2026-01-05:d5s1"):
            with self.assertRaises(ValueError):
                climb.save_grades([bad], "me", self.days, self.root)
        self.assertEqual(climb.load_grades(self.root), {})
        climb.save_grades(["2026-01-05:d5s1 3"], "me", self.days, self.root)
        climb.save_grades(["2026-01-05:d5s1 0", "2026-01-05:d5s2 1"], "opus-1", self.days, self.root)
        climb.save_grades(["2026-01-05:d5s2 2"], "opus-2", self.days, self.root)
        self.assertEqual(climb.merged(climb.load_grades(self.root)), {"2026-01-05:d5s1": 3, "2026-01-05:d5s2": 1.5})

    def test_agreement(self):
        g = {"d:a": {"me": 3, "j": 2, "k": 0}, "d:b": {"me": 0, "j": 1, "k": 3}, "e:c": {"me": 1, "j": 1, "k": 1}}
        self.assertEqual(climb.agreement(g, "j"), (1.0, 1))     # pairs on different days aren't compared
        self.assertEqual(climb.agreement(g, "k"), (0.0, 1))
        self.assertEqual(climb.agreement({}, "j"), (None, 0))

    def test_ndcg(self):
        want = {"a": 3, "b": 1, "c": 0}
        self.assertAlmostEqual(climb.ndcg({"a": 9, "b": 5, "c": 1}, want), 1.0)
        self.assertLess(climb.ndcg({"a": 1, "b": 5, "c": 9}, want), 1.0)
        self.assertIsNone(climb.ndcg({"a": 1, "b": 2}, {"a": 2, "b": 2}))

    def test_whole_days_are_held_out(self):
        self.grade_big()
        tune, held, whole = climb.split(self.days, climb.merged(climb.load_grades(self.root)))
        self.assertTrue(whole)
        self.assertEqual((len(tune), len(held)), (3, 1))
        self.assertFalse(set(tune) & set(held))

    def test_few_days_hold_out_stories(self):
        self.grade_big(DAYS[:1])
        tune, held, whole = climb.split(self.days, climb.merged(climb.load_grades(self.root)))
        self.assertFalse(whole)
        self.assertFalse(set(tune[DAYS[0]]) & set(held[DAYS[0]]))

    def test_climb_moves_towards_the_grades_and_waits_for_apply(self):
        self.grade_big()
        mine = self.root / "config" / climb.CONFIG
        feeds = {d: (store.day_dir(d, self.root) / "feed.json").read_text() for d in DAYS}
        out = self.run_cmd("climb")
        self.assertIn("Proposal saved", out)
        self.assertFalse(mine.exists())
        p = json.loads((self.root / "tuning" / "proposal.json").read_text())
        self.assertGreater(p["note"]["tuning"][1], p["note"]["tuning"][0])
        self.assertGreater(p["note"]["held_out"][1], p["note"]["held_out"][0])
        mine.parent.mkdir()
        old = copy.deepcopy(store._cfg(self.root)); old["marker"] = 1
        store._write_json(mine, old)
        self.run_cmd("apply")
        self.assertEqual(json.loads(mine.read_text())["_tuned"]["changes"], p["note"]["changes"])
        kept = list((self.root / "tuning").glob("research-ranking-*.json"))
        self.assertEqual(json.loads(kept[0].read_text())["marker"], 1)
        self.assertEqual(feeds, {d: (store.day_dir(d, self.root) / "feed.json").read_text() for d in DAYS})

    def test_no_proposal_when_the_numbers_already_fit(self):
        want = []
        for d in DAYS:
            s = climb.score_day(self.days[d], store._cfg(self.root))
            want += [f"{d}:{i} {max(0, 3 - n // 3)}" for n, i in enumerate(sorted(s, key=lambda i: -s[i]))]
        climb.save_grades(want, "me", self.days, self.root)
        self.assertIn("No proposal: nothing helped", self.run_cmd("climb"))
        with self.assertRaises(SystemExit):
            self.run_cmd("apply")

    def test_a_tie_on_the_held_out_days_is_no_proposal(self):
        self.grade_big()
        real, held = climb.measure, set(climb.split(self.days, climb.merged(climb.load_grades(self.root)))[1])
        climb.measure = lambda days, part, cfg: 0.8 if set(part) == held else real(days, part, cfg)
        self.addCleanup(setattr, climb, "measure", real)
        self.assertIn("No proposal: the held-out part got no better", self.run_cmd("climb"))
        self.assertFalse((self.root / "tuning" / "proposal.json").exists())

    def test_no_grades(self):
        with self.assertRaises(ValueError):
            self.run_cmd("climb")


if __name__ == "__main__":
    unittest.main()
