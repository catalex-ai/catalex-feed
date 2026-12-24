"""The CLI and the split between this repo and the data folder. Run: python3 -m unittest discover tests"""
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import feed_server  # noqa: E402
from research import store  # noqa: E402


class CliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.data = self.base / "data"
        self.bin = self.base / "bin"
        self.bin.mkdir()

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.data), *args], capture_output=True, text=True)

    def feed(self, *args):
        env = {**os.environ, "FEED_DATA": str(self.data), "PATH": f"{self.bin}:{os.environ['PATH']}",
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        return subprocess.run([str(REPO / "feed"), *args], capture_output=True, text=True, env=env)

    def fake_gh(self, visibility):
        (self.bin / "gh").write_text(f"#!/bin/sh\necho {visibility}\n")
        (self.bin / "gh").chmod(0o755)

    def test_init_makes_the_data_folder_and_keeps_edits(self):
        self.assertEqual(self.feed("init").returncode, 0)
        self.assertEqual((self.data / "credentials").stat().st_mode & 0o777, 0o700)
        (self.data / "voice.md").write_text("mine")
        self.assertEqual(self.feed("init").returncode, 0)
        self.assertEqual((self.data / "voice.md").read_text(), "mine")
        (self.data / "credentials" / "research-browser").mkdir()
        (self.data / "credentials" / "research-browser" / "Cookies").write_text("secret")
        self.git("add", "-A")
        self.assertNotIn("research-browser", self.git("diff", "--cached", "--name-only").stdout)

    def test_sync_refuses_a_repo_that_is_not_private(self):
        self.feed("init")
        self.git("remote", "add", "origin", "https://github.com/someone/feed-data.git")
        for seen in ("PUBLIC", "INTERNAL", ""):
            self.fake_gh(seen)
            r = self.feed("sync")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Not pushing", r.stderr)
        self.assertNotEqual(self.git("rev-parse", "HEAD").returncode, 0)      # nothing was committed either

    def test_sync_pushes_and_merges(self):
        self.feed("init")
        remote = self.base / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
        self.git("remote", "add", "origin", str(remote))
        self.assertEqual(self.feed("sync").returncode, 0)
        (self.data / "voice.md").write_text("mine")
        r = self.feed("sync")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "Synced."), r.stderr)
        log = subprocess.run(["git", "-C", str(remote), "log", "--oneline", "main"], capture_output=True, text=True).stdout
        self.assertEqual(len(log.splitlines()), 2)

    def test_own_voice_and_skills_reach_the_writer(self):
        topic = {"headline": "H", "research_md": None}
        p = feed_server.create_prompt(topic, [], None, "x", root=self.data)
        self.assertIn("Read .claude/skills/feed-post-writer/SKILL.md first", p)
        mine = self.data / "skills" / "feed-post-writer"
        mine.mkdir(parents=True)
        (mine / "SKILL.md").write_text("x")
        (self.data / "voice.md").write_text("I never say synergy")
        p = feed_server.create_prompt(topic, [], None, "x", root=self.data)
        self.assertIn(f"Read {mine / 'SKILL.md'} first", p)
        self.assertIn("I never say synergy", p)
        argv = feed_server.claude(p, "opus", ["Read"], ["Read"], data=self.data)
        self.assertEqual(argv[argv.index("--add-dir") + 1], str(self.data / "skills"))

    def test_a_port_in_use_is_explained(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            port = taken.getsockname()[1]
            r = self.feed("serve", "--host", "127.0.0.1", "--port", str(port))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(f"Port {port} is already in use", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def fake(self, name, body):
        (self.bin / name).write_text(f"#!/bin/sh\n{body}\n")
        (self.bin / name).chmod(0o755)

    def test_doctor_catches_an_old_node_and_a_signed_out_claude(self):
        self.feed("init")
        self.fake("node", "echo v18.1.0")
        self.fake("claude", """echo '{"loggedIn": false}'; exit 1""")
        r = self.feed("doctor")
        self.assertEqual(r.returncode, 1)
        self.assertIn("this is Node 18", r.stdout)
        self.assertIn("FIX  claude is signed in", r.stdout)
        self.fake("node", "echo v22.0.0")
        self.fake("claude", "echo unknown command; exit 1")      # an older claude can't say: no false alarm
        r = self.feed("doctor")
        self.assertNotIn("claude is signed in", r.stdout)
        self.assertIn("ok   node 20", r.stdout)

    def test_every_skill_and_doc_a_prompt_names_exists(self):
        text = "".join(f.read_text() for f in [REPO / "scripts" / "feed_server.py", *(REPO / ".claude" / "agents").glob("*.md"),
                                               REPO / ".claude/skills/research/SKILL.md"])
        for ref in set(re.findall(r"(?:\.claude/(?:skills|agents)|docs)/[\w./-]+\.md", text)):
            self.assertTrue((REPO / ref).is_file(), ref)


if __name__ == "__main__":
    unittest.main()
