import json
import os
import subprocess
import sys
import unittest
from unittest import mock

os.environ["AGENT_COORDINATOR_LIBRARY"] = ""  # 本物のライブラリに、試験の行を足さない

import test_check_claims as base
from test_check_claims import PLUGIN, events


class Stops(unittest.TestCase):
    """操作を止める hook を実際に動かし、止めたことのログを、別のスレッドから読む。"""

    setUp, machine, cli = base.Claims.setUp, base.Claims.machine, base.Claims.cli

    def hook(self, name, tool, given, env=None):
        env = env or self.a
        data = {"hook_event_name": "PreToolUse", "cwd": str(self.root), "session_id": env["CLAUDE_CODE_REMOTE_SESSION_ID"], "tool_name": tool, "tool_input": given}
        r = subprocess.run([sys.executable, str(PLUGIN / f"hooks/{name}.py")], input=json.dumps(data), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return '"deny"' in r.stdout

    def stops(self):
        with mock.patch.dict(os.environ, self.b, clear=True):
            return [(r["name"], r["tool"], json.loads(r["summary"])) for r in events.find(events.db_path(), kind="hook_stop")[0]]

    def test_what_was_stopped_can_be_read_from_another_thread(self):
        self.assertTrue(self.hook("check_claims", "Bash", {"command": "git commit -m 検索の改善"}))
        self.assertEqual(self.stops(), [("cse_a", "check_claims", {"operation": "Bash", "text": "git commit -m 検索の改善"})])
        self.assertIn("検索の改善", self.cli(self.b, "events", "--kind", "hook_stop"))

    def test_an_operation_that_was_not_stopped_is_not_saved(self):
        self.assertFalse(self.hook("check_handoff", "mcp__hearthbot__start_remote_control", {"instructions": "更新"}))
        self.assertEqual(self.stops(), [])

    def test_the_text_of_files_and_pages_is_not_saved(self):
        cases = [("Write", {"file_path": "/work/a.md", "content": "SECRET"}, "/work/a.md"),
                 ("mcp__x__publish_version", {"title": "検索", "content": "SECRET"}, "title：検索"),
                 ("Bash", {"command": "cat > a.txt <<'EOF'\nSECRET\nEOF\ngit commit -m 追加"}, "cat > a.txt <<'EOF'\n（本文）\nEOF\ngit commit -m 追加")]
        for n, (tool, given, text) in enumerate(cases):
            self.assertTrue(self.hook("check_claims", tool, given, env=self.machine(f"cse_{n}")), tool)
            saved = self.stops()[-1][2]["text"]
            self.assertEqual(saved.replace(" ", "").replace("\n", ""), text.replace(" ", "").replace("\n", ""))


if __name__ == "__main__":
    unittest.main()
