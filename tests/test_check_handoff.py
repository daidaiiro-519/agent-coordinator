import sys
import unittest

import test_check_claims as base

PLUGIN = base.PLUGIN
HOOK = PLUGIN / "hooks/check_handoff.py"
sys.path.insert(0, str(PLUGIN / "hooks"))
import check_handoff  # noqa: E402


class Handoff(unittest.TestCase):
    setUp, machine, cli, hook = base.Claims.setUp, base.Claims.machine, base.Claims.cli, base.Claims.hook

    def start(self, instructions="利用手順を更新する", env=None):
        out = self.hook(env or self.b, "PreToolUse", hook=HOOK, tool_name="mcp__hearthbot__start_remote_control", tool_input={"instructions": instructions})
        return out and (out["permissionDecision"], out["permissionDecisionReason"])

    def test_the_work_of_other_threads_is_always_handed_over(self):
        self.assertIsNone(self.start())  # 渡す物が無ければ、止めない
        self.cli(self.a, "claim", "検索画面", "ボタンの変更")
        decision, text = self.start()
        self.assertEqual(decision, "deny")
        self.assertIn("対象「検索画面」、内容「ボタンの変更」", text)
        self.assertIn("担当中のスレッドに依頼を渡す", text)
        self.assertIn("検索画面", self.start("利用手順を更新する。指摘")[1])  # 担当が足りなければ、また止める
        self.assertIsNone(self.start("利用手順を更新する。担当中：検索画面"))

    def test_own_work_is_not_handed_over(self):
        self.cli(self.b, "claim", "利用手順", "更新")
        self.assertIsNone(self.start())

    def test_it_never_stops_forever(self):
        self.cli(self.a, "claim", "検索画面", "ボタンの変更")
        self.assertEqual([bool(self.start()) for _ in range(4)], [True] * check_handoff.STOP_MAX + [False])

    def test_a_failure_never_stops_the_work(self):
        self.assertIsNone(self.hook(self.b, "PreToolUse", hook=HOOK, raw="{"))
        self.cli(self.a, "claim", "検索画面", "ボタンの変更")
        broken = {**self.b, "CLAUDE_CODE_REMOTE_SESSION_ID": "x" * 300}  # 書けない名前
        self.assertIsNone(self.start(env=broken))

if __name__ == "__main__":
    unittest.main()
