import datetime as dt
import json
"""Research feed pool and cards. Run: python3 -m unittest discover tests"""
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
from research import store  # noqa: E402

DAY = "2026-11-28"
NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "config").mkdir()
        (self.root / "config" / "research-ranking.json").write_text(
            (REPO / "config" / "research-ranking.json").read_text())

    def tearDown(self):
        self._tmp.cleanup()

    def _topic(self, url="https://x.com/a/status/1", shot=True, **kw):
        item = {"url": url, "platform": "x", "kind": "post", "views": 1000,
                "posted_at": (NOW - timedelta(hours=2)).isoformat(), "shot": "shots/a.png"}
        item.update(kw)
        store.add_items(DAY, [item], root=self.root)
        iid = store.item_id(url)
        if shot:
            (store.day_dir(DAY, self.root) / "shots" / "a.png").write_bytes(b"png")
        store.save_topics(DAY, [{"id": "t1", "headline": "Head", "item_ids": [iid],
                                 "lead_id": iid, "research_md": None, "gaps": [],
                                 "status": "open"}], root=self.root)
        store.build_feed(DAY, root=self.root, now=NOW)
        return iid

    def test_item_id_ignores_tracking_params(self):
        self.assertEqual(store.item_id("https://x.com/a/status/1?s=20&t=abc"),
                         store.item_id("https://X.com/a/status/1/"))

    def test_same_url_merges(self):
        u = "https://x.com/a/status/1"
        self.assertEqual(store.add_items(DAY, [{"url": u, "views": 10, "topics": ["a"]}], root=self.root), 1)
        self.assertEqual(store.add_items(DAY, [{"url": u, "views": 50, "topics": ["b"]}], root=self.root), 0)
        pool = store.load_pool(DAY, root=self.root)
        self.assertEqual(len(pool), 1)
        item = next(iter(pool.values()))
        self.assertEqual(item["views"], 50)
        self.assertEqual(item["topics"], ["a", "b"])

    def test_trending_positions_add_up_and_new_counts_keep_the_highest(self):
        u = "https://x.com/i/trending/1"
        store.add_items(DAY, [{"url": u, "trending": ["x-news:3:2026-12-01T09"], "quotes": 5}], root=self.root)
        store.add_items(DAY, [{"url": u, "trending": ["x-news:1:2026-12-01T15"], "quotes": 2,
                               "top_reply_likes": 40, "author_views": 900}], root=self.root)
        item = next(iter(store.load_pool(DAY, root=self.root).values()))
        self.assertEqual(item["trending"], ["x-news:3:2026-12-01T09", "x-news:1:2026-12-01T15"])
        self.assertEqual((item["quotes"], item["top_reply_likes"], item["author_views"]), (5, 40, 900))

    def test_run_progress_shows_this_runs_state(self):
        store.add_items(DAY, [{"url": "https://x.com/a/status/9", "platform": "x"},
                              {"url": "https://www.reddit.com/r/a/comments/1/", "platform": "reddit"},
                              {"url": "https://x.com/a/status/10", "platform": "x"}], root=self.root)
        store.run_state(DAY, root=self.root, started="2026-12-01T09:00:00+00:00", ended="2026-11-30T20:00:00+00:00")
        p = store.day_dir(DAY, self.root) / "run.json"
        j = json.loads(p.read_text())
        j["notes"] = [{"at": "2026-12-01T08:00:00+00:00", "text": "an earlier run"},
                      {"at": "2026-12-01T09:30:00+00:00", "text": "round 0 done"},
                      {"at": "2026-12-01T10:00:00+00:00", "text": "round 1 done"}]
        j["round"], j["limits"] = 1, {"rounds": 6, "hours": 3}
        p.write_text(json.dumps(j))
        r = store.run_progress(DAY, root=self.root)
        self.assertEqual((r["posts_total"], r["posts"]), (3, {"x": 2, "reddit": 1}))
        self.assertIsNone(r["ended"])                       # the earlier run's end doesn't end this one
        self.assertEqual([n["text"] for n in r["notes"]], ["round 1 done", "round 0 done"])
        self.assertEqual((r["round"], r["limits"]["rounds"]), (1, 6))
        self.assertGreater(r["elapsed_hours"], 0)
        st = {s["key"]: s["status"] for s in r["steps"]}
        self.assertEqual((st["sweep"], st["rounds"], st["end"]), ("done", "active", "pending"))
        self.assertEqual(r["current"], "rounds")
        self.assertIn("Reading 3 posts", r["steps"][1]["detail"])       # swept, no stories saved yet
        self.assertEqual([x["status"] for x in r["steps"][3]["rounds"]][:3], ["done", "pending", "pending"])   # its notes say round 1 is done
        self.assertEqual({x["platform"]: x["posts"] for x in r["platforms"]}, {"x": 2, "reddit": 1})

    def test_cards_skip_items_without_valid_shot(self):
        self._topic(shot=False)
        self.assertEqual(store.cards("feed", DAY, root=self.root, now=NOW), [])

    def test_cards_use_next_item_with_shot(self):
        iid = self._topic()
        lead = store.item_id("https://x.com/b/status/2")
        store.add_items(DAY, [{"url": "https://x.com/b/status/2", "platform": "x", "shot": "shots/missing.png"}], root=self.root)
        store.save_topics(DAY, [{"id": "t1", "headline": "Head", "item_ids": [lead, iid],
                                 "lead_id": lead, "research_md": None, "gaps": [], "status": "open"}], root=self.root)
        store.build_feed(DAY, root=self.root, now=NOW)
        cs = store.cards("feed", DAY, root=self.root, now=NOW)
        self.assertEqual(len(cs), 1)
        self.assertEqual(cs[0]["shot_url"], f"/shots/{DAY}/a.png")

    def test_saved_card_stays_without_shots(self):
        # shots stay local (.gitignore): on another checkout, or after a shot is checked bad,
        # a saved card and its drafts must still show
        self._topic()
        a = store.create_profile("Robin", root=self.root)
        store.mark("feed", "t1", "save", ["x"], root=self.root, day=DAY, profile=a)
        store.set_draft("t1", "x", "hello", "s1", root=self.root, profile=a)
        (store.day_dir(DAY, self.root) / "shots" / "a.png").unlink()
        self.assertEqual(store.cards("feed", DAY, root=self.root, now=NOW), [])
        saved = store.cards("saved", None, root=self.root, now=NOW, profile=a)
        self.assertEqual([c["id"] for c in saved], ["t1"])
        self.assertEqual((saved[0]["shot_url"], saved[0]["drafts"]["x"]["text"]), ("", "hello"))
        self.assertEqual(saved[0]["link"], "https://x.com/a/status/1")

    def test_empty_day_gives_no_cards(self):
        self.assertEqual(store.cards("feed", "2026-01-01", root=self.root), [])

    def test_mark_save_then_followed(self):
        self._topic()
        a = store.create_profile("Robin", root=self.root)
        store.mark("feed", "t1", "save", ["x", "linkedin"], root=self.root, day=DAY, profile=a, note="for Monday")
        saved = store.cards("saved", None, root=self.root, now=NOW, profile=a)
        self.assertEqual([c["id"] for c in saved], ["t1"])
        self.assertEqual(saved[0]["platforms"], ["x", "linkedin"])
        self.assertEqual(saved[0]["note"], "for Monday")
        store.set_draft("t1", "x", "hello", "s1", root=self.root, profile=a)
        self.assertEqual(store.cards("saved", None, root=self.root, now=NOW, profile=a)[0]["drafts"]["x"]["text"], "hello")
        store.mark("feed", "t1", "unsave", None, root=self.root, profile=a)
        self.assertEqual(store.cards("saved", None, root=self.root, profile=a), [])
        d = store.day_dir(DAY, self.root)
        (d / "shots" / "f.png").write_bytes(b"png")
        store._write_json(self.root / "research" / "follows.json", [
            {"id": "f1", "platform": "x", "name": "N", "handle": "@n", "url": "https://x.com/n",
             "followers": 12500, "why": "w", "shot": "shots/f.png", "day": DAY, "status": "new"},
            {"id": "f2", "platform": "x", "name": "M", "handle": "@m", "url": "https://x.com/m",
             "followers": "1.9M (28 Nov 2026)", "why": "w", "shot": "shots/f.png", "day": DAY, "status": "new"},
            {"id": "f3", "platform": "x", "name": "O", "handle": "@o", "url": "https://x.com/o",
             "followers": "40K followers", "why": "w", "shot": "shots/f.png", "day": DAY, "status": "new"}])
        fc = store.cards("follow", None, root=self.root, profile=a)
        self.assertEqual([c["stats"] for c in fc], ["12.5K followers", "1.9M followers", "40K followers"])
        store.mark("follow", "f1", "followed", None, root=self.root, profile=a)
        self.assertEqual([c["id"] for c in store.cards("follow", None, root=self.root, profile=a)], ["f2", "f3"])
        b = store.create_profile("Sam", root=self.root)
        self.assertEqual(len(store.cards("follow", None, root=self.root, profile=b)), 3)

    def test_seen_is_per_profile(self):
        self._topic()
        a = store.create_profile("A", root=self.root)
        b = store.create_profile("B", root=self.root)
        store.mark("feed", "t1", "seen", None, root=self.root, day=DAY, profile=a)
        self.assertTrue(store.cards("feed", DAY, root=self.root, now=NOW, profile=a)[0]["seen"])
        self.assertFalse(store.cards("feed", DAY, root=self.root, now=NOW, profile=b)[0]["seen"])

    def test_profiles_isolate_saves(self):
        self._topic()
        a = store.create_profile("A", root=self.root)
        b = store.create_profile("B", root=self.root)
        store.mark("feed", "t1", "save", ["x"], root=self.root, day=DAY, profile=a)
        self.assertEqual(store.cards("saved", None, root=self.root, now=NOW, profile=b), [])
        fb = store.cards("feed", DAY, root=self.root, now=NOW, profile=b)[0]
        self.assertEqual((fb["saved_by"], fb["saved_platforms"]), (["A"], []))
        fa = store.cards("feed", DAY, root=self.root, now=NOW, profile=a)[0]
        self.assertEqual((fa["saved_by"], fa["saved_platforms"]), ([], ["x"]))

    def test_profile_slug_rejects_traversal(self):
        slug = store.create_profile("../../etc", root=self.root)
        self.assertEqual(slug, "etc")
        self.assertTrue((self.root / "research" / "profiles" / "etc" / "profile.json").is_file())
        for bad in ("../etc", "etc/..", "", None, "ETC", "a/b", ".", "nobody"):
            with self.assertRaises(ValueError, msg=bad):
                store.profile_dir(bad, root=self.root)
        with self.assertRaises(ValueError):
            store.create_profile("../..", root=self.root)

    def test_profile_slugs_unique_and_listed(self):
        a = store.create_profile("Robin T", root=self.root)
        self.assertEqual(store.create_profile("robin  t", root=self.root), a)  # same name: same reader
        b = store.create_profile("Robin-T", root=self.root)
        self.assertNotEqual(a, b)
        names = [(p["slug"], p["name"]) for p in store.list_profiles(self.root)]
        self.assertEqual(names, [("robin-t", "Robin T"), (b, "Robin-T")])
        self.assertTrue(all(p["color"].startswith("#") for p in store.list_profiles(self.root)))

    def test_first_profile_takes_old_saved_and_follow_status(self):
        self._topic()
        store._write_json(self.root / "research" / "saved.json", [
            {"id": "t1", "day": DAY, "headline": "Head", "platforms": ["x"], "saved_at": "", "drafts": {}}])
        store._write_json(self.root / "research" / "follows.json", [
            {"id": "f1", "status": "followed", "day": DAY}, {"id": "f2", "status": "new", "day": DAY}])
        a = store.create_profile("A", root=self.root)
        self.assertFalse((self.root / "research" / "saved.json").exists())
        self.assertEqual([c["id"] for c in store.cards("saved", None, root=self.root, now=NOW, profile=a)], ["t1"])
        self.assertEqual(store._read_json(store.profile_dir(a, self.root) / "follows.json", {}), {"f1": "followed"})
        b = store.create_profile("B", root=self.root)
        self.assertEqual(store._read_json(store.profile_dir(b, self.root) / "saved.json", None), [])

    def _topics(self, specs):
        """specs: [(topic id, views)]; one post per topic, all topics saved together."""
        (store.day_dir(DAY, self.root) / "shots" / "a.png").write_bytes(b"png")
        topics = []
        for tid, views in specs:
            url = f"https://x.com/{tid}/status/1"
            store.add_items(DAY, [{"url": url, "platform": "x", "views": views, "shot": "shots/a.png",
                                   "posted_at": (NOW - timedelta(hours=2)).isoformat()}], root=self.root)
            iid = store.item_id(url)
            topics.append({"id": tid, "headline": tid, "item_ids": [iid], "lead_id": iid,
                           "research_md": None, "gaps": [], "status": "open"})
        store.save_topics(DAY, topics, root=self.root)
        return [e["id"] for e in store.build_feed(DAY, root=self.root, now=NOW, limit=2)]

    def test_every_run_of_a_day_merges_into_one_feed(self):
        self.assertEqual(self._topics([("a", 100), ("b", 900)]), ["b", "a"])
        # a later run the same day: new stories rank with the earlier run's by score, none is
        # "seen before", and "a", merged away from topics.json, is kept rather than dropped
        store.run_state(DAY, root=self.root, started=(NOW + timedelta(seconds=1)).isoformat())
        feed = self._topics([("b", 900), ("c", 10**6), ("d", 300)])
        self.assertEqual(feed[:3], ["c", "b", "d"])
        self.assertIn("a", feed)
        self.assertFalse(any(e["repeat_of"] for e in json.loads((store.day_dir(DAY, self.root) / "feed.json").read_text())))

    def test_one_run_ranks_its_stories_together(self):
        store.run_state(DAY, root=self.root, started=(NOW - dt.timedelta(hours=1)).isoformat())
        self.assertEqual(self._topics([("a", 900), ("b", 100)]), ["a", "b"])
        # a second map in the same run adds a weak story: it is ranked with this run's, not on top
        self.assertEqual(self._topics([("a", 900), ("b", 100), ("c", 5)]), ["a", "b", "c"])

    def test_feed_archive_per_reader(self):
        self._topics([("a", 100), ("b", 900)])
        p, q = store.create_profile("A", root=self.root), store.create_profile("B", root=self.root)
        ids = (lambda prof, arch=False: [c["id"] for c in store.cards("feed", DAY, root=self.root, now=NOW,
                                                                        profile=prof, archived=arch)])
        store.mark("feed", "b", "archive", day=DAY, root=self.root, profile=p)
        self.assertEqual((ids(p), ids(p, True), ids(q)), (["a"], ["b"], ["b", "a"]))
        self.assertEqual([c["id"] for c in store.feed_page(0, 10, root=self.root, profile=p, now=NOW, archived=True)], ["b"])
        store.mark("feed", "b", "unarchive", day=DAY, root=self.root, profile=p)
        self.assertEqual((ids(p), ids(p, True)), (["b", "a"], []))

    def test_rising_flag(self):
        self._topic(views=1000)
        self.assertFalse(store.cards("feed", DAY, root=self.root, now=NOW)[0]["rising"])
        store.add_items(DAY, [{"url": "https://x.com/a/status/1", "views": 900000}], root=self.root)
        store.build_feed(DAY, root=self.root, now=NOW)
        self.assertTrue(store.cards("feed", DAY, root=self.root, now=NOW)[0]["rising"])
        store.build_feed(DAY, root=self.root, now=NOW)  # no change since: not rising any more
        self.assertFalse(store.cards("feed", DAY, root=self.root, now=NOW)[0]["rising"])

    def test_research_history_and_revert(self):
        self._topic()
        store.set_research(DAY, "t1", "first", root=self.root, by="A", session_id="s1")
        store.set_research(DAY, "t1", "second", root=self.root, by="B", ask="why?", session_id="s2")
        c = store.cards("feed", DAY, root=self.root, now=NOW)[0]
        self.assertEqual(c["back_md"], "second")
        self.assertEqual([(h["by"], h["ask"]) for h in c["research_history"]], [("A", None), ("B", "why?")])
        self.assertNotIn("text", c["research_history"][0])
        self.assertEqual(store.research_session(DAY, "t1", root=self.root), "s2")
        store.revert_research(DAY, "t1", 0, root=self.root, by="A")
        c = store.cards("feed", DAY, root=self.root, now=NOW)[0]
        self.assertEqual(c["back_md"], "first")
        self.assertEqual(len(c["research_history"]), 3)
        self.assertEqual(c["research_history"][2]["reverted_from"], 0)
        self.assertEqual(store.history_entry("research", 1, day=DAY, card_id="t1", root=self.root)["text"], "second")
        store.save_topics(DAY, [{"id": "t1", "headline": "Head", "item_ids": c and store.load_topics(DAY, self.root)[0]["item_ids"],
                                 "lead_id": None, "research_md": None, "gaps": [], "status": "open"}], root=self.root)
        store.build_feed(DAY, root=self.root, now=NOW)  # a refresh rewrites topics: history stays
        self.assertEqual(len(store.cards("feed", DAY, root=self.root, now=NOW)[0]["research_history"]), 3)
        with self.assertRaises(IndexError):
            store.revert_research(DAY, "t1", 9, root=self.root)

    def test_draft_history_and_revert(self):
        self._topic()
        a = store.create_profile("A", root=self.root)
        store.mark("feed", "t1", "save", ["x"], root=self.root, day=DAY, profile=a)
        store.set_draft("t1", "x", "v1", "s1", root=self.root, profile=a, style="short and funny")
        store.set_draft("t1", "x", "v2", "s2", root=self.root, profile=a, instruction="shorter")
        d = store.cards("saved", None, root=self.root, now=NOW, profile=a)[0]["drafts"]["x"]
        self.assertEqual(d["text"], "v2")
        self.assertNotIn("session_id", d)
        self.assertEqual([(h.get("style"), h.get("instruction")) for h in d["history"]],
                         [("short and funny", None), (None, "shorter")])
        self.assertEqual(store.saved_entry("t1", a, root=self.root)["drafts"]["x"]["session_id"], "s2")
        store.revert_draft("t1", "x", 0, profile=a, root=self.root)
        e = store.saved_entry("t1", a, root=self.root)["drafts"]["x"]
        self.assertEqual((e["text"], e["session_id"], e["history"][-1]["reverted_from"]), ("v1", "s1", 0))
        self.assertEqual(store.history_entry("draft", 1, card_id="t1", platform="x", profile=a, root=self.root)["text"], "v2")

    def test_card_stats_omit_null_views(self):
        self._topic(views=None, posted_at=(NOW - timedelta(hours=12)).isoformat())
        self.assertEqual(store.cards("feed", DAY, root=self.root, now=NOW)[0]["stats"], "12h")
        store.add_items(DAY, [{"url": "https://x.com/a/status/1", "views": 4100000}], root=self.root)
        self.assertEqual(store.cards("feed", DAY, root=self.root, now=NOW)[0]["stats"], "4.1M · 12h")

    def test_card_exposes_raw_views_and_age(self):
        self._topic(views=None, posted_at=(NOW - timedelta(hours=12)).isoformat())
        c = store.cards("feed", DAY, root=self.root, now=NOW)[0]
        self.assertIsNone(c["views"])
        self.assertEqual(c["age"], "12h")
        store.add_items(DAY, [{"url": "https://x.com/a/status/1", "views": 4100000}], root=self.root)
        c = store.cards("feed", DAY, root=self.root, now=NOW)[0]
        self.assertEqual((c["views"], c["views_label"], c["age"]), (4100000, "4.1M", "12h"))

    def test_platform_links_pick_top_permalink_per_platform(self):
        iid = self._topic(views=1000)
        more = [{"url": "https://x.com/b/status/2", "platform": "x", "views": 900000},
                {"url": "https://www.reddit.com/r/a/comments/1/", "platform": "reddit", "likes": 50},
                {"url": "https://www.linkedin.com/feed/#abc123", "platform": "linkedin", "likes": 9999}]
        store.add_items(DAY, more, root=self.root)
        ids = [iid] + [store.item_id(m["url"]) for m in more]
        store.save_topics(DAY, [{"id": "t1", "headline": "Head", "item_ids": ids, "lead_id": iid,
                                 "research_md": None, "gaps": [], "status": "open"}], root=self.root)
        store.build_feed(DAY, root=self.root, now=NOW)
        links = store.cards("feed", DAY, root=self.root, now=NOW)[0]["platform_links"]
        self.assertEqual(links, {"x": "https://x.com/b/status/2",
                                 "reddit": "https://www.reddit.com/r/a/comments/1/"})

    def test_unsafe_urls_give_no_link(self):
        bad = "javascript:alert(document.cookie)"
        iid = self._topic(url=bad)
        store.add_items(DAY, [{"url": "data:text/html,x", "platform": "web", "shot": "shots/a.png"}], root=self.root)
        other = store.item_id("data:text/html,x")
        store.save_topics(DAY, [{"id": "t1", "headline": "Head", "item_ids": [iid, other], "lead_id": iid,
                                 "research_md": None, "gaps": [], "status": "open"}], root=self.root)
        store.build_feed(DAY, root=self.root, now=NOW)
        c = store.cards("feed", DAY, root=self.root, now=NOW)[0]
        self.assertEqual(c["link"], "")
        self.assertEqual([r["link"] for r in c["related"]], [""])
        self.assertEqual(c["platform_links"], {})

    def test_unknown_platforms_are_dropped_on_read(self):
        bad = 'x"><img src=x onerror=alert(1)>'
        self._topic(platform=bad)
        c = store.cards("feed", DAY, root=self.root, now=NOW)[0]
        self.assertEqual((c["platforms"], c["platform_links"]), ([], {}))
        a = store.create_profile("Robin", root=self.root)
        store.mark("feed", "t1", "save", ["x", bad], root=self.root, day=DAY, profile=a)
        store.set_draft("t1", bad, "hi", "s1", root=self.root, profile=a)
        store.set_draft("t1", "linkedin", "hi", "s2", root=self.root, profile=a)
        sc = store.cards("saved", None, root=self.root, profile=a)[0]
        self.assertEqual((sc["saved_platforms"], sorted(sc["drafts"])), (["x"], ["linkedin"]))
        (store.day_dir(DAY, self.root) / "shots" / "f.png").write_bytes(b"png")
        store._write_json(self.root / "research" / "follows.json", [
            {"id": "f1", "platform": bad, "name": "N", "url": "https://x.com/n", "shot": "shots/f.png", "day": DAY}])
        self.assertEqual(store.cards("follow", None, root=self.root, profile=a)[0]["platforms"], [])

    def test_set_research_survives_rebuild(self):
        self._topic()
        store.set_research(DAY, "t1", "notes", root=self.root)
        store.build_feed(DAY, root=self.root, now=NOW)
        self.assertEqual(store.cards("feed", DAY, root=self.root, now=NOW)[0]["back_md"], "notes")

    def test_shot_url_uses_basename(self):
        self._topic()
        self.assertEqual(store.cards("feed", DAY, root=self.root, now=NOW)[0]["shot_url"],
                         f"/shots/{DAY}/a.png")
        store.add_items(DAY, [{"url": "https://x.com/c/status/3", "platform": "x", "shot": "a.png"}], root=self.root)
        self.assertTrue(store._has_shot(DAY, store.load_pool(DAY, self.root)[store.item_id("https://x.com/c/status/3")], self.root))

    def test_unsafe_shot_paths_rejected(self):
        for bad in ("/etc/passwd", "../x.png", "shots/../../x.png"):
            self.assertIsNone(store._shot_name(bad))
        self._topic(shot=True)
        (store.day_dir(DAY, self.root).parent / "x.png").write_bytes(b"png")
        store.add_items(DAY, [{"url": "https://x.com/z/status/9", "platform": "x", "shot": "../x.png"}], root=self.root)
        z = store.item_id("https://x.com/z/status/9")
        self.assertFalse(store._has_shot(DAY, store.load_pool(DAY, self.root)[z], self.root))

    def test_concurrent_set_research_both_persist(self):
        self._topic()
        iid = store.item_id("https://x.com/a/status/1")
        store.save_topics(DAY, [{"id": f"t{n}", "headline": "H", "item_ids": [iid], "lead_id": iid,
                                 "research_md": None, "gaps": [], "status": "open"} for n in range(8)], root=self.root)
        ts = [threading.Thread(target=store.set_research, args=(DAY, f"t{n}", f"m{n}", self.root)) for n in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        got = {t["id"]: t["research_md"] for t in store.load_topics(DAY, self.root)}
        self.assertEqual(got, {f"t{n}": f"m{n}" for n in range(8)})

    def test_build_feed_and_set_research_concurrent(self):
        self._topic()
        for n in range(30):
            store.set_research(DAY, "t1", "", root=self.root)
            md = f"m{n}"
            ts = [threading.Thread(target=store.set_research, args=(DAY, "t1", md, self.root))]
            ts += [threading.Thread(target=store.build_feed, args=(DAY, 30, self.root, NOW)) for _ in range(3)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            feed = store._read_json(store.day_dir(DAY, self.root) / "feed.json", [])
            self.assertEqual(feed[0]["research_md"], md)


if __name__ == "__main__":
    unittest.main()
