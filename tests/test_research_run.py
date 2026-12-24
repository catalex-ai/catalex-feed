"""The /research run's record-keeping: shot modes and checks, topics, run state, follow suggestions.
Run: python3 -m unittest discover tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
from research import store  # noqa: E402

DAY = "2026-11-28"
A, B = "https://x.com/a/status/1", "https://x.com/b/status/2"


class RunStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.shots = store.day_dir(DAY, self.root) / "shots"
        for n in ("a.png", "a2.png", "f.png"):
            (self.shots / n).write_bytes(b"png")

    def tearDown(self):
        self._tmp.cleanup()

    def pool(self):
        return store.load_pool(DAY, self.root)

    def test_discovery_keeps_no_shot_and_lead_replaces_it(self):
        store.add_items(DAY, [{"url": A, "platform": "x", "text": "post", "shot": "a.png", "crop": "fallback"}],
                        root=self.root, mode="discovery")
        it = self.pool()[store.item_id(A)]
        self.assertEqual((it["shot"], it["crop"]), (None, None))
        self.assertEqual(store.add_items(DAY, [{"url": B, "text": "", "shot": "a.png"}], root=self.root, mode="discovery"), 0)
        store.add_items(DAY, [{"url": A, "platform": "x", "shot": "a.png", "crop": "fallback"}], root=self.root, mode="lead")
        store.check_shot(DAY, store.item_id(A), True, root=self.root)
        self.assertEqual(self.pool()[store.item_id(A)]["shot_check"], "ok")
        # a plain add never replaces a shot; a lead recapture does, and its new shot needs a new check
        store.add_items(DAY, [{"url": A, "shot": "a2.png"}], root=self.root)
        self.assertEqual(self.pool()[store.item_id(A)]["shot"], "a.png")
        store.add_items(DAY, [{"url": A, "shot": "a2.png"}], root=self.root, mode="lead")
        it = self.pool()[store.item_id(A)]
        self.assertEqual((it["shot"], it["crop"], it["shot_check"]), ("a2.png", None, None))

    def test_bad_check_clears_the_shot(self):
        store.add_items(DAY, [{"url": A, "platform": "x", "shot": "a.png"}], root=self.root, mode="lead")
        store.check_shot(DAY, store.item_id(A), False, root=self.root)
        it = self.pool()[store.item_id(A)]
        self.assertEqual((it["shot"], it["shot_check"]), (None, "bad"))
        with self.assertRaises(KeyError):
            store.check_shot(DAY, "nope", True, root=self.root)
        with self.assertRaises(ValueError):
            store.check_shot(DAY, store.item_id(A), True, root=self.root)   # nothing left to pass

    def test_unchecked_view(self):
        store.add_items(DAY, [{"url": A, "shot": "a.png"}, {"url": B, "shot": "missing.png"}], root=self.root)
        self.assertEqual([i["url"] for i in store.pool_view(DAY, self.root, unchecked=True)], [A])
        store.check_shot(DAY, store.item_id(A), True, root=self.root)
        self.assertEqual(store.pool_view(DAY, self.root, unchecked=True), [])

    def test_set_topics_tags_items_and_keeps_research(self):
        store.add_items(DAY, [{"url": A, "platform": "x"}, {"url": B, "platform": "reddit"}], root=self.root)
        a, b = store.item_id(A), store.item_id(B)
        r = store.set_topics(DAY, [{"id": "one", "headline": "One", "item_ids": [a, b, "ghost"]},
                                   {"id": "empty", "headline": "E", "item_ids": ["ghost"]}], root=self.root)
        self.assertEqual(r, {"topics": 1, "dropped": ["empty"]})
        t = store.load_topics(DAY, self.root)[0]
        self.assertEqual((t["item_ids"], t["lead_id"], t["gaps"], t["status"]), ([a, b], a, [], "open"))
        self.assertEqual(self.pool()[b]["topics"], ["one"])
        store.set_research(DAY, "one", "the back", root=self.root)
        # a full map that leaves out a researched topic keeps it; one that lists it keeps its back
        store.set_topics(DAY, [{"id": "two", "headline": "Two", "item_ids": [b]}], root=self.root)
        self.assertEqual({t["id"]: t["research_md"] for t in store.load_topics(DAY, self.root)},
                         {"two": None, "one": "the back"})
        store.set_topics(DAY, [{"id": "one", "headline": "One, renamed", "item_ids": [a], "gaps": ["source"]}],
                         root=self.root, partial=True)
        got = {t["id"]: t for t in store.load_topics(DAY, self.root)}
        self.assertEqual(set(got), {"one", "two"})
        self.assertEqual((got["one"]["headline"], got["one"]["research_md"], got["one"]["gaps"]),
                         ("One, renamed", "the back", ["source"]))
        self.assertEqual(self.pool()[b]["topics"], ["two"])      # the map took b out of "one"
        for bad in ([{"id": "Bad Id", "headline": "x", "item_ids": [a]}], [{"id": "x", "item_ids": [a]}],
                    [{"id": "x", "headline": "x", "item_ids": [a]}] * 2, {"id": "x"}):
            with self.assertRaises(ValueError, msg=str(bad)):
                store.set_topics(DAY, bad, root=self.root)

    def test_topic_view_lists_every_item_of_the_topic(self):
        store.add_items(DAY, [{"url": B}], root=self.root)
        store.set_topics(DAY, [{"id": "one", "headline": "One", "item_ids": [store.item_id(B)]}], root=self.root)
        store.add_items(DAY, [{"url": A, "topics": ["one"]}], root=self.root)    # tagged after the map
        self.assertEqual([i["url"] for i in store.pool_view(DAY, self.root, topic="one")], [B, A])
        brief = store.pool_view(DAY, self.root, topic="one", brief=True)[0]
        self.assertNotIn("links", brief)
        self.assertEqual(brief["text"], "")

    def test_absorb_adds_tagged_items_to_their_topic(self):
        store.add_items(DAY, [{"url": A}], root=self.root)
        store.set_topics(DAY, [{"id": "one", "headline": "One", "item_ids": [store.item_id(A)]}], root=self.root)
        store.add_items(DAY, [{"url": B, "topics": ["one", "unknown"]}], root=self.root)
        self.assertEqual(store.absorb_tags(DAY, self.root), 1)
        self.assertEqual(store.load_topics(DAY, self.root)[0]["item_ids"], [store.item_id(A), store.item_id(B)])
        self.assertEqual(store.absorb_tags(DAY, self.root), 0)
        self.assertTrue(all("shot_path" not in i for i in store.pool_view(DAY, self.root)))
        store.add_items(DAY, [{"url": A, "shot": "a.png"}], root=self.root, mode="lead")
        self.assertEqual(store.pool_view(DAY, self.root, unchecked=True, brief=True)[0]["shot_path"], str(self.shots / "a.png"))

    def test_run_state_keeps_capture_loads(self):
        path = store.day_dir(DAY, self.root) / "run.json"
        path.write_text(json.dumps({"loads": {"linkedin": 3}}))
        store.run_state(DAY, self.root, started="t", round=0, limits={"rounds": 1, "hours": 0.5, "topic_agents": 2})
        j = store.run_state(DAY, self.root, round=1, limits={"rounds": None}, note="x busy")
        self.assertEqual(j["loads"], {"linkedin": 3})
        self.assertEqual((j["round"], j["limits"]["rounds"], j["notes"][0]["text"]), (1, 1, "x busy"))

    def test_add_follows_skips_known_and_shotless(self):
        store._write_json(self.root / "research" / "follows.json", [
            {"id": "old", "platform": "x", "handle": "@Known", "url": "https://x.com/known", "status": "skip", "day": DAY}])
        r = store.add_follows([
            {"platform": "x", "handle": "@known", "url": "https://x.com/someone-else", "shot": "f.png"},
            {"platform": "x", "handle": "@n", "url": "https://x.com/known/", "shot": "f.png"},
            {"platform": "x", "handle": "@new", "name": "New", "url": "https://x.com/new", "shot": "shots/f.png",
             "status": "followed", "why": "w"},
            {"platform": "x", "handle": "@noshot", "url": "https://x.com/noshot", "shot": "none.png"},
            {"platform": "x", "handle": "@bad", "url": "javascript:alert(1)", "shot": "f.png"},
            {"platform": "x", "handle": "@new", "url": "https://x.com/new2", "shot": "f.png"}], root=self.root, day=DAY)
        self.assertEqual(len(r["added"]), 1)
        self.assertEqual(len(r["skipped"]), 5)
        fol = {e["handle"]: e for e in store._read_json(self.root / "research" / "follows.json", [])}
        self.assertEqual((fol["@new"]["status"], fol["@new"]["shot"], fol["@new"]["day"]), ("new", "f.png", DAY))
        p = store.create_profile("A", root=self.root)
        self.assertEqual([c["headline"] for c in store.cards("follow", None, root=self.root, profile=p)], ["New"])


    def test_days_must_be_dates(self):
        for bad in ("../../..", "2026-11-28/../../x", "2026-1-1", "x/.."):
            with self.assertRaises(ValueError, msg=bad):
                store.day_dir(bad, self.root)
        for bad in ("", None, 20261128):
            with self.assertRaises(ValueError, msg=bad):
                store.check_day(bad)
        r = store.add_follows([{"platform": "x", "url": "https://x.com/n", "shot": "f.png", "day": "../.."}],
                              root=self.root)
        self.assertEqual((r["added"], r["skipped"]), ([], ["entry 1 (day is not YYYY-MM-DD)"]))
        self.assertFalse((self.root / "research" / "shots").exists())

    def test_topic_and_follow_keys_are_allow_listed(self):
        store.add_items(DAY, [{"url": A}], root=self.root)
        store.set_topics(DAY, [{"id": "one", "headline": "One", "item_ids": [store.item_id(A)],
                                "research_md": "forged", "research_history": ["x"], "prev_score": 99, "extra": 1}],
                         root=self.root)
        t = store.load_topics(DAY, self.root)[0]
        self.assertEqual(t["research_md"], None)
        for k in ("research_history", "prev_score", "extra"):
            self.assertNotIn(k, t)
        store.set_research(DAY, "one", "real", root=self.root)
        store.set_topics(DAY, [{"id": "one", "headline": "One", "item_ids": [store.item_id(A)], "research_md": None}],
                         root=self.root)
        self.assertEqual(store.load_topics(DAY, self.root)[0]["research_md"], "real")
        store.add_follows([{"id": "forged", "platform": "x", "url": "https://x.com/n", "shot": "f.png", "day": DAY,
                            "status": "followed", "rank": 1, "evil": "x"}], root=self.root)
        e = store._read_json(self.root / "research" / "follows.json", [])[0]
        self.assertEqual(e["id"], store.item_id("https://x.com/n"))
        self.assertEqual(e["status"], "new")
        self.assertEqual(set(e) - set(store.FOLLOW_KEYS), {"id", "status"})


class RunCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (store.day_dir(DAY, self.root) / "shots" / "a.png").write_bytes(b"png")

    def tearDown(self):
        self._tmp.cleanup()

    def feed(self, *args, stdin=""):
        env = {**os.environ, "FEED_DATA": str(self.root)}
        return subprocess.run([str(REPO / "feed"), "research", *args, "--day", DAY], input=stdin, env=env,
                              capture_output=True, text=True, timeout=60)

    def test_capture_lines_pipe_into_add_and_topics(self):
        lines = "\n".join(json.dumps({"url": u, "platform": "x", "text": "t", "shot": "a.png"}) for u in (A, B))
        r = self.feed("add", "--discovery", "-", stdin=lines)
        self.assertEqual(r.stdout.strip(), "2 new items", r.stderr)
        r = self.feed("add", "--lead", "--topics", "one, two", "-", stdin=json.dumps({"url": A, "platform": "x", "shot": "a.png"}))
        self.assertEqual(r.stdout.strip(), "0 new items", r.stderr)
        self.assertEqual(store.load_pool(DAY, self.root)[store.item_id(A)]["topics"], ["one", "two"])
        r = self.feed("topics", "--set", "-", stdin=json.dumps([{"id": "one", "headline": "One",
                                                                 "item_ids": [store.item_id(A), store.item_id(B)]}]))
        self.assertEqual(r.stdout.strip(), "1 topics", r.stderr)
        self.assertEqual([json.loads(x)["url"] for x in self.feed("pool", "--unchecked").stdout.splitlines()], [A])
        self.assertEqual(self.feed("check", store.item_id(A), "--ok").returncode, 0)
        self.assertEqual(self.feed("feed").returncode, 0)
        out = self.feed("status").stdout
        self.assertIn("1 checked ok", out)
        self.assertIn("cards: 1 with a shot, 1 of them led by a checked shot", out)
        t = json.loads(self.feed("topics").stdout.splitlines()[0])
        self.assertEqual((t["items"], t["rank"]), (2, 1))
        self.assertNotEqual(self.feed("add", "-", stdin='[{"title": "no url"}]').returncode, 0)

    def test_records_instead_of_json(self):
        self.feed("add", "-", stdin="\n".join(json.dumps({"url": u, "platform": "x"}) for u in (A, B)))
        a, b = store.item_id(A), store.item_id(B)
        recs = (f"id: one\nheadline: Users say \"hi\": it's big\nitems: {a}, {b}\nlead: {b}\ngap: primary source\n"
                f"gap: X reaction\n\nid: two\nheadline: Two\nitems: {a}\ngap: none\n")
        r = self.feed("topics", "--set", "-", stdin=recs)
        self.assertEqual(r.stdout.strip(), "2 topics", r.stderr)
        got = {t["id"]: t for t in store.load_topics(DAY, self.root)}
        self.assertEqual((got["one"]["headline"], got["one"]["item_ids"], got["one"]["lead_id"], got["one"]["gaps"]),
                         ('Users say "hi": it\'s big', [a, b], b, ["primary source", "X reaction"]))
        self.assertEqual(got["two"]["gaps"], [])
        r = self.feed("follows", "--add", "-", stdin="platform: x\nhandle: @n\nname: N\nurl: https://x.com/n\n"
                                                     "followers: 1.9M\nwhy: Posts the launches first.\nshot: a.png\n")
        self.assertIn("1 follow suggestions added", r.stdout, r.stderr)
        self.assertEqual(store._read_json(self.root / "research" / "follows.json", [])[0]["followers"], 1900000)
        self.assertNotEqual(self.feed("topics", "--set", "-", stdin="no colon here").returncode, 0)

    def test_input_is_stdin_or_a_file_in_the_day(self):
        secret = self.root / "secret.json"
        secret.write_text("TOKEN-abc123 not json")
        for args in (("add", str(secret)), ("topics", "--set", str(secret)), ("follows", "--add", str(secret)),
                     ("add", "/etc/passwd"), ("add", str(store.day_dir(DAY, self.root) / ".." / ".." / ".." / "secret.json")),
                     ("add-raw", str(secret))):
            r = self.feed(*args)
            self.assertNotEqual(r.returncode, 0, args)
            self.assertNotIn("TOKEN", r.stdout + r.stderr)
            self.assertIn("research/days/2026-11-28/", r.stderr)
        inside = store.day_dir(DAY, self.root) / "in.jsonl"
        inside.write_text(json.dumps({"url": A, "text": "t"}))
        self.assertEqual(self.feed("add", str(inside)).stdout.strip(), "1 new items")
        r = self.feed("add", "-", stdin='{"url": "https://x.com/q"}\nTOKEN-abc123')
        self.assertEqual((r.returncode, r.stderr.strip()), (1, "line 2 isn't JSON"))
        r = self.feed("topics", "--set", "-", stdin="id: a\nTOKEN-abc123")
        self.assertEqual(r.stderr.strip(), "line 2 isn't `key: value`")
        r = self.feed("add", "-", stdin="url: https://x.com/q")      # records only for topics --set, follows --add
        self.assertNotEqual(r.returncode, 0)
        r = subprocess.run([str(REPO / "feed"), "research", "run", "--day", "../../.."], capture_output=True, text=True,
                           env={**os.environ, "FEED_DATA": str(self.root)})
        self.assertEqual((r.returncode, r.stderr.strip()), (1, "--day is YYYY-MM-DD"))
        self.assertFalse((self.root.parent / "run.json").exists())

    def test_bad_counts_keep_the_batch(self):
        recs = "platform: x\nhandle: @a\nurl: https://x.com/a\nfollowers: 1.2.3K\nshot: a.png\n"
        r = self.feed("follows", "--add", "-", stdin=recs)
        self.assertIn("1 follow suggestions added", r.stdout, r.stderr)
        self.assertEqual(store._read_json(self.root / "research" / "follows.json", [])[0]["followers"], "1.2.3K")

    def test_show_and_run_state(self):
        r = self.feed("add", "--discovery", "--show", "-", stdin=json.dumps({"url": A, "platform": "x", "views": 5, "text": "t" * 500}))
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "1 new items")
        shown = json.loads(lines[1])
        self.assertEqual((shown["url"], shown["views"], len(shown["text"])), (A, 5, 160))
        j = json.loads(self.feed("run", "--start", "--rounds", "1", "--hours", "0.5").stdout)
        self.assertEqual((j["round"], j["limits"]), (0, {"rounds": 1, "min_rounds": 1, "hours": 0.5, "topic_agents": 6}))
        self.assertIn("elapsed_hours", j)
        j = json.loads(self.feed("run", "--round", "1", "--note", "x busy").stdout)
        self.assertEqual((j["round"], j["notes"][0]["text"], j["limits"]["rounds"]), (1, "x busy", 1))


if __name__ == "__main__":
    unittest.main()
