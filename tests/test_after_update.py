import sys
import unittest

import test_check_claims as base
from test_check_claims import ASK, PLUGIN, RECORD

sys.path.insert(0, str(PLUGIN / "scripts"))
NAME = "mcp__plugin_agent-coordinator_agent-coordinator__"
DOWN = "The plugin's server is not running on the tool container: it did not start there, or the container does not have the plugin"


class AfterUpdate(base.Claims):
    """更新の直後に、止まったサーバーの代わりに hook が同じ操作を実行する。動かし方は test_check_claims.py と同じ。"""

    def setUp(self):
        super().setUp()
        for env, thread in ((self.a, "cmsg_A"), (self.b, "cmsg_B")):
            self.hook(env, "UserPromptSubmit", hook=RECORD, prompt=ASK.format(thread))

    def failed(self, tool, given, error=DOWN, name=NAME, event="PostToolUseFailure"):
        out = self.hook(self.a, event, hook=RECORD, tool_name=name + tool, tool_input=given, error=error)
        return out and out["additionalContext"]

    def test_a_claim_is_saved_once(self):
        given = {"target": "検索画面", "work": "並べ替え"}
        self.assertIn("もう一度呼ばずに", self.failed("claim", given))
        self.failed("claim", given)
        self.assertEqual(self.cli(self.b, "claims").count("検索画面"), 1)

    def test_the_work_of_other_threads_is_listed(self):
        self.cli(self.b, "claim", "一覧画面", "変更")
        self.assertIn("一覧画面", self.failed("claims", {}))

    def test_wrong_arguments_are_told_and_nothing_is_saved(self):
        text = self.failed("claim", {"target": "検索画面"})
        self.assertIn("失敗した", text)
        self.assertIn("target と work を渡す", text)
        self.assertNotIn("検索画面", self.cli(self.b, "claims"))

    def test_a_merge_is_never_run(self):
        text = self.failed("merge", {"name": "search", "approved": "abcdef1"})
        self.assertIn("hook は実行していない", text)
        self.assertRegex(text, r"thread\.py merge search --approved abcdef1")
        self.assertNotIn("--approved", self.failed("merge", {"name": "search"}))
        self.assertIn("'a; rm -rf x'", self.failed("merge", {"name": "a; rm -rf x"}))
        self.assertIsNone(self.failed("sweep", {}))

    def test_other_failures_are_left_alone(self):
        given = {"target": "検索画面", "work": "並べ替え"}
        self.assertIsNone(self.failed("claim", given, error="target と work を渡す"))
        self.assertIsNone(self.failed("claim", given, name="mcp__remote-devices__plugin_agent-coordinator_agent-coordinator__"))
        self.assertIsNone(self.failed("claim", given, event="PostToolUse"))
        self.assertNotIn("もう一度実行", self.failed("unknown", given))
        self.assertNotIn("検索画面", self.cli(self.b, "claims"))

    def test_a_long_result_is_cut(self):
        for n in range(60):
            self.cli(self.b, "claim", f"{n} " + "あ" * 190, "変更")
        text = self.failed("events", {"kind": "claim", "count": 60})
        self.assertLess(len(text), 10000)
        self.assertIn("ここまで", text)


for name in dir(base.Claims):  # 担当の試験は、test_check_claims.py で動かす
    if name.startswith("test_") and name not in AfterUpdate.__dict__:
        setattr(AfterUpdate, name, None)

if __name__ == "__main__":
    unittest.main()
