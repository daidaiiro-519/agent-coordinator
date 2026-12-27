import os
import unittest
from unittest import mock

import test_check_remarks as base
from test_check_remarks import CARD, POST, check_remarks, events

import check_need

BRANCH = {"question": "検索画面の変更用に、新しいブランチを作成しますか？", "options": []}


class Need(base.Remarks):
    """確認のカードの、判断の必要性の照合。動かし方は test_check_remarks.py と同じ。"""

    def test_a_card_is_stopped_once_even_without_remarks(self):
        why = self.send(self.a, tool_input=BRANCH)
        self.assertEqual(why, check_need.LEAD)
        self.assertIn("ブランチの作成", why)
        self.assertIn("main へのマージ", why)

    def test_resending_passes_and_another_question_is_stopped(self):
        clock = [1_800_000_000.0]

        def send(question, wait, tool=CARD, session="s"):
            clock[0] += wait
            data = {"cwd": str(self.root), "session_id": session, "tool_name": tool, "tool_input": {"question": question, "update_type": "progress"}}
            return check_remarks.both(data, os.environ, clock[0])

        first, other = "「検索」用に、新しいブランチを作成しますか？", "「一覧」の PR 12 を main にマージしますか？"
        with mock.patch.dict(os.environ, self.a, clear=True), mock.patch.object(events.time, "time", lambda: clock[0]):
            self.assertIsNotNone(send(first, 0))
            self.assertIsNotNone(send(first, 1))  # 照合する間もない送信
            self.assertIsNotNone(send(other, 1))  # 同じ応答の、別の質問
            self.assertIsNone(send(first, 5))
            self.assertIsNone(send("「検索」用に、新しくブランチを作成しますか？", 5))  # 言い回しを直した送り直し
            self.assertIsNone(send(other, 200))
            self.assertIsNotNone(send("「詳細」用に、新しいブランチを作成しますか？", 5))  # 時間がたった後の、似た別の質問
            self.assertIsNotNone(send(first, 700))
            self.assertIsNotNone(send(first, 5, session="t"))
            self.assertIsNone(send(first, 5, tool=POST))

    def test_remarks_and_need_are_shown_in_one_stop(self):
        self.cli(self.a, "remark", "範囲", "指摘")
        with mock.patch.object(check_need, "RESEND_SECONDS", 0), mock.patch.object(check_remarks, "RESEND_SECONDS", 0), mock.patch.dict(os.environ, self.a, clear=True):
            data = {"cwd": str(self.root), "session_id": "s", "tool_name": CARD, "tool_input": BRANCH}
            why = check_remarks.both(data, os.environ, events.time.time())
            self.assertIn(check_need.LEAD, why)
            self.assertIn("過去の指摘 1 件", why)
            self.assertIsNone(check_remarks.both(data, os.environ, events.time.time()))

    def test_the_two_texts_fit_the_limit_of_a_hook(self):
        with mock.patch.dict(os.environ, self.a, clear=True):
            for n in range(20):
                events.save_remark(None, "文章", f"指摘{n:02}" + "あ" * 900, 1_700_000_000 + n)
        self.assertLess(len(self.send(self.a, tool_input=BRANCH)), 9500)

    def test_a_card_passes_when_the_stop_cannot_be_recorded_or_the_input_is_broken(self):
        blocker = self.root / "file"
        blocker.write_text("x")
        self.assertIsNone(self.send({**self.a, "AGENT_COORDINATOR_DATA": str(blocker / "x")}, tool_input=BRANCH))
        for given in (None, [], {}, {"question": " "}):
            self.assertIsNone(self.send(self.a, tool_input=given))
        self.assertIsNotNone(self.send(self.a, tool_input={"question": "あ" * 5000}))
        with mock.patch.dict(os.environ, self.a, clear=True):
            data = {"cwd": str(self.root), "session_id": self.a["CLAUDE_CODE_REMOTE_SESSION_ID"], "tool_name": CARD, "tool_input": {"question": "あ" * 5000}}
            self.assertIsNone(check_remarks.both(data, os.environ, events.time.time() + 5))  # 長い質問も、送り直せる

    def test_stops_are_not_counted_as_operations(self):
        self.send(self.a, tool_input=BRANCH)
        with mock.patch.dict(os.environ, self.a, clear=True):
            self.assertEqual(events.totals(events.db_path())["threads"], [])


def load_tests(loader, tests, pattern):
    """Remarks のテストは、test_check_remarks.py だけで動かす。"""
    mine = [n for n in vars(Need) if n.startswith("test_")]
    return unittest.TestSuite(Need(n) for n in mine)


if __name__ == "__main__":
    unittest.main()
