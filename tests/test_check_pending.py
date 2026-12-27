import json
import os
import re
import unittest
from unittest import mock

import test_check_claims as base
from test_check_claims import ASK, PLUGIN, RECORD, events

import check_pending
import pending

HOOK, SEND = PLUGIN / "hooks/check_pending.py", PLUGIN / "hooks/check_remarks.py"
CARD, POST, CLOSE = (f"mcp__hearthbot__{n}" for n in ("request_decision", "post_message", "close_decision"))
CHOSE = '<wake reason="decision-chosen"> <project id="chan_1"> <thread ts="{}"> <message trigger="true" from="human" trust="principal">Chose</message></thread></project> <system-note>decision_id={}</system-note></wake>'


class Pending(base.Claims):
    """確認待ちの保存と、投稿に付ける一覧。動かし方は test_check_claims.py と同じ。"""

    def setUp(self):
        super().setUp()
        for env, thread in ((self.a, "cmsg_A"), (self.b, "cmsg_B"), (self.c, "cmsg_C")):
            self.hook(env, "UserPromptSubmit", hook=RECORD, prompt=ASK.format(thread))

    def card(self, env, question, message):
        said = [{"type": "text", "text": json.dumps({"message_id": message, "note": "Card posted"})}]
        self.assertIsNone(self.hook(env, "PostToolUse", hook=HOOK, tool_name=CARD, tool_input={"question": question}, tool_response=said))

    def post(self, env, text, kind="result", **data):
        out = self.hook(env, "PreToolUse", hook=SEND, tool_name=POST, tool_input={"text": text, "update_type": kind}, **data)
        return out and out["permissionDecisionReason"]

    def told(self, env, prompt):
        out = self.hook(env, "UserPromptSubmit", hook=HOOK, prompt=prompt)
        return out and out["additionalContext"]

    def test_a_finished_work_tells_what_waits_and_what_goes_on_elsewhere(self):
        self.cli(self.a, "pending", "通知の設定の採用", "https://example.com/page")
        self.card(self.a, "一覧をマージしますか？", "cmsg_card1")
        self.cli(self.b, "claim", "list.html", "一覧画面の改善")
        self.assertIsNone(self.post(self.c, "期限は月末です。"))  # 質問への答え
        self.cli(self.c, "claim", "search.html", "検索画面の改善")
        self.cli(self.c, "claim", "--end")
        why = self.post(self.c, "完了しました。")
        self.assertIn("- [通知の設定の採用](https://example.com/page)", why)
        self.assertIn("- [一覧をマージしますか？](#cmsg_A/cmsg_card1)", why)
        self.assertIn("- [一覧画面の改善](#cmsg_B)", why)
        self.assertNotIn("検索画面の改善", why)
        listed = why.split("\n\n", 1)[1]
        self.assertIsNotNone(self.post(self.c, "完了しました。\n" + listed.replace("(#cmsg_B)", "")))  # 1 件欠けている
        self.assertIsNone(self.post(self.c, "完了しました。\n" + listed.replace("[一覧画面の改善]", "[一覧の並べ替え]")))
        self.assertIsNone(self.post(self.c, "補足です。"))  # 一度示したら、次に作業が進むまで求めない

    def test_a_request_has_to_be_saved_and_named(self):
        why = self.post(self.a, "確認をお願いします。", "needs_you")
        self.assertIn("ツール pending で保存", why)
        self.cli(self.a, "pending", "検索画面の受け入れ")
        self.cli(self.a, "pending", "一覧画面の受け入れ")
        self.assertIn("一覧画面の受け入れ", self.post(self.a, "残り 1 件です。検索画面の受け入れ", "needs_you"))
        self.assertIsNone(self.post(self.a, "検索画面の受け入れ、一覧画面の受け入れ", "needs_you"))
        self.assertIsNone(self.post(self.a, "確認の途中です。", "progress"))

    def test_a_post_that_asks_nothing_is_stopped_only_once(self):
        self.assertIsNotNone(self.post(self.a, "読んでおいてください。", "ready"))
        self.assertIsNone(self.post(self.a, "読んでおいてください。", "ready"))

    def test_it_stops_twice_at_most(self):
        self.cli(self.b, "pending", "通知の設定の採用")
        self.cli(self.a, "claim", "x", "y")
        self.assertEqual([self.post(self.a, "完了") is not None for _ in range(4)], [True, True, False, False])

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

    def test_a_closed_thread_and_an_idle_one_are_left_out(self):
        self.cli(self.a, "pending", "検索画面の受け入れ")
        self.hook(self.c, "PostToolUse", hook=HOOK, tool_name="mcp__hearthbot__set_thread_resolved", tool_input={"resolved": True, "thread_id": "cmsg_A"})
        self.assertIn("利用者の確認待ち 0 件", self.cli(self.b, "pendings"))
        self.cli(self.b, "claim", "list.html", "一覧画面の改善")
        with mock.patch.dict(os.environ, self.a, clear=True):
            now, path = events.time.time(), events.db_path()
            self.assertEqual(len(check_pending.others(path, None, "s", now)[1]), 1)
            self.assertEqual(check_pending.others(path, None, "s", now + check_pending.IDLE_SECONDS + 60)[1], [])

    def test_a_long_list_and_the_remarks_fit_one_answer(self):
        with mock.patch.dict(os.environ, self.b, clear=True):
            for n in range(30):
                pending.save(None, "s", f"{n:02}" + "あ" * 150, "https://example.com/" + "a" * 60)
                events.save_remark(None, "文章", f"指摘{n:02}" + "あ" * 900, 1_700_000_000 + n)
        why = self.post(self.a, "確認をお願いします。", "ready")
        self.assertLess(len(why), 9500)
        self.assertIn("ほか 18 件", why)
        self.assertIn("過去の指摘 30 件", why)

    def test_nothing_happens_outside_projects_or_when_broken(self):
        self.cli(self.b, "pending", "通知の設定の採用")
        local = {k: v for k, v in self.a.items() if not k.startswith("CLAUDE_CODE_") or k == "CLAUDE_CODE_SESSION_ID"}
        self.assertIsNone(self.post(local, "確認をお願いします。", "ready"))
        for raw in ("", "{", "[]", "null"):
            self.assertIsNone(self.hook(self.a, "PostToolUse", hook=HOOK, raw=raw))
        blocker = self.root / "file"
        blocker.write_text("x")
        self.assertIsNone(self.post({**self.a, "AGENT_COORDINATOR_DATA": str(blocker / "x")}, "確認", "ready"))


def load_tests(loader, tests, pattern):
    """Claims のテストは、test_check_claims.py だけで動かす。"""
    return unittest.TestSuite(Pending(n) for n in vars(Pending) if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
