import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

os.environ["AGENT_COORDINATOR_LIBRARY"] = ""  # 本物のライブラリに、試験の行を足さない

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator"
HOOK, THREAD = PLUGIN / "hooks/check_remarks.py", PLUGIN / "scripts/thread.py"
sys.path.insert(0, str(PLUGIN / "scripts"))
sys.path.insert(0, str(PLUGIN / "hooks"))
import check_remarks  # noqa: E402
import events  # noqa: E402

CARD, POST = "mcp__hearthbot__request_decision", "mcp__hearthbot__post_message"
ASKING = {"text": "確認してください", "update_type": "result", "attached_outputs": [{"kind": "file", "ref": "/x"}]}  # 成果物の確認を頼む投稿


class Remarks(unittest.TestCase):
    """Claude Projects のクラウド。スレッドごとにマシンが分かれ、ライブラリだけを共有する。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        (self.root / "library").mkdir()
        self.a, self.b, self.c = (self.machine(n) for n in ("cse_a", "cse_b", "cse_c"))

    def machine(self, name, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("AGENT_COORDINATOR_DATA", "AGENT_COORDINATOR_THREAD", "AGENT_COORDINATOR_ROLE", "CLAUDE_CODE_SESSION_ID")}
        return {**env, "CLAUDE_CODE_PROJECTS_SESSION": "1", "CLAUDE_CODE_REMOTE": "true", "AGENT_COORDINATOR_LIBRARY": str(self.root / "library"),
                "CLAUDE_PLUGIN_DATA": str(self.root / name), "CLAUDE_CODE_REMOTE_SESSION_ID": name, **extra}

    def cli(self, env, *args, code=0, cwd=None):
        r = subprocess.run([sys.executable, str(THREAD), *args], env=env, cwd=cwd or self.root, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, code, r.stderr)
        return r.stdout + r.stderr

    def send(self, env, tool=POST, raw=None, cwd=None, session=None, **data):
        """hook を動かし、止めた理由を返す。止めなければ None。"""
        data = {"cwd": str(cwd or self.root), "session_id": session or env["CLAUDE_CODE_REMOTE_SESSION_ID"], "tool_name": tool, "tool_input": ASKING, **data}
        r = subprocess.run([sys.executable, str(HOOK)], input=raw if raw is not None else json.dumps(data), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        if not r.stdout:
            return None
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual((out["hookEventName"], out["permissionDecision"]), ("PreToolUse", "deny"))
        return out["permissionDecisionReason"]

    def test_a_remark_of_another_thread_is_shown_once_before_asking(self):
        self.cli(self.a, "remark", "すべての文章", "「決まり」ではなく「ルール」", "2026-01-31T18:00+09:00")
        why = self.send(self.b)
        self.assertIn("適用範囲「すべての文章」：「決まり」ではなく「ルール」", why)
        self.assertIn("過去の指摘 1 件", why)
        self.assertIn("過去の指摘 1 件", self.send(self.c))  # 別の会話では、もう一度示す
        self.assertIsNone(self.send(self.a))  # この会話で受けて保存した指摘は、示さない

    def test_only_new_remarks_stop_again_until_the_conversation_is_compacted(self):
        self.cli(self.b, "remark", "文章", "指摘1")
        clock = [1_800_000_000.0]

        def send(wait):
            clock[0] += wait
            data = {"cwd": str(self.root), "session_id": "s", "tool_name": POST, "tool_input": ASKING}
            return check_remarks.reason(data, os.environ, clock[0])

        with mock.patch.dict(os.environ, self.a, clear=True), mock.patch.object(events.time, "time", lambda: clock[0]):
            self.assertIn("指摘1", send(0))
            self.assertIsNone(send(5))
            self.assertIsNone(send(90_000))  # 時間がたっても、示した指摘では止めない
            self.cli(self.b, "remark", "文章", "指摘2", "2026-01-31T18:00+09:00")  # 前の日時の指摘を、後から保存する
            why = send(5)
            self.assertIn("過去の指摘 1 件", why)
            self.assertIn("指摘2", why)
            self.assertNotIn("指摘1", why)
            self.assertIsNone(send(5))
            events.save_remark(None, "文章", "この会話の指摘")
            self.assertIsNone(send(5))
            clock[0] += 5
            events.record_here(session="s", kind="compact")
            why = send(5)
            for text in ("過去の指摘 3 件", "指摘1", "指摘2", "この会話の指摘"):
                self.assertIn(text, why)
            self.assertIsNone(send(5))

    def test_every_request_of_the_same_response_is_stopped_and_the_next_response_passes(self):
        self.cli(self.b, "remark", "範囲", "指摘")
        clock = [1_800_000_000.0]

        def send(wait):
            clock[0] += wait
            data = {"cwd": str(self.root), "session_id": "s", "tool_name": POST, "tool_input": ASKING}
            return check_remarks.reason(data, os.environ, clock[0])

        with mock.patch.dict(os.environ, self.a, clear=True), mock.patch.object(events.time, "time", lambda: clock[0]):
            self.assertIn("過去の指摘 1 件", send(0))
            self.assertEqual(send(1), check_remarks.AGAIN)  # 同じ応答の、2 つ目の投稿
            self.assertIsNone(send(5))
            self.assertIsNone(send(3))

    def test_only_requests_for_confirmation_are_stopped(self):
        self.cli(self.b, "remark", "範囲", "指摘")
        file = [{"kind": "file", "ref": "/x"}]
        for i, (tool, given, extra, stops) in enumerate([
                (CARD, {"question": "PR 12 をマージしますか？"}, {}, False), (POST, {"update_type": "ready"}, {}, True), (POST, {"update_type": "needs_you"}, {}, True),
                (POST, {"update_type": "result", "attached_outputs": file}, {}, True), (POST, {"update_type": "result"}, {}, False),
                (POST, {"update_type": "progress", "attached_outputs": file}, {}, False), ("mcp__x__react", {}, {}, False), ("Bash", {}, {}, False),
                ("SendMessage", {"message": "x"}, {"agent_type": "agent-coordinator:thread"}, True), ("SendMessage", {"message": "x"}, {}, False)]):
            self.assertEqual(self.send(self.a, tool, tool_input=given, session=f"s{i}", **extra) is not None, stops, (tool, given))

    def test_nothing_is_stopped_without_remarks_or_when_broken(self):
        self.assertIsNone(self.send(self.a))
        self.cli(self.b, "remark", "範囲", "指摘")
        for raw in ("", "{", "[]", "null"):
            self.assertIsNone(self.send(self.a, raw=raw))
        blocker = self.root / "file"
        blocker.write_text("x")
        self.assertIsNone(self.send({**self.a, "AGENT_COORDINATOR_DATA": str(blocker / "x")}))  # 示したことを記録できない場所
        self.assertIsNotNone(self.send(self.a))

    def test_a_cancelled_remark_is_neither_listed_nor_shown(self):
        when = "2026-01-31T18:00+09:00"
        self.cli(self.a, "remark", "文章", "残す指摘", when)
        self.cli(self.a, "remark", "文章", "消す指摘", when)
        text = self.cli(self.b, "remarks")
        self.assertIn("利用者の指摘 2 件", text)
        self.assertIn("2026-01-31", text)
        block = next(b for b in text.split("\n\n") if "消す指摘" in b)
        key = block.split("番号 ")[1].split("\n")[0]
        self.assertIn("取り消した", self.cli(self.b, "remark", "--cancel", key))  # 別のスレッドからも取り消せる
        self.assertIn("無い", self.cli(self.b, "remark", "--cancel", key, code=1))
        text = self.cli(self.a, "remarks")
        self.assertIn("利用者の指摘 1 件", text)
        self.assertNotIn("消す指摘", text)
        why = self.send(self.b)
        self.assertIn("残す指摘", why)
        self.assertNotIn("消す指摘", why)
        self.assertIn("保存した", self.cli(self.a, "remark", "文章", "消す指摘"))  # 取り消した後に、もう一度保存できる

    def test_the_same_remark_is_saved_once_and_input_is_checked(self):
        self.assertIn("保存した", self.cli(self.a, "remark", "文章", "指摘"))
        self.assertIn("保存済み", self.cli(self.b, "remark", "文章", "指摘"))
        self.assertIn("時差", self.cli(self.a, "remark", "文章", "別の指摘", "2026-01-31T18:00", code=1))
        self.cli(self.a, "remark", "文章", " ", code=1)
        self.assertIn("1 件", self.cli(self.a, "remarks"))

    def test_remarks_are_not_counted_as_operations(self):
        self.cli(self.b, "remark", "文章", "指摘")
        self.assertIsNotNone(self.send(self.a))
        with mock.patch.dict(os.environ, self.a, clear=True):
            self.assertEqual(events.totals(events.db_path())["threads"], [])

    def test_a_long_list_fits_and_keeps_the_newest(self):
        with mock.patch.dict(os.environ, self.b, clear=True):
            for n in range(20):
                events.save_remark(None, "文章", f"指摘{n:02}" + "あ" * 900, 1_700_000_000 + n)
        why = self.send(self.a)
        self.assertLess(len(why), 9500)
        self.assertIn("指摘19", why)
        self.assertNotIn("指摘00", why)
        self.assertRegex(why, r"ほか \d+ 件は、ツール remarks で読む$")

    def test_on_one_machine_each_repository_has_its_own(self):
        env = {k: v for k, v in self.a.items() if not k.startswith("CLAUDE_CODE")}
        one, two = self.root / "one", self.root / "two"
        for d in (one, two):
            d.mkdir()
            subprocess.run(["git", "init", "-q", str(d)], check=True)
        self.cli(env, "remark", "文章", "指摘", cwd=one)
        self.assertIn("0 件", self.cli(env, "remarks", cwd=two))
        self.assertIsNone(self.send(env, cwd=two, session="s"))
        self.assertIsNotNone(self.send(env, cwd=one, session="s"))


if __name__ == "__main__":
    unittest.main()
