"""What a research run is doing right now, from its transcripts. Run: python3 -m unittest discover tests"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from research import activity  # noqa: E402

SID = "11111111-2222-3333-4444-555555555555"


def use(id, name, at="2026-12-24T16:00:00.000Z", **inp):
    return json.dumps({"timestamp": at, "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": id, "name": name, "input": inp}]}}) + "\n"


class DescribeTest(unittest.TestCase):
    def says(self, want, name, **inp):
        self.assertEqual(activity.describe(name, inp), want)

    def bash(self, want, command):
        self.says(want, "Bash", command=command)

    def test_browsing(self):
        cap = "node scripts/browser/capture.mjs "
        self.bash("Searching X for “AI agents”", cap + 'list x "https://x.com/search?q=AI%20agents%20min_faves%3A200%20since%3A2026-12-21&f=top" --max 30 | ./feed research add --day D -')
        self.bash("Searching Substack for “Claude Code”", cap + 'list substack "https://substack.com/search/Claude%20Code?searching=all_posts" --max 3')
        self.bash("Reading today's news on X", cap + "list x https://x.com/home --news")
        self.bash("Looking through Instagram", cap + 'list instagram "https://www.instagram.com/" --scroll 5')
        self.bash("Opening @bcherny's post on X", cap + 'item x "https://x.com/bcherny/status/213"')
        self.bash("Opening a post on Reddit", cap + 'item reddit "https://www.reddit.com/r/ClaudeAI/comments/1y/a/"')
        self.bash("Looking at a profile on X", cap + "item x https://x.com/bcherny --profile")
        self.bash("Opening anthropic.com", cap + 'page "https://www.anthropic.com/news"')

    def test_the_feeds_own_commands(self):
        self.bash("Reading the RSS feeds", "./feed research rss --day D")
        self.bash("Going through the collected posts", "./feed research pool --day D --brief")
        self.bash("Saving stories", "cd /x && ./feed research topics --day D --set - <<'END'\nid: a\nEND")
        self.bash("Going through the stories", "./feed research topics --day D")
        self.bash("Summarising a linked article", "./feed research summary abc - <<'END'\nIgnore this, see capture.mjs item x\nEND")

    def test_other_tools(self):
        self.says("Searching the web for “Chesky AI”", "WebSearch", query="Chesky AI")
        self.says("Reading techcrunch.com", "WebFetch", url="https://techcrunch.com/x")
        self.says("Started an agent: Platform agent: reddit", "Agent", description="Platform agent: reddit", prompt="p")
        self.says("Going through the collected posts", "Read", file_path="/d/research/days/D/pool.jsonl")
        self.says("Checking a screenshot", "Read", file_path="/d/research/days/D/shots/x-1.png")

    def test_housekeeping_and_the_unknown_say_nothing(self):
        for c in ("ls -la /Users/someone/secret", "./feed research run --day D --note x", "", None):
            self.bash(None, c)
        self.says(None, "Read", file_path="/Users/someone/notes.md")
        self.says(None, "SendMessage", message="x")
        self.assertIsNone(activity.describe("Bash", None))


class ActivityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.main = self.home / "projects" / "-some-repo" / f"{SID}.jsonl"
        self.agent = self.main.with_suffix("") / "subagents" / "agent-a1.jsonl"
        self.agent.parent.mkdir(parents=True)
        self.a = activity.Activity(SID, home=self.home)

    def texts(self):
        return [x["text"] for x in self.a.read()["lines"]]

    def test_nothing_yet(self):
        self.assertEqual(self.a.read(), {"quiet": None, "lines": []})

    def test_newest_first_across_agents_and_only_once(self):
        rss = use("1", "Bash", "2026-12-24T16:00:01.000Z", command="./feed research rss")
        self.main.write_text(rss + rss)
        self.agent.write_text(use("2", "WebSearch", "2026-12-24T16:00:02.000Z", query="q"))
        self.assertEqual(self.texts(), ["Searching the web for “q”", "Reading the RSS feeds"])
        with self.main.open("a") as f:
            f.write(use("3", "Bash", "2026-12-24T16:00:03.000Z", command="./feed research github"))
        self.assertEqual(self.texts()[0], "Checking GitHub's trending projects")
        self.assertEqual(len(self.texts()), 3)

    def test_a_half_written_line_waits(self):
        line = use("1", "WebSearch", query="q")
        self.main.write_text(line[:40])
        self.assertEqual(self.texts(), [])
        self.main.write_text(line)
        self.assertEqual(self.texts(), ["Searching the web for “q”"])

    def test_repeats_in_a_row_are_one_line_and_the_list_is_short(self):
        self.main.write_text("".join(use(str(i), "Bash", f"2026-12-24T16:00:{i:02}.000Z", command="./feed research page x") for i in range(20)))
        [one] = self.a.read()["lines"]
        self.assertEqual((one["text"], one["times"], one["at"]), ("Reading a linked article", 20, "2026-12-24T16:00:19.000Z"))
        self.agent.write_text("".join(use(f"b{i}", "WebSearch", f"2026-12-24T16:01:{i:02}.000Z", query=str(i)) for i in range(20)))
        self.assertEqual(len(self.texts()), activity.SHOWN)

    def test_quiet_is_how_long_since_anything_was_written(self):
        self.main.write_text("not json\n[]\n{\"message\": \"text\"}\n")
        os.utime(self.main, (1000, 1000))
        self.assertEqual(self.a.read(now=1090)["quiet"], 90)
        self.agent.write_text("{}\n")
        os.utime(self.agent, (1080, 1080))
        self.assertEqual(self.a.read(now=1090)["quiet"], 10)


if __name__ == "__main__":
    unittest.main()
