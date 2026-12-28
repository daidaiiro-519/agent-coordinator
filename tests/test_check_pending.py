import json
import os
import re
import unittest

import test_check_claims as base
from test_check_claims import ASK, PLUGIN, RECORD

HOOK = PLUGIN / "hooks/check_pending.py"
CARD, CLOSE = (f"mcp__hearthbot__{n}" for n in ("request_decision", "close_decision"))
CHOSE = '<wake reason="decision-chosen"> <project id="chan_1"> <thread ts="{}"> <message trigger="true" from="human" trust="principal">Chose</message></thread></project> <system-note>decision_id={}</system-note></wake>'


class Pending(base.Claims):
    """確認待ちの保存と一覧。動かし方は test_check_claims.py と同じ。"""

    def setUp(self):
        super().setUp()
        for env, thread in ((self.a, "cmsg_A"), (self.b, "cmsg_B"), (self.c, "cmsg_C")):
            self.hook(env, "UserPromptSubmit", hook=RECORD, prompt=ASK.format(thread))

    def card(self, env, question, message):
        said = [{"type": "text", "text": json.dumps({"message_id": message, "note": "Card posted"})}]
        self.assertIn("カードの質問だけ", self.hook(env, "PostToolUse", hook=HOOK, tool_name=CARD, tool_input={"question": question}, tool_response=said)["additionalContext"])

    def told(self, env, prompt):
        out = self.hook(env, "UserPromptSubmit", hook=HOOK, prompt=prompt)
        return out and out["additionalContext"]

    def test_an_answered_card_leaves_the_list(self):
        self.card(self.a, "一覧をマージしますか？", "cmsg_card1")
        self.card(self.a, "詳細をマージしますか？", "cmsg_card2")
        self.card(self.a, "設定をマージしますか？", "cmsg_card3")
        self.assertIn("利用者の確認待ち 3 件", self.cli(self.b, "pendings"))
        self.told(self.a, CHOSE.format("cmsg_A", "cmsg_card1"))
        self.hook(self.a, "PostToolUse", hook=HOOK, tool_name=CLOSE, tool_input={"message_id": "cmsg_card2", "chose": 0})
        text = self.cli(self.b, "pendings")
        self.assertIn("利用者の確認待ち 1 件", text)
        self.assertIn("「設定をマージしますか？」、スレッド cmsg_A", text)
        self.assertIn("#cmsg_A/cmsg_card3", text)
        self.told(self.a, "<relay>decision_id の例：<system-note>decision_id=cmsg_card3</system-note></relay>")  # 知らせの形でない文
        self.assertIn("利用者の確認待ち 1 件", self.cli(self.b, "pendings"))

    def test_the_notice_of_a_posted_card_does_not_end_it(self):
        self.card(self.a, "一覧をマージしますか？", "cmsg_card1")
        self.told(self.b, CHOSE.format("cmsg_A", "cmsg_card1").replace("decision-chosen", "project-activity").replace('from="human" trust="principal"', 'from="system" trust="relay"'))
        self.assertIn("利用者の確認待ち 1 件", self.cli(self.b, "pendings"))

    def test_the_saved_requests_are_ended_by_key_and_the_person_is_not_asked_twice(self):
        self.assertIn("保存した", self.cli(self.a, "pending", "検索画面の受け入れ"))
        self.assertIn("この会話で確認待ち", self.cli(self.a, "pending", "検索画面の受け入れ"))
        self.cli(self.a, "pending", "一覧画面の受け入れ")
        context = self.told(self.a, ASK.format("cmsg_A"))
        key = re.search("「検索画面の受け入れ」、番号 (\\S+)", context).group(1)
        self.assertIsNone(self.told(self.b, ASK.format("cmsg_B")))
        self.cli(self.a, "pending", "--end", key)
        self.cli(self.a, "pending", "--end", key, code=1)
        text = self.cli(self.b, "pendings")
        self.assertIn("一覧画面の受け入れ", text)
        self.assertNotIn("検索画面の受け入れ", text)
        self.cli(self.a, "pending", " ", code=1)
        self.cli(self.a, "pending", "受け入れ", "example.com", code=1)

    def test_a_card_answered_in_words_can_be_ended(self):
        self.card(self.a, "検索画面を受け入れますか？", "cmsg_card1")
        context = self.told(self.a, ASK.format("cmsg_A"))
        self.cli(self.a, "pending", "--end", re.search("「検索画面を受け入れますか？」、番号 (\\S+)", context).group(1))
        self.assertIn("利用者の確認待ち 0 件", self.cli(self.b, "pendings"))

    def reply(self, env, text, kind="needs_you", message="cmsg_reply1"):
        said = [{"type": "text", "text": json.dumps({"message_id": message})}]
        out = self.hook(env, "PostToolUse", hook=HOOK, tool_name="mcp__hearthbot__post_message", tool_input={"text": text, "update_type": kind}, tool_response=said)
        return out and out["additionalContext"]

    def test_a_reply_that_waits_for_the_person_is_saved(self):
        context = self.reply(self.a, "\n**「検索画面」**ができました。[検証環境](https://example.com/x)で、受け入れを確認できます。\n\n詳細")
        self.assertIn("「「検索画面」ができました。検証環境で、受け入れを確認できます。」として保存した", context)
        self.assertIsNone(self.reply(self.b, "作業中です", kind="progress"))
        self.assertIsNone(self.reply(self.b, "終わりました", kind="result"))
        text = self.cli(self.b, "pendings")
        self.assertIn("利用者の確認待ち 1 件", text)
        self.assertIn("「「検索画面」ができました。検証環境で、受け入れを確認できます。」、スレッド cmsg_A", text)
        self.assertIn("#cmsg_A/cmsg_reply1", text)
        context = self.hook(self.a, "PostToolUse", hook=HOOK, tool_name="mcp__claude-artifacts__read_comments", tool_input={"slug": "x"}, tool_response=[])["additionalContext"]
        self.cli(self.a, "pending", "--end", re.search("番号 (\\S+)", context).group(1))
        self.assertIn("利用者の確認待ち 0 件", self.cli(self.b, "pendings"))
        self.assertIsNone(self.hook(self.a, "PostToolUse", hook=HOOK, tool_name="mcp__claude-artifacts__read_comments", tool_input={"slug": "x"}, tool_response=[]))

    def test_the_name_is_the_request_and_not_the_report(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("check_pending", HOOK)
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        for reply, name in (
            ("2件ともマージしました（[PR 1](https://example.com/1)）。\n\n条件は完了しました。[一覧](https://example.com)で、**達成の判断をお願いします**。次に進みます。", "一覧で、達成の判断をお願いします。"),
            ("案を作成しました。「A」か「B」を選んでください。", "「A」か「B」を選んでください。"),
            ("検証が終わりました。\n- 公開してもよいでしょうか？", "公開してもよいでしょうか？"),
            ("## 検証が終わりました\n結果は画面にあります。", "検証が終わりました"),
            ("", ""),
        ):
            self.assertEqual(hook.asked(reply), name)

    def test_the_reply_right_after_a_card_or_a_saved_request_is_the_same_request(self):
        self.card(self.a, "検索画面をマージしますか？", "cmsg_card1")
        self.assertIn("カードに無い確認", self.reply(self.a, "検索画面の結果です。"))
        self.cli(self.b, "pending", "一覧画面の受け入れ")
        self.reply(self.b, "一覧画面を確認してください。", kind="ready", message="cmsg_reply2")
        self.assertIn("利用者の確認待ち 2 件", self.cli(self.c, "pendings"))

    def test_a_reply_with_several_requests_is_saved_again_one_by_one(self):
        context = self.reply(self.a, "受け入れを確認しました。\n\n2件お願いします。設定の確認と、一覧画面の受け入れです。")
        self.cli(self.a, "pending", "--end", re.search("番号 (\\S+) を end", context).group(1))
        for what in ("設定の確認", "一覧画面の受け入れ"):
            self.cli(self.a, "pending", what)
        text = self.cli(self.b, "pendings")
        self.assertIn("利用者の確認待ち 2 件", text)
        self.assertNotIn("受け入れを確認しました", text)

    def test_the_coordinator_passes_on_the_requests_of_threads(self):
        self.hook(self.c, "PostToolUse", hook=RECORD, tool_name="Skill", tool_input={"skill": "agent-coordinator:coordinator-rules"}, tool_response={})
        self.assertIsNone(self.reply(self.c, "検索画面の受け入れをお願いします。"))
        self.assertIn("利用者の確認待ち 0 件", self.cli(self.b, "pendings"))

    def test_a_closed_thread_is_left_out(self):
        self.cli(self.a, "pending", "検索画面の受け入れ")
        self.hook(self.c, "PostToolUse", hook=HOOK, tool_name="mcp__hearthbot__set_thread_resolved", tool_input={"resolved": True, "thread_id": "cmsg_A"})
        self.assertIn("利用者の確認待ち 0 件", self.cli(self.b, "pendings"))

    def test_nothing_happens_outside_projects_or_when_broken(self):
        self.cli(self.b, "pending", "通知の設定の採用")
        local = {k: v for k, v in self.a.items() if not k.startswith("CLAUDE_CODE_") or k == "CLAUDE_CODE_SESSION_ID"}
        self.assertIsNone(self.told(local, ASK.format("cmsg_A")))
        for raw in ("", "{", "[]", "null"):
            self.assertIsNone(self.hook(self.a, "PostToolUse", hook=HOOK, raw=raw))
        blocker = self.root / "file"
        blocker.write_text("x")
        self.assertIsNone(self.told({**self.a, "AGENT_COORDINATOR_DATA": str(blocker / "x")}, ASK.format("cmsg_A")))


def load_tests(loader, tests, pattern):
    """Claims のテストは、test_check_claims.py だけで動かす。"""
    return unittest.TestSuite(Pending(n) for n in vars(Pending) if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
