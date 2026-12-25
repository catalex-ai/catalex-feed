"""The research feed's story score and platform fit.
Run: python3 -m unittest discover tests"""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
from research import rank, store  # noqa: E402

CFG = json.loads((REPO / "config" / "research-ranking.json").read_text())
NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
DAY = "2026-12-01"


def post(views=200000, hours=2, platform="x", handle="@a", **kw):
    return {"platform": platform, "views": views, "handle": handle,
            "posted_at": (NOW - timedelta(hours=hours)).isoformat(), **kw}


class StoryScoreTest(unittest.TestCase):
    def test_audience_never_lifts_a_story_nobody_engaged_with(self):
        t = {"audience": 3, "angle": "a take", "fit": {"x": "news"}}
        self.assertEqual(rank.story_parts(t, [post(views=0)], CFG, NOW)["score"], 0.0)

    def test_interest_is_the_finer_scale_and_wins_over_an_old_audience(self):
        items = [post()]
        s = lambda **t: rank.story_parts(t, items, CFG, NOW)
        self.assertAlmostEqual(s(interest=10)["score"], s(audience=3)["score"])
        self.assertGreater(s(interest=8)["score"], s(interest=6)["score"])
        self.assertEqual(s(interest=0, audience=3)["score"], 0.0)
        self.assertEqual((s(interest=8)["interest"], s(audience=3)["interest"]), (8, None))

    def test_interest_counts_in_full_and_virality_square_rooted(self):
        items = [post()]
        hi = rank.story_parts({"audience": 3}, items, CFG, NOW)["score"]
        lo = rank.story_parts({"audience": 1}, items, CFG, NOW)["score"]
        self.assertAlmostEqual(lo / hi, 1 / 3, places=3)
        self.assertEqual(rank.story_parts({"audience": 0}, items, CFG, NOW)["score"], 0.0)

    def test_no_fit_means_zero_for_that_platform(self):
        p = rank.story_parts({"fit": {"linkedin": "a work shift"}}, [post()], CFG, NOW)["platform"]
        self.assertEqual((p["x"], p["instagram"]), (0.0, 0.0))
        self.assertGreater(p["linkedin"], 0)

    def test_unjudged_story_counts_for_every_platform(self):
        p = rank.story_parts({}, [post()], CFG, NOW)["platform"]
        self.assertTrue(all(v > 0 for v in p.values()))

    def test_no_angle_goes_to_the_bottom(self):
        items = [post()]
        with_angle = rank.story_parts({"angle": "say this"}, items, CFG, NOW)["score"]
        without = rank.story_parts({"angle": ""}, items, CFG, NOW)["score"]
        self.assertAlmostEqual(without / with_angle, CFG["angle_missing"])

    def test_age_comes_from_the_event_not_a_fresh_post(self):
        items = [post(hours=1)]
        old_event = {"event_at": (NOW - timedelta(days=6)).isoformat(), "kind": "breaking"}
        new_event = {"event_at": (NOW - timedelta(hours=1)).isoformat(), "kind": "breaking"}
        x = lambda t: rank.story_parts(t, items, CFG, NOW)["platform"]["x"]
        self.assertLess(x(old_event), x(new_event) / 10)

    def test_each_platform_stretches_the_window_by_its_lifespan(self):
        t = {"event_at": (NOW - timedelta(hours=20)).isoformat(), "kind": "breaking"}
        f = rank.story_parts(t, [post()], CFG, NOW)["freshness"]
        life = CFG["platform_lifespan"]
        for a, b in (("x", "linkedin"), ("x", "instagram"), ("linkedin", "instagram")):
            if life[a] < life[b]:
                self.assertLess(f[a], f[b])
            elif life[a] == life[b]:
                self.assertAlmostEqual(f[a], f[b])

    def test_more_research_adds_posts_not_score(self):
        one = [post(views=300000)]
        many = one + [post(views=1000, handle=f"@x{n}") for n in range(10)]
        self.assertLessEqual(rank.virality(many, CFG, NOW), rank.virality(one, CFG, NOW))

    def test_separate_sources_count_once_each(self):
        same = [post(handle="@a"), post(handle="@a"), post(handle="@a")]
        apart = [post(handle="@a"), post(handle="@b"), {"platform": "web", "url": "https://www.theverge.com/x"}]
        self.assertEqual(rank.references(same), 1)
        self.assertEqual(rank.references(apart), 3)

    def test_hoax_scores_zero(self):
        self.assertEqual(rank.story_parts({"confidence": "hoax"}, [post()], CFG, NOW)["score"], 0.0)

    def test_breakout_from_a_small_account_is_boosted(self):
        big = post(views=200000, followers=5000000)
        small = post(views=200000, followers=20000)
        self.assertGreater(rank.virality([small], CFG, NOW), rank.virality([big], CFG, NOW))

    def test_an_earlier_days_posts_keep_their_virality(self):
        found = (NOW - timedelta(days=4)).isoformat()
        old = post(hours=100, seen_at=found)
        self.assertGreater(rank.virality([old], CFG, NOW), 0)
        stale_when_found = post(hours=100, seen_at=NOW.isoformat())
        self.assertEqual(rank.virality([stale_when_found], CFG, NOW), 0)

    def test_an_old_subject_with_a_big_wave_is_news_again(self):
        launch = {"kind": "launch", "event_at": (NOW - timedelta(days=100)).isoformat()}
        wave = [post(views=5000000, likes=80000, reposts=8000, comments=3000, hours=h, handle=f"@w{h}")
                for h in (5, 20, 30)]
        self.assertGreaterEqual(rank.virality(wave, CFG, NOW), CFG["resurge"]["min_buzz"])
        ph, buzz, t = rank.phase(launch, wave, CFG, NOW)
        self.assertEqual(ph, "news_again")
        self.assertEqual(t, NOW - timedelta(hours=5))
        self.assertEqual(rank.phase(launch, wave[:1], CFG, NOW)[0], "news")       # one author: just old news
        quiet = [post(views=3000, hours=h, handle=f"@q{h}") for h in (5, 20, 30)]
        self.assertEqual(rank.phase({**launch, "kind": "evergreen"}, quiet, CFG, NOW)[0], "evergreen")
        # a 5-day-old story people are still discussing is just news, aged from its event
        young = CFG["resurge"]["min_age_days"] * 24 - 6
        recent = {"kind": "breaking", "event_at": (NOW - timedelta(hours=young)).isoformat()}
        self.assertEqual(rank.phase(recent, wave, CFG, NOW), ("news", 0.0, NOW - timedelta(hours=young)))
        # evergreen is aged from its newest strong post: is it still being shared?
        shared = [post(views=300000, likes=5000, hours=30, handle="@s")]
        self.assertEqual(rank.phase({**launch, "kind": "evergreen"}, shared, CFG, NOW)[2], NOW - timedelta(hours=30))

    def test_a_story_with_no_counts_takes_the_days_typical_values(self):
        web_only = [{"platform": "web", "url": "https://example.com/a", "posted_at": NOW.isoformat()}]
        typical = {"virality": 0.4, "audience": 2 / 3, "age_hours": 10}
        p = rank.story_parts({}, web_only, CFG, NOW, typical)
        self.assertEqual((p["virality"], p["audience"]), (0.4, (2 / 3) ** CFG["audience_power"]))
        self.assertEqual(sorted(p["estimated"]), ["audience", "virality"])
        self.assertGreater(p["score"], 0)
        nothing = rank.story_parts({}, [{"platform": "web"}], CFG, NOW, typical)
        self.assertEqual(nothing["age_hours"], 10)
        self.assertIn("age", nothing["estimated"])

    def test_relevance_drops_a_fixed_step_for_every_tenfold(self):
        self.assertEqual(rank.grade(1, CFG), 1.0)
        step = 1 / CFG["grade"]["decades"]
        self.assertAlmostEqual(rank.grade(0.1, CFG), 1 - step)
        self.assertAlmostEqual(rank.grade(0.01, CFG), 1 - 2 * step)
        self.assertEqual(rank.grade(0, CFG), 0.0)
        self.assertEqual(rank.grade(1e-12, CFG), 0.0)

    def test_bookmarks_count(self):
        self.assertGreater(rank.item_reach(post(bookmarks=2000), CFG), rank.item_reach(post(), CFG))

    def test_quotes_and_the_top_replys_likes_count(self):
        base = rank.item_reach(post(), CFG)
        self.assertGreater(rank.item_reach(post(quotes=300), CFG), base)
        self.assertGreater(rank.item_reach(post(top_reply_likes=2000), CFG), base)
        # X counts a quote above a repost
        self.assertGreater(rank.item_reach(post(quotes=100), CFG), rank.item_reach(post(reposts=100), CFG))

    def test_a_breakout_is_measured_against_the_accounts_usual_views(self):
        self.assertEqual(rank.outlier_boost(post(views=20000, author_views=15000), CFG), 0.0)   # its normal
        big = rank.outlier_boost(post(views=2000000, author_views=20000), CFG)
        self.assertAlmostEqual(big, CFG["outlier"]["max_boost"])                          # 100x its usual
        mid = rank.outlier_boost(post(views=100000, author_views=20000), CFG)            # 5x its usual
        self.assertTrue(0 < mid < big)
        # the usual views beat followers when both are known
        self.assertEqual(rank.outlier_boost(post(views=30000, author_views=20000, followers=1000), CFG), 0.0)
        self.assertGreater(rank.outlier_boost(post(views=30000, followers=1000), CFG), 0)

    def test_trending_lists_count_position_and_staying_power(self):
        self.assertEqual(rank.trending([post()], CFG)["score"], 0.0)
        once_top = rank.trending([post(trending=["x-news:1:2026-12-01T10"])], CFG)["score"]
        once_low = rank.trending([post(trending=["x-news:9:2026-12-01T10"])], CFG)["score"]
        stayed = rank.trending([post(trending=[f"x-news:1:2026-12-01T{h:02d}" for h in range(10)])], CFG)
        self.assertGreater(once_top, once_low)
        self.assertGreater(stayed["score"], once_top)
        self.assertAlmostEqual(stayed["score"], 1.0)
        self.assertEqual(stayed["lists"], ["x-news"])
        # one check seen twice (two posts on the same list at the same hour) counts once, at its best position
        twice = rank.trending([post(trending=["x-news:4:2026-12-01T10"]), post(trending=["x-news:2:2026-12-01T10"])], CFG)
        self.assertAlmostEqual(twice["score"], rank.trending([post(trending=["x-news:2:2026-12-01T10"])], CFG)["score"])
        self.assertEqual(rank.trending([post(trending=["junk", "x-news:top:1"])], CFG)["score"], 0.0)

    def test_a_story_on_a_trending_list_ranks_higher(self):
        t = {"audience": 3, "angle": "a take"}
        plain = rank.story_parts(t, [post()], CFG, NOW)
        listed = rank.story_parts(t, [post(trending=["x-news:1:2026-12-01T10"])], CFG, NOW)
        self.assertGreater(listed["score"], plain["score"])
        self.assertEqual(plain["trend_factor"], 1.0)
        self.assertLessEqual(listed["trend_factor"], 1 + CFG["trending"]["boost"])


class FeedTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "config").mkdir()
        (self.root / "config" / "research-ranking.json").write_text(json.dumps(CFG))

    def tearDown(self):
        self._tmp.cleanup()

    def _day(self, day, specs, now=NOW):
        """specs: [(topic id, views, extra topic fields)]."""
        (store.day_dir(day, self.root) / "shots").mkdir(parents=True, exist_ok=True)
        (store.day_dir(day, self.root) / "shots" / "a.png").write_bytes(b"png")
        topics = []
        for tid, views, extra in specs:
            url = f"https://x.com/{tid}/status/1"
            store.add_items(day, [{"url": url, "platform": "x", "views": views, "shot": "shots/a.png",
                                   "handle": f"@{tid}", "posted_at": (now - timedelta(hours=2)).isoformat()}],
                            root=self.root)
            iid = store.item_id(url)
            topics.append({"id": tid, "headline": tid, "item_ids": [iid], "lead_id": iid,
                           "research_md": None, "gaps": [], "status": "open", **extra})
        store.save_topics(day, topics, root=self.root)
        return store.build_feed(day, root=self.root, now=now)

    def test_filter_shows_only_stories_that_fit(self):
        self._day(DAY, [("a", 500000, {"fit": {"x": "news today"}, "audience": 3, "angle": "t"}),
                        ("b", 900000, {"fit": {"instagram": "a demo"}, "audience": 3, "angle": "t"})])
        page = lambda fit: store.feed_page(0, 10, root=self.root, now=NOW, fit=fit)
        ids = lambda fit: [(c["id"], c.get("fill")) for c in page(fit)]
        # the platform's own stories first, then the rest of the feed fills in
        self.assertEqual(ids("x"), [("a", False), ("b", True)])
        self.assertEqual(ids("instagram"), [("b", False), ("a", True)])
        self.assertEqual([f for _, f in ids("linkedin")], [True, True])
        self.assertEqual(sorted(i for i, _ in ids(None)), ["a", "b"])
        self.assertFalse(page("x")[1]["fits"])
        c = store.feed_page(0, 10, root=self.root, now=NOW, fit="x")[0]
        self.assertEqual(c["fit"], {"x": "news today"})
        self.assertTrue(0 < c["score"] <= 1)
        self.assertAlmostEqual(c["score"], rank.grade(c["raw_score"], CFG), places=2)
        self.assertTrue({"virality", "audience", "angle", "freshness", "references", "reference_factor", "momentum",
                         "age_hours", "window_hours", "platform", "fresh_weight"} <= set(c["parts"]))
        self.assertEqual(c["parts"]["platform"], "x")

    def test_under_the_bar_fills_in_before_other_platforms(self):
        self._day(DAY, [("big", 900000, {"fit": {"x": "n"}}), ("tiny", 10, {"fit": {"x": "n"}}),
                        ("other", 900000, {"fit": {"instagram": "n"}})])
        cs = store.feed_page(0, 10, root=self.root, now=NOW, fit="x")
        # tested against the Opus grades: the platform's own stories (above, then under the bar)
        # before stories made for another platform
        self.assertEqual([(c["id"], c["fill"], c["fits"]) for c in cs],
                         [("big", False, True), ("tiny", True, True), ("other", True, False)])

    def test_unseen_stories_come_before_read_ones_and_nothing_is_dropped(self):
        yday = "2026-11-30"
        self._day(yday, [("old-unseen", 500000, {})], now=NOW - timedelta(days=1))
        self._day(DAY, [("a", 900000, {}), ("b", 800000, {})])
        prof = store.create_profile("A", root=self.root)
        store.mark("feed", "a", "seen", day=DAY, root=self.root, profile=prof)
        ids = lambda **kw: [c["id"] for c in store.feed_page(0, 10, root=self.root, now=NOW, profile=prof, **kw)]
        # one edition per day, newest first; within today, unseen first
        self.assertEqual(ids(), ["b", "a", "old-unseen"])
        # read after the phone loaded its first page: it keeps its place while they scroll
        self.assertEqual(ids(since="2000-01-01T00:00:00+00:00"), ["a", "b", "old-unseen"])

    def test_freshness_is_measured_at_the_last_run_not_the_clock(self):
        store.run_state(DAY, root=self.root, ended=(NOW - timedelta(days=2)).isoformat())
        self._day(DAY, [("a", 500000, {"kind": "launch", "event_at": (NOW - timedelta(days=3)).isoformat()})],
                  now=NOW - timedelta(days=2))
        # posts were found two days ago (seen_at is the real clock in add_items, so pin it)
        pool = store.load_pool(DAY, root=self.root)
        for it in pool.values():
            it["seen_at"] = (NOW - timedelta(days=2)).isoformat()
        store._write_pool(store._pool_path(DAY, self.root), pool)
        self.assertEqual(store.scored_at(self.root, DAY), NOW - timedelta(days=2))
        e = store.build_feed(DAY, root=self.root)[0]
        self.assertAlmostEqual(e["parts"]["age_hours"], 24, places=3)    # one day old at the last run

    def test_hoax_and_off_audience_stories_are_hidden(self):
        self._day(DAY, [("a", 500000, {"confidence": "hoax"}), ("b", 500000, {"audience": 0}), ("z", 500000, {"interest": 0}),
                        ("c", 500000, {})])
        self.assertEqual([c["id"] for c in store.cards("feed", DAY, root=self.root, now=NOW)], ["c"])

    def test_a_day_read_only_from_news_sites_still_ranks_by_interest(self):
        """News sites show no counts, so nothing that day has a typical virality to borrow."""
        store.add_items(DAY, [{"url": f"https://news.example/{i}", "platform": "rss", "posted_at": NOW.isoformat()} for i in "ab"], root=self.root)
        store.save_topics(DAY, [{"id": i, "headline": i, "item_ids": [store.item_id(f"https://news.example/{i}")], "gaps": [],
                                 "fit": {"x": "news"}, "angle": "t", "interest": n} for i, n in (("a", 3), ("b", 9))], root=self.root)
        feed = store.build_feed(DAY, root=self.root, now=NOW)
        self.assertEqual([e["id"] for e in sorted(feed, key=lambda e: e["rank"])], ["b", "a"])
        self.assertGreater(feed[0]["score"], CFG["bar"])
        self.assertIn("virality", feed[0]["parts"]["estimated"])

    def test_a_story_from_an_earlier_day_ranks_below_new_ones(self):
        yday = "2026-11-30"
        self._day(yday, [("old", 900000, {"theme": "maths"})], now=NOW - timedelta(days=1))
        feed = self._day(DAY, [("old-again", 10**7, {}), ("new", 1000, {"theme": "maths",
                                                                          "event_at": NOW.isoformat()})])
        # old-again shares its post with yesterday's card: a repeat, below the small new story
        store.add_items(DAY, [], root=self.root)
        topics = store.load_topics(DAY, root=self.root)
        topics[0]["item_ids"] = [store.item_id("https://x.com/old/status/1")]
        store.add_items(DAY, [{"url": "https://x.com/old/status/1", "platform": "x", "views": 10**7,
                               "posted_at": NOW.isoformat(), "shot": "shots/a.png"}], root=self.root)
        store.save_topics(DAY, topics, root=self.root)
        feed = store.build_feed(DAY, root=self.root, now=NOW)
        self.assertEqual([e["id"] for e in feed], ["new", "old-again"])
        self.assertEqual(feed[1]["repeat_of"], f"{yday}:old")
        self.assertEqual(feed[0]["earlier"], [{"id": "old", "day": yday, "headline": "old"}])
        # each day keeps its own edition: today's repeat sinks within today, yesterday's card stays in yesterday
        self.assertEqual([c["id"] for c in store.feed_page(0, 10, root=self.root, now=NOW)], ["new", "old-again", "old"])

    def test_the_judge_can_link_a_story_to_an_earlier_days_copy(self):
        yday = "2026-11-30"
        self._day(yday, [("first", 900000, {})], now=NOW - timedelta(days=1))
        feed = self._day(DAY, [("again", 900000, {"same_as": f"{yday}:first"}), ("new", 1000, {})])
        by = {e["id"]: e for e in feed}
        self.assertEqual(by["again"]["repeat_of"], f"{yday}:first")
        self.assertEqual([c["id"] for c in store.feed_page(0, 10, root=self.root, now=NOW)], ["new", "again", "first"])
        with self.assertRaises(ValueError):
            store.set_topics(DAY, [{"id": "new", "same_as": "first"}], root=self.root, partial=True)

    def test_momentum_lifts_the_climbing_story_within_its_platform(self):
        store.run_state(DAY, root=self.root, started=(NOW - timedelta(hours=1)).isoformat())
        self._day(DAY, [("a", 100000, {}), ("b", 100000, {})])
        for tid, later in (("a", 100500), ("b", 300000)):
            url = f"https://x.com/{tid}/status/1"
            store.add_items(DAY, [{"url": url, "views": later, "seen_at": (NOW + timedelta(minutes=20)).isoformat()}],
                            root=self.root, mode="momentum")
        # the first snapshot is the original capture; make it inside this run
        pool = store.load_pool(DAY, root=self.root)
        for it in pool.values():
            it["history"][-1]["at"] = (NOW - timedelta(minutes=10)).isoformat()
        store._write_pool(store._pool_path(DAY, self.root), pool)
        feed = store.build_feed(DAY, root=self.root, now=NOW)
        by = {e["id"]: e for e in feed}
        self.assertEqual(feed[0]["id"], "b")
        self.assertGreater(by["b"]["parts"]["momentum"], by["a"]["parts"]["momentum"])
        self.assertEqual(pool[store.item_id("https://x.com/b/status/1")]["history"][-1]["views"], 100000)

    def test_archiving_a_theme_divides_its_new_events(self):
        yday = "2026-11-30"
        self._day(yday, [("first", 500000, {"theme": "maths", "kind": "breaking"})], now=NOW - timedelta(days=1))
        prof = store.create_profile("A", root=self.root)
        store.mark("feed", "first", "archive", day=yday, root=self.root, profile=prof)
        self._day(DAY, [("next", 500000, {"theme": "maths"}), ("other", 500000, {"theme": "chips"})])
        cs = {c["id"]: c for c in store.cards("feed", DAY, root=self.root, now=NOW, profile=prof)}
        self.assertLess(cs["next"]["score"], cs["other"]["score"])

    def test_saves_teach_the_kind_of_story_a_reader_likes(self):
        yday = "2026-11-30"
        self._day(yday, [("s", 500000, {"kind": "launch"})], now=NOW - timedelta(days=1))
        prof = store.create_profile("A", root=self.root)
        store.mark("feed", "s", "save", day=yday, root=self.root, profile=prof, platforms=["x"])
        self._day(DAY, [("l", 500000, {"kind": "launch"}), ("o", 500000, {"kind": "opinion"})])
        cs = {c["id"]: c for c in store.cards("feed", DAY, root=self.root, now=NOW, profile=prof)}
        self.assertGreaterEqual(cs["l"]["score"], cs["o"]["score"])
        self.assertGreater(store._prefs(store.profile_dir(prof, self.root), self.root, CFG)["kind"]["launch"], 1)

    def test_platform_counts_and_the_bar(self):
        feed = self._day(DAY, [("a", 900000, {"fit": {"x": "n"}}), ("b", 10, {"fit": {"x": "n"}})])
        self.assertEqual(store.platform_counts(feed)["x"], {"above_bar": 1, "fit": 2})

    def test_judged_fields_are_checked(self):
        self._day(DAY, [("a", 1000, {})])
        iid = store.item_id("https://x.com/a/status/1")
        ok = {"id": "a", "headline": "h", "item_ids": [iid], "fit": {"x": "news"}, "kind": "launch",
              "audience": "2", "asks": ["why?"], "event_at": "2026-12-01", "goal": "send"}
        store.set_topics(DAY, [ok], root=self.root, partial=True)
        t = store.load_topics(DAY, root=self.root)[0]
        self.assertEqual((t["audience"], t["fit"], t["kind"]), (2, {"x": "news"}, "launch"))
        for bad in ({"kind": "gossip"}, {"audience": 5}, {"interest": 11}, {"interest": "high"}, {"fit": {"tiktok": "x"}}, {"goal": "like"},
                    {"event_at": "soon"}, {"confidence": "maybe"}):
            with self.assertRaises(ValueError):
                store.set_topics(DAY, [{**ok, **bad}], root=self.root, partial=True)


if __name__ == "__main__":
    unittest.main()
