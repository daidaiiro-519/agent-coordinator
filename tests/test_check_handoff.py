import json
import subprocess
import sys
import unittest

import test_check_claims as base

PLUGIN = base.PLUGIN
HOOK, COLLECT = PLUGIN / "hooks/check_handoff.py", PLUGIN / "hooks/collect_export.py"
sys.path.insert(0, str(PLUGIN / "hooks"))
import check_handoff  # noqa: E402


class Handoff(unittest.TestCase):
    setUp, machine, cli, hook = base.Claims.setUp, base.Claims.machine, base.Claims.cli, base.Claims.hook

    def start(self, instructions="利用手順を更新する", env=None):
        out = self.hook(env or self.b, "PreToolUse", hook=HOOK, tool_name="mcp__hearthbot__start_remote_control", tool_input={"instructions": instructions})
        return out and (out["permissionDecision"], out["permissionDecisionReason"])

    def test_claude_picks_the_remarks_that_apply(self):
        self.assertIsNone(self.start())  # 渡す物が無ければ、止めない
        self.cli(self.a, "remark", "すべての文章", "「決まり」は\n「ルール」と書いて")
        self.cli(self.a, "remark", "画面の色", "背景は白にして")
        decision, text = self.start()
        self.assertEqual(decision, "deny")
        self.assertIn("適用範囲「すべての文章」：「決まり」は 「ルール」と書いて", text)
        self.assertIn("適用範囲「画面の色」：背景は白にして", text)
        self.assertNotIn(check_handoff.OVERLAP, text)
        self.assertIsNone(self.start())  # 当てはまる指摘が無いと判断した依頼は、もう止めない
        self.assertIsNone(self.start("更新する。「決まり」は 「ルール」と書いて", env=self.c))  # 先に選んで入れた依頼

    def test_the_work_of_other_threads_is_always_handed_over(self):
        self.cli(self.a, "remark", "すべての文章", "指摘")
        self.cli(self.a, "claim", "検索画面", "ボタンの変更")
        text = self.start()[1]
        self.assertIn("対象「検索画面」、内容「ボタンの変更」", text)
        self.assertIn(check_handoff.OVERLAP, text)
        again = self.start("利用手順を更新する。指摘")[1]  # 担当が足りなければ、また止める。指摘は繰り返さない
        self.assertIn("検索画面", again)
        self.assertNotIn(check_handoff.REMARKS, again)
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

    def test_the_text_fits_what_a_hook_can_return(self):
        for n in range(12):
            self.cli(self.a, "remark", f"範囲{n}", f"{n}" + "あ" * 900)
        text = self.start()[1]
        self.assertLess(len(text), 10000)
        self.assertIn("範囲11", text)

    def test_a_remark_on_the_pc_reaches_the_cloud(self):
        pc = {k: v for k, v in self.machine("pc").items() if k not in ("CLAUDE_CODE_REMOTE", "CLAUDE_CODE_REMOTE_SESSION_ID", "CLAUDE_CODE_PROJECTS_SESSION")}
        self.hook(pc, "UserPromptSubmit", hook=base.RECORD, prompt=base.ASK.format("cmsg_pc"))
        self.cli(pc, "remark", "日付", "日付は西暦で書いて")
        self.assertNotIn("西暦", self.cli(self.b, "remarks"))
        sent = self.cli(pc, "export", "chan_1")
        subprocess.run([sys.executable, str(COLLECT)], input=json.dumps({"tool_response": sent}), env=self.b, capture_output=True, text=True, encoding="utf-8", check=True)
        self.assertIn("日付は西暦で書いて", self.cli(self.b, "remarks"))
        self.assertIn("日付は西暦で書いて", self.start()[1])


if __name__ == "__main__":
    unittest.main()
