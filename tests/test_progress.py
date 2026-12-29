"""途中経過を送る案内（progress.py）の単体テスト。"""
import contextlib
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator"
HOOK = PLUGIN / "hooks/record_event.py"
os.environ["AGENT_COORDINATOR_LIBRARY"] = ""  # 本物のライブラリに、試験の行を足さない
sys.path.insert(0, str(PLUGIN / "scripts"))
import events  # noqa: E402


class Progress(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.library = self.root / "library"
        self.library.mkdir()

    def machine(self, name, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("AGENT_COORDINATOR_DATA", "AGENT_COORDINATOR_THREAD")}
        return {**env, "CLAUDE_CODE_PROJECTS_SESSION": "1", "CLAUDE_CODE_REMOTE": "true", "AGENT_COORDINATOR_LIBRARY": str(self.library),
                "CLAUDE_PLUGIN_DATA": str(self.root / name), "CLAUDE_CODE_REMOTE_SESSION_ID": name, **extra}

    def hook(self, env, **data):
        r = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"cwd": str(self.root), "session_id": "s-" + env["CLAUDE_CODE_REMOTE_SESSION_ID"], **data}), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout

    def tool(self, env, n, event="PostToolUse"):
        self.hook(env, hook_event_name=event, tool_name="Bash", tool_input={"command": f"c{n}"}, duration_ms=60000)

    def checklist(self, env, minutes=0, tool="mcp__hearthbot__update_progress_checklist", event="PostToolUse", text="✓ 変換"):
        """依頼から minutes 分が過ぎたことにして、ツールを使った後の hook の出力を返す。"""
        for file in self.library.rglob("*.db"):
            with contextlib.closing(sqlite3.connect(file)) as con, con:
                con.execute("DROP TRIGGER IF EXISTS events_no_update")  # ログは追記だけなので、テストの間だけ外す
                con.execute("UPDATE events SET ts = ts - ?", [minutes * 60])
        data = {"cwd": str(self.root), "session_id": "s-" + env["CLAUDE_CODE_REMOTE_SESSION_ID"], "hook_event_name": event, "tool_name": tool, "tool_input": {"text": text}}
        r = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(data), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout and json.loads(r.stdout)["hookSpecificOutput"]

    ASK = '<wake reason="mention"><message trigger="true" from="human" trust="principal" id="cmsg_1">移行して</message></wake>'

    def test_progress_is_asked_when_a_work_moves_on_without_a_word(self):
        a = self.machine("cse_a")
        self.assertEqual(self.checklist(a), "")  # 依頼がまだ無い
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.assertEqual(self.checklist(a, 10), "")
        out = self.checklist(a, 10)
        self.assertEqual((out["hookEventName"], "20 分" in out["additionalContext"], "post_message で、このスレッドに「途中経過：" in out["additionalContext"]), ("PostToolUse", True, True))
        self.assertIn("プロジェクトの要点の「長い作業の途中経過」の行（ユーザーの希望）に従う", out["additionalContext"])
        self.assertNotIn("permissionDecision", out)
        self.assertEqual(self.checklist(a), "")  # 案内した直後は、もう一度案内しない
        self.assertEqual(self.checklist(a, 20, tool="Bash"), "")
        self.assertEqual(self.checklist(a, event="PostToolUseFailure"), "")
        self.assertEqual(self.checklist({**a, "CLAUDE_CODE_REMOTE": ""}), "")  # クラウドのスレッドだけ
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)  # 次の依頼からは、数え直す
        self.assertEqual(self.checklist(a, 10), "")
        self.send(a, "post_message", "result")  # どの返信も、連絡に数える
        self.assertEqual(self.checklist(a, 10), "")
        self.send(a, "post_message", event="PostToolUseFailure")  # 届かなかった返信は、数えない
        self.assertIn("20 分", self.checklist(a, 10)["additionalContext"])

    def wait(self, env, minutes=0, **data):
        """依頼から minutes 分が過ぎた後に、連絡せずに応答を終える。hook が、1 回だけ止めて渡した案内を返す。"""
        self.assertEqual(self.checklist(env, minutes, tool="mcp__hearthbot__no_reply_needed"), "")  # 終えた後に足しても、次の知らせまで伝わらない
        data = {"cwd": str(self.root), "session_id": "s-" + env["CLAUDE_CODE_REMOTE_SESSION_ID"], "hook_event_name": "PreToolUse", "tool_name": "mcp__hearthbot__no_reply_needed", "tool_input": {}, **data}
        r = subprocess.run([sys.executable, str(HOOK.with_name("check_notices.py"))], input=json.dumps(data), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        if not r.stdout:
            return ""
        found = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual(found["permissionDecision"], "deny")
        self.assertIn("もう一度行う", found["permissionDecisionReason"])
        return found["permissionDecisionReason"]

    def test_progress_is_asked_before_a_silent_wait_with_unfinished_work(self):
        a = self.machine("cse_a")
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.tool(a, 1)
        self.assertEqual(self.wait(a, 10), "")  # チェックリストが無い
        self.checklist(a, text="検索\n\n✓ 実装\n✱ 検証\n○ PRの作成")
        self.send(a, "post_message", "result")
        self.hook(a, hook_event_name="PostToolUse", tool_name="mcp__claude-code-remote__send_later", tool_input={})  # 再開の予約は、作業に数えない
        self.assertEqual(self.wait(a, 10), "")  # 最後の連絡の後に、作業をしていない
        self.send(a, "post_message", "result")
        self.tool(a, 2)
        self.assertEqual(self.wait(a, 4), "")
        out = self.wait(a, 2)
        self.assertEqual(("6 分" in out, "待機に入る" in out, "待っている物がユーザーの答えだけのとき" in out), (True, True, True))
        self.assertEqual(self.wait(a), "")  # 送らないと判断して、もう一度終えるとき
        self.assertEqual(self.wait(a, 10), "")  # 何も進まずに、待機が続くとき
        self.tool(a, 3)
        self.assertEqual(self.wait(a, 6, agent_id="sub"), "")
        self.assertIn("16 分", self.wait(a))
        self.tool(a, 4)
        self.checklist(a, text="✓ 実装\n✓ 検証\n✓ PRの作成")
        self.assertEqual(self.wait(a, 10), "")  # 全部終わっている
        with mock.patch.dict(os.environ, a, clear=True):
            self.assertEqual(len(events.read(events.db_path(), "WHERE kind = 'progress_ask'")), 2)
            self.assertFalse([r for r in events.read(events.db_path()) if "検証" in str(r["summary"])])  # チェックリストの本文は保存しない

    def test_the_state_of_all_work_is_asked_for_in_the_chat_when_threads_moved_on(self):
        chat, b = self.machine("cse_chat"), self.machine("cse_b")
        self.hook(chat, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.hook(b, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.send(chat, "post_message", "result")
        self.hook(chat, hook_event_name="UserPromptSubmit", prompt='<wake reason="thread-activity"><thread ts="cmsg_B"></thread></wake>')
        self.assertEqual(self.wait(chat, 40), "")  # どの作業も進んでいない
        self.send(chat, "post_message", "result")
        self.checklist(b, text="✓ 実装\n✱ 検証")
        self.assertEqual(self.wait(chat, 20), "")  # 会話から 30 分以内
        out = self.wait(chat, 15)
        self.assertEqual([x in out for x in ("35 分", "「今の状況」", "「長い作業の途中経過」の行", "不在の間も", "このスレッドに")], [True, True, True, True, False])
        self.assertEqual(self.wait(chat, 10), "")  # 案内は、30 分に 1 回まで
        self.send(chat, "post_message", kind=None, text="**今の状況**\n検索画面：検証中")
        self.assertEqual(self.wait(chat, 40), "")  # 投稿の後に、進んでいない
        self.send(chat, "ask_decision", "needs_you")  # チャットのカードも、連絡に数える
        self.checklist(b, text="✓ 実装\n✓ 検証\n✱ PR")
        self.assertEqual(self.wait(chat, 20), "")

    def test_progress_is_counted_from_the_first_notice_without_a_message_of_the_user(self):
        a = self.machine("cse_a")
        self.hook(a, hook_event_name="UserPromptSubmit", prompt="<coordinator-relay>移行して</coordinator-relay>")
        self.assertEqual(self.checklist(a, 10), "")
        self.hook(a, hook_event_name="UserPromptSubmit", prompt="<system-reminder>通知</system-reminder>")
        self.assertIn("20 分", self.checklist(a, 10)["additionalContext"])

    def test_progress_is_counted_only_from_the_messages_of_the_same_thread(self):
        a, b = self.machine("cse_a"), self.machine("cse_b")
        self.hook(b, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.checklist(b, 20)
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.send(a, "post_message")
        self.assertEqual(self.checklist(a, 10), "")
        self.assertIn("20 分", self.checklist(b, 10)["additionalContext"])  # 利用者が、ほかのスレッドで話した後

    def test_progress_is_counted_from_the_newest_work_the_thread_took_on(self):
        a, b = self.machine("cse_a"), self.machine("cse_b")
        take = lambda env: subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "claim", "検索画面", "改善"], cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8", check=True)
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        take(b)  # ほかのスレッドの担当では、数え直さない
        self.assertIn("90 分", self.checklist(a, 90)["additionalContext"])
        self.checklist(a, 90)
        take(a)  # 画面のボタンで届いた依頼は、発言が無いので、担当を保存した時刻から数える
        self.assertEqual(self.checklist(a, 10), "")
        self.assertIn("20 分", self.checklist(a, 10)["additionalContext"])

    def send(self, env, tool, kind="progress", event="PostToolUse", text="**途中経過**：秘密の本文が完了。次は検証"):
        self.hook(env, hook_event_name=event, tool_name=f"mcp__hearthbot__{tool}", tool_input={"text": text, "update_type": kind})

    def test_the_same_work_is_asked_the_same_number_of_times_every_run(self):
        counts = []
        for n in range(10):
            a = self.machine(f"cse_run{n}")
            self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)
            found = 0
            for _ in range(10):  # 6 分ごとに更新する、60 分の作業
                found += bool(self.checklist(a, 6))
                found += bool(self.checklist(a))  # 同じ区切りの、2 回目の更新
            counts.append(found)
        self.assertEqual(counts, [3] * 10)


if __name__ == "__main__":
    unittest.main()
