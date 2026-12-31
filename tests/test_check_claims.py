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
HOOK, THREAD, RECORD = PLUGIN / "hooks/check_claims.py", PLUGIN / "scripts/thread.py", PLUGIN / "hooks/record_event.py"
sys.path.insert(0, str(PLUGIN / "scripts"))
sys.path.insert(0, str(PLUGIN / "hooks"))
import check_claims  # noqa: E402
import events  # noqa: E402

ASK = '<wake reason="mention"> <project id="chan_1"> <thread ts="{}"> <message trigger="true" from="human" trust="principal">検索画面のボタンを大きくして</message>'


class Claims(unittest.TestCase):
    """Claude Projects のクラウド。スレッドごとにマシンが分かれ、ライブラリだけを共有する。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        (self.root / "library").mkdir()
        self.a, self.b, self.c = (self.machine(n) for n in ("cse_a", "cse_b", "cse_c"))

    def machine(self, name, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("AGENT_COORDINATOR_DATA", "AGENT_COORDINATOR_THREAD", "AGENT_COORDINATOR_ROLE")}
        return {**env, "CLAUDE_CODE_PROJECTS_SESSION": "1", "CLAUDE_CODE_REMOTE": "true", "AGENT_COORDINATOR_LIBRARY": str(self.root / "library"),
                "CLAUDE_PLUGIN_DATA": str(self.root / name), "CLAUDE_CODE_REMOTE_SESSION_ID": name, "CLAUDE_CODE_SESSION_ID": "s-" + name, **extra}

    def cli(self, env, *args, code=0, cwd=None):
        r = subprocess.run([sys.executable, str(THREAD), *args], env=env, cwd=cwd or self.root, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, code, r.stderr)
        return r.stdout + r.stderr

    def hook(self, env, event, hook=HOOK, raw=None, **data):
        data = {"cwd": str(self.root), "session_id": env["CLAUDE_CODE_SESSION_ID"], "hook_event_name": event, **data}
        r = subprocess.run([sys.executable, str(hook)], input=raw if raw is not None else json.dumps(data), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout else None

    def ask(self, env, thread="cmsg_X", prompt=None):
        out = self.hook(env, "UserPromptSubmit", prompt=prompt or ASK.format(thread))
        return out and out["additionalContext"]

    def edit(self, env, tool="Write", **given):
        out = self.hook(env, "PreToolUse", tool_name=tool, tool_input=given or {"file_path": "/repo/a.py"})
        return out and out["permissionDecision"]

    def test_only_a_commit_or_a_push_is_a_change(self):
        for command in ("git commit -m x", "git -C /repo commit", "git -c user.name=a push origin x", "cd a && git push", "git --no-pager commit"):
            self.assertTrue(check_claims.changes({"tool_name": "Bash", "tool_input": {"command": command}}), command)
        for command in ("git stash push", "git log --grep commit", "git show HEAD:commit", "git status"):
            self.assertFalse(check_claims.changes({"tool_name": "Bash", "tool_input": {"command": command}}), command)

    def test_a_request_shows_what_other_threads_are_changing(self):
        self.assertIsNone(self.ask(self.b))  # 担当中の作業が無ければ、何も足さない
        self.hook(self.a, "UserPromptSubmit", hook=RECORD, prompt=ASK.format("cmsg_A"))
        self.cli(self.a, "claim", "検索画面", "ボタンの変更")
        text = self.ask(self.b)
        self.assertIn("対象「検索画面」、内容「ボタンの変更」、スレッド cmsg_A、開始 ", text)
        self.assertNotIn(check_claims.MINE, text)
        self.assertIsNone(self.ask(self.b))  # 同じ一覧は、繰り返さない
        self.cli(self.c, "claim", "一覧画面", "並べ替え")
        self.assertIn("一覧画面", self.ask(self.b))  # 一覧が変われば、また足す
        own = self.ask(self.a)
        self.assertIn(check_claims.MINE, own)
        self.assertLess(own.index("一覧画面"), own.index("検索画面"))

    def test_notices_are_not_requests(self):
        self.cli(self.a, "claim", "検索画面", "ボタンの変更")
        for text in ("<system-reminder>知らせ</system-reminder>", '<wake reason="external-event"> <event source="github">', "[SYSTEM NOTIFICATION]"):
            self.assertIsNone(self.ask(self.b, prompt=text), text)
        self.assertIsNotNone(self.ask(self.b, prompt="<coordinator-relay> <relay from=\"coordinator\">検索画面を直して"))

    def test_the_second_thread_is_told_at_once_when_it_claims(self):
        self.assertNotIn("ほかのスレッド", self.cli(self.a, "claim", "検索画面", "ボタンの変更"))
        text = self.cli(self.b, "claim", "検索画面", "色の変更")
        self.assertIn("対象「検索画面」、内容「ボタンの変更」", text)
        self.assertNotIn("色の変更", text)
        self.assertIn("担当中の対象", self.cli(self.a, "claim", "検索画面", "ボタンの変更"))
        self.assertIn("担当中の作業 2 件", self.cli(self.c, "claims"))

    def test_the_first_change_without_a_claim_is_stopped_once(self):
        self.assertIsNone(self.edit(self.a, file_path=str(pathlib.Path(tempfile.gettempdir()) / "x")))
        self.assertIsNone(self.edit(self.a, "Bash", command="git status; echo commit"))
        self.assertIsNone(self.edit(self.a, "Bash", command="ls"))
        self.assertEqual(self.edit(self.a), "deny")
        self.assertEqual(self.edit(self.b, "Bash", command="cd x && git -C y commit -m z"), "deny")
        self.assertEqual(self.edit(self.c, "mcp__x__publish_files", files=[]), "deny")
        self.cli(self.a, "claim", "検索画面", "ボタンの変更")
        self.assertIsNone(self.edit(self.a))

    def test_a_thread_that_has_claimed_before_is_reminded_without_a_stop(self):
        self.cli(self.a, "claim", "検索画面", "ボタンの変更")
        self.cli(self.a, "claim", "--end")
        out = self.hook(self.a, "PreToolUse", tool_name="Write", tool_input={"file_path": "/repo/a.py"})
        self.assertEqual(out, {"hookEventName": "PreToolUse", "additionalContext": check_claims.NEXT})
        self.assertIsNone(self.hook(self.a, "PreToolUse", tool_name="Write", tool_input={"file_path": "/repo/b.py"}))  # 続けては促さない
        self.assertEqual(self.edit(self.b), "deny")  # 保存したことの無い会話

    def test_the_same_response_is_stopped_and_a_later_change_passes(self):
        data = {"cwd": str(self.root), "session_id": "s", "hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": {"file_path": "/repo/a"}}
        with mock.patch.dict(os.environ, self.a, clear=True), mock.patch.object(events.time, "time", lambda: 1_800_000_000.0):
            deny = lambda wait: check_claims.answer(data, os.environ, 1_800_000_000.0 + wait) is not None
            self.assertEqual([deny(0), deny(1), deny(5)], [True, True, False])

    def test_finished_work_and_closed_threads_leave_the_list(self):
        self.hook(self.a, "UserPromptSubmit", hook=RECORD, prompt=ASK.format("cmsg_A"))
        self.cli(self.a, "claim", "検索画面", "ボタンの変更")
        self.cli(self.a, "claim", "一覧画面", "並べ替え")
        key = next(l for l in self.cli(self.a, "claims").splitlines() if "一覧画面" in l).split("番号 ")[1].split("（")[0]
        self.assertIn("1 件", self.cli(self.a, "claim", "--end", key))
        self.assertIn("無い", self.cli(self.a, "claim", "--end", key, code=1))
        self.cli(self.b, "claim", "設定画面", "文言")
        self.cli(self.c, "claim", "ログイン", "文言")
        closed = dict(tool_name="mcp__hearthbot__set_thread_resolved")
        self.hook(self.b, "PostToolUse", **closed, tool_input={"resolved": False})
        self.assertIn("担当中の作業 3 件", self.cli(self.c, "claims"))
        self.hook(self.b, "PostToolUse", **closed, tool_input={"resolved": True})  # 自分のスレッドを閉じる
        self.hook(self.c, "PostToolUse", **closed, tool_input={"resolved": True, "thread_id": "cmsg_A"})  # 別のスレッドを閉じる
        text = self.cli(self.c, "claims")
        self.assertIn("担当中の作業 1 件", text)
        self.assertIn("ログイン", text)

    def test_a_long_list_keeps_the_newest(self):
        with mock.patch.dict(os.environ, self.a, clear=True):
            for n in range(40):
                events.save_claim(None, "s", f"対象{n:02}", "あ" * 190)
        text = self.ask(self.b)
        self.assertLess(len(text), 9000)
        self.assertIn("対象39", text)
        self.assertNotIn("対象00", text)
        self.assertIn("ツール claims で読む", text)

    def test_on_one_machine(self):
        local = {k: v for k, v in self.a.items() if k not in ("CLAUDE_CODE_PROJECTS_SESSION", "CLAUDE_CODE_REMOTE", "CLAUDE_CODE_REMOTE_SESSION_ID")}
        self.assertIsNone(self.edit(local))  # スレッドでない、普通の会話
        one = {**local, "AGENT_COORDINATOR_ROLE": "thread", "AGENT_COORDINATOR_THREAD": "search"}
        two = {**one, "AGENT_COORDINATOR_THREAD": "list", "CLAUDE_CODE_SESSION_ID": "s-two"}
        self.assertEqual(self.edit(one), "deny")
        self.cli(one, "claim", "検索画面", "ボタンの変更")
        self.assertIsNone(self.edit(one))
        self.assertIn("スレッド search", self.ask(two, prompt="検索画面を直して"))
        with mock.patch.dict(os.environ, two, clear=True):
            events.record_here(kind="thread_merge", thread="search", role="coordinator")
        self.assertIn("担当中の作業 0 件", self.cli(two, "claims"))

    def test_the_coordinator_is_never_asked_for_a_claim(self):
        boss = {**self.a, "CLAUDE_CODE_PROJECTS_SESSION": "", "CLAUDE_CODE_REMOTE": "", "AGENT_COORDINATOR_ROLE": "coordinator"}
        self.assertIsNone(self.hook(boss, "PreToolUse", tool_name="Write", tool_input={"file_path": "/repo/a.py"}))

    def test_broken_input_never_stops_the_work(self):
        for raw in ("", "{", "[]", "null"):
            self.assertIsNone(self.hook(self.a, "PreToolUse", raw=raw))
        blocker = self.root / "file"
        blocker.write_text("x")
        self.assertIsNone(self.edit({**self.a, "AGENT_COORDINATOR_DATA": str(blocker / "x")}))

    def card(self, env, n, question="マージしますか？"):
        self.hook(env, "PostToolUse", hook=RECORD, tool_name="mcp__hearthbot__request_decision", tool_input={"question": question}, tool_response=[{"type": "text", "text": json.dumps({"message_id": f"cmsg_card{n}"})}])

    def waiting(self, env):
        out = self.cli(env, "claims")
        return out.split("回答の無いカード")[1].strip().splitlines()[1:] if "回答の無いカード" in out else []

    def test_an_unanswered_card_stays_listed_once_whatever_the_thread_does_next(self):
        self.ask(self.a, "cmsg_A")
        self.hook(self.a, "UserPromptSubmit", hook=RECORD, prompt=ASK.format("cmsg_A"))
        self.card(self.a, 1)
        self.card(self.a, 1)  # hook が 2 回動いても、1 件
        self.hook(self.a, "PostToolUse", hook=RECORD, tool_name="mcp__hearthbot__update_progress_checklist", tool_input={"text": "✱ 検証中"}, tool_response="ok")
        self.hook(self.a, "Stop", hook=RECORD)
        lists = [self.waiting(env) for env in (self.a, self.b, self.c) for _ in range(3)]
        self.assertEqual(len(lists[0]), 1)
        self.assertIn("質問「マージしますか？」、スレッド cmsg_A", lists[0][0])
        self.assertIn("#cmsg_A/cmsg_card1", lists[0][0])
        self.assertTrue(all(found == lists[0] for found in lists))  # どのスレッドから何回読んでも、同じ

    def test_an_answer_a_withdrawal_and_a_resolved_thread_end_the_card(self):
        for n in (1, 2, 3, 4):
            self.card(self.a, n)
        self.card(self.b, 5)
        wake = ('<wake reason="{}" current-time="2026-12-29T03:04:47Z">\n  <project id="chan_1" type="project">\n    <thread ts="cmsg_A">\n      <message trigger="true" from="human" trust="principal">Chose &#34;残す&#34; on the decision card</message>\n'
                "    </thread>\n  </project>\n  <system-note>decision_id=cmsg_card{}</system-note>\n  <system-note>option=A</system-note>\n  <system-note>option_index=0</system-note>\n</wake>\n")  # 実際の通知と同じ形
        self.hook(self.a, "UserPromptSubmit", hook=RECORD, prompt=wake.format("mention", 1))  # 回答の知らせではない
        self.assertEqual(len(self.waiting(self.c)), 5)
        self.hook(self.a, "UserPromptSubmit", hook=RECORD, prompt=wake.format("decision-chosen", 1))
        self.hook(self.a, "PostToolUse", hook=RECORD, tool_name="mcp__hearthbot__close_decision", tool_input={"message_id": "cmsg_card2"}, tool_response="ok")
        self.assertEqual(len(self.waiting(self.c)), 3)
        self.hook(self.a, "PostToolUse", hook=RECORD, tool_name="mcp__hearthbot__set_thread_resolved", tool_input={"resolved": True}, tool_response="ok")
        self.assertEqual(len(self.waiting(self.c)), 1)
        self.card(self.a, 1)  # 回答の後に同じ行が足されても、戻らない
        self.assertEqual(len(self.waiting(self.c)), 1)


if __name__ == "__main__":
    unittest.main()
