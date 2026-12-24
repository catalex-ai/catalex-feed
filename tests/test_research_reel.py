"""Reel transcripts with fake tools. Run: python3 -m unittest discover tests"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
from research import reel, store  # noqa: E402

DAY = "2026-11-28"
URL = "https://www.instagram.com/someone/reel/ABC123/"


class FakeTools:
    """Stands in for yt-dlp, ffmpeg, mlx_whisper and node: makes the files each would make."""

    def __init__(self, ytdlp_ok=True, video_src="https://cdn.example/v.mp4", plain_ok=None):
        self.calls, self.ytdlp_ok, self.video_src = [], ytdlp_ok, video_src
        self.plain_ok = ytdlp_ok if plain_ok is None else plain_ok

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        name = Path(cmd[0]).name
        out = ""
        rc = 0
        if name == "yt-dlp":
            ok = self.ytdlp_ok if "--cookies-from-browser" in cmd else self.plain_ok
            if ok:
                Path(cmd[cmd.index("-o") + 1]).write_bytes(b"mp4")
            else:
                rc = 1
        elif name == "curl":
            Path(cmd[cmd.index("-o") + 1]).write_bytes(b"mp4")
        elif name == "node":
            out = json.dumps({"url": URL, "video_src": self.video_src}) + "\n"
        elif name == "ffmpeg":
            target = cmd[-1]
            if target.endswith(".wav"):
                Path(target).write_bytes(b"wav")
            else:
                for n in range(1, 4):
                    Path(target.replace("%d", str(n))).write_bytes(b"jpg")
        elif name == "mlx_whisper":
            d = Path(cmd[cmd.index("--output-dir") + 1])
            (d / (cmd[cmd.index("--output-name") + 1] + ".txt")).write_text(" hello from the reel \n")
        return type("R", (), {"returncode": rc, "stdout": out, "stderr": ""})()


class ReelTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cfg = self.root / "cfg"
        os.environ["FEED_CONFIG_DIR"] = str(self.cfg)
        store.add_items(DAY, [{"url": URL, "platform": "instagram", "kind": "reel"}], root=self.root)
        self.iid = store.item_id(URL)

    def tearDown(self):
        os.environ.pop("FEED_CONFIG_DIR", None)
        self._tmp.cleanup()

    def test_transcribe_writes_transcript_keeps_frames_drops_video(self):
        tools = FakeTools()
        out = reel.transcribe(DAY, self.iid, URL, root=self.root, run=tools)
        self.assertEqual(out["transcript"], "hello from the reel")
        reels = store.day_dir(DAY, self.root) / "reels"
        self.assertEqual([Path(f).name for f in out["frames"]],
                         [f"{self.iid}-f{n}.jpg" for n in range(1, 4)])
        self.assertTrue(all(Path(f).is_file() for f in out["frames"]))
        self.assertEqual(sorted(p.suffix for p in reels.iterdir()), [".jpg"] * 3)
        self.assertEqual(store.load_pool(DAY, self.root)[self.iid]["transcript"], "hello from the reel")
        self.assertNotIn("--cookies-from-browser", tools.calls[0])  # public reels need no cookies
        wh = next(c for c in tools.calls if Path(c[0]).name == "mlx_whisper")
        self.assertEqual(wh[wh.index("--model") + 1], "mlx-community/whisper-large-v3-turbo")
        ff = [c for c in tools.calls if Path(c[0]).name == "ffmpeg"]
        self.assertIn("16000", ff[0])
        self.assertIn("fps=1/4", ff[1])
        self.assertEqual(ff[1][ff[1].index("-frames:v") + 1], "6")
        self.assertFalse((self.cfg / "locks" / "instagram.lock").exists())

    def test_signed_in_cookies_when_plain_download_fails(self):
        tools = FakeTools(plain_ok=False)
        reel.transcribe(DAY, self.iid, URL, root=self.root, run=tools)
        yt = tools.calls[1]
        self.assertEqual(yt[yt.index("--cookies-from-browser") + 1],
                         f"chrome:{self.cfg / 'research-browser-instagram'}")
        self.assertFalse((self.cfg / "locks" / "instagram.lock").exists())

    def test_unattended_skips_keychain_cookies(self):
        os.environ["FEED_UNATTENDED"] = "1"
        try:
            tools = FakeTools(ytdlp_ok=False)
            reel.transcribe(DAY, self.iid, URL, root=self.root, run=tools)
        finally:
            os.environ.pop("FEED_UNATTENDED")
        self.assertFalse(any("--cookies-from-browser" in c for c in tools.calls))

    def test_falls_back_to_captured_video_src(self):
        tools = FakeTools(ytdlp_ok=False)
        out = reel.transcribe(DAY, self.iid, URL, root=self.root, run=tools)
        self.assertEqual(out["transcript"], "hello from the reel")
        names = [Path(c[0]).name for c in tools.calls]
        self.assertLess(names.index("node"), names.index("curl"))
        curl = tools.calls[names.index("curl")]
        self.assertIn("https://cdn.example/v.mp4", curl)

    def test_no_video_anywhere_raises_and_leaves_nothing(self):
        tools = FakeTools(ytdlp_ok=False, video_src="blob:https://www.instagram.com/x")
        with self.assertRaises(RuntimeError):
            reel.transcribe(DAY, self.iid, URL, root=self.root, run=tools)
        self.assertEqual(list((store.day_dir(DAY, self.root) / "reels").iterdir()), [])
        self.assertNotIn("curl", [Path(c[0]).name for c in tools.calls])

    def test_busy_instagram_lock_raises(self):
        lock = self.cfg / "locks" / "instagram.lock"
        lock.mkdir(parents=True)
        (lock / "pid").write_text(str(os.getpid()))
        with self.assertRaises(reel.Busy):
            reel.transcribe(DAY, self.iid, URL, root=self.root, run=FakeTools(plain_ok=False), wait=0)
        self.assertTrue((lock / "pid").exists())

    def test_stale_lock_is_taken(self):
        lock = self.cfg / "locks" / "instagram.lock"
        lock.mkdir(parents=True)
        (lock / "pid").write_text("999999")
        out = reel.transcribe(DAY, self.iid, URL, root=self.root, run=FakeTools(plain_ok=False), wait=0)
        self.assertEqual(out["transcript"], "hello from the reel")
        self.assertFalse(lock.exists())


if __name__ == "__main__":
    unittest.main()
