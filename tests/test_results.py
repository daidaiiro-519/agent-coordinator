"""伝えていない結果の確認（results.py）の単体テスト。"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HOOKS = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks"
A, B = "cmsg_01SbLH1TdkQFjV8xnmnoFqvkAAAAAAAAAAAAAA", "cmsg_01SbLH1TdkQFjV8xnmnoFqvkBBBBBBBBBBBBBB"


class Results(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        (self.root / "library").mkdir()

    def hook(self, file, name="cse_chat", **data):
        env = {**{k: v for k, v in os.environ.items() if k not in ("AGENT_COORDINATOR_DATA", "AGENT_COORDINATOR_THREAD", "AGENT_COORDINATOR_ROLE")}, "CLAUDE_CODE_PROJECTS_SESSION": "1", "CLAUDE_CODE_REMOTE": "true",
               "AGENT_COORDINATOR_LIBRARY": str(self.root / "library"), "CLAUDE_PLUGIN_DATA": str(self.root / name), "CLAUDE_CODE_REMOTE_SESSION_ID": name}
        r = subprocess.run([sys.executable, str(HOOKS / file)], input=json.dumps({"cwd": str(self.root), "session_id": f"s-{name}", **data}), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout

    def wake(self, kind, thread=A, reason="thread-activity", body="終わりました"):
        at = f'<thread ts="{thread}"><message trigger="true" from="agent">{body}</message></thread>' if reason == "thread-activity" else ""
        note = "" if at else f"<system-note>thread_id={thread}</system-note>"
        self.hook("record_event.py", hook_event_name="UserPromptSubmit", prompt=f'<wake reason="{reason}"><project>{at}</project>{note}<system-note>Update type: {kind}</system-note></wake>')

    def post(self, event="PostToolUse", tool="post_message", **given):
        self.hook("record_event.py", hook_event_name=event, tool_name=f"mcp__hearthbot__{tool}", tool_input={"text": "終わりました", **given})

    def end(self, reason="nothing_to_add", **more):
        """伝えずに終える。止めたら、渡した文を返す。"""
        data = dict(tool_name="mcp__hearthbot__no_reply_needed", tool_input={"reason": reason}, **more)
        out = self.hook("check_notices.py", hook_event_name="PreToolUse", **data)
        if out:
            found = json.loads(out)["hookSpecificOutput"]
            self.assertEqual(found["permissionDecision"], "deny")
            return found["permissionDecisionReason"]
        self.hook("record_event.py", hook_event_name="PostToolUse", **data)
        return ""

    def test_a_result_is_not_held_for_later(self):
        for kind in ("result", "ready", "needs_you"):
            self.wake(kind)
            out = self.end("holding_updates")
            self.assertEqual([x in out for x in (A, "notify を true", "今すぐ伝える")], [True] * 3)
            self.assertIn(A, self.end("holding_updates"))  # もう一度待とうとしても、通さない
            self.post(text=f"[注文画面](#{A})が終わりました", notify=True)
            self.assertEqual(self.end("holding_updates"), "")

    def test_a_result_that_needs_no_word_is_asked_only_once(self):
        self.wake("result")
        self.assertIn(A, self.end())
        self.assertEqual((self.end(), self.end("holding_updates"), self.end()), ("", "", ""))
        self.wake("result")  # 次の結果は、もう一度確かめる
        self.assertIn(A, self.end())

    def test_the_hook_never_stops_a_turn_forever(self):
        self.wake("result")
        self.assertEqual([bool(self.end("holding_updates")) for _ in range(5)], [True, True, True, False, False])

    def test_only_results_and_open_questions_count(self):
        self.wake("progress")
        self.assertEqual(self.end("holding_updates"), "")
        self.wake("progress", body="Update type: result")  # 本文は、種類として読まない
        self.assertEqual(self.end("holding_updates"), "")
        self.hook("record_event.py", hook_event_name="UserPromptSubmit", prompt=f'<wake reason="mention"><thread ts="{A}"></thread><system-note>Update type: result</system-note></wake>')  # スレッドの会話
        self.assertEqual(self.end("holding_updates"), "")
        self.wake("needs_you", reason="project-activity")  # スレッドが出したカード
        self.assertIn(A, self.end("holding_updates"))
        self.assertEqual(self.end("holding_updates", agent_id="sub"), "")

    def test_each_result_is_followed_until_it_is_told(self):
        self.wake("result")
        self.wake("ready", B)
        self.post(referenced_thread_ids=[B])
        out = self.end("holding_updates")
        self.assertEqual((A in out, B in out), (True, False))
        self.post("PostToolUseFailure", referenced_thread_ids=[A])  # 届かなかった投稿は、数えない
        self.assertIn(A, self.end("holding_updates"))
        self.post(in_reply_to=B)  # id の無い投稿は、その応答の知らせを伝えたと数える。A は、前の応答の物
        self.assertIn(A, self.end("holding_updates"))
        self.post(tool="ask_decision", referenced_thread_ids=[A])
        self.assertEqual(self.end("holding_updates"), "")
        self.wake("result")
        self.post()
        self.assertEqual(self.end("holding_updates"), "")

    def test_an_answer_to_the_user_in_the_thread_is_not_repeated(self):
        self.hook("record_event.py", "cse_a", hook_event_name="UserPromptSubmit", prompt=f'<wake reason="mention"><project><thread ts="{A}"><message trigger="true" from="human" trust="principal" id="cmsg_1">なぜ？</message></thread></project></wake>')
        self.wake("result")
        self.assertEqual(self.end(), "")
        self.wake("result")
        self.assertIn(A, self.end("holding_updates"))


if __name__ == "__main__":
    unittest.main()
