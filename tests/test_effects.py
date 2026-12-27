import json
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

import test_check_remarks as base
from test_check_remarks import CARD, PLUGIN, POST, events

import effects

HOOKS = PLUGIN / "hooks"
QUESTION = "「検索」の PR 12 を main にマージしますか？"


class Effects(unittest.TestCase):
    """hook を実際に動かし、停止と、その後の結果を読む。動かし方は test_check_remarks.py と同じ。"""

    machine, cli = base.Remarks.machine, base.Remarks.cli

    def setUp(self):
        base.Remarks.setUp(self)
        self.cli(self.c, "remark", "範囲", "指摘")  # 確認の依頼が、過去の指摘との照合で止まる

    def hook(self, name, event="PreToolUse", tool=CARD, given=None, env=None, **data):
        env = env or self.a
        data = {"hook_event_name": event, "cwd": str(self.root), "session_id": env["CLAUDE_CODE_REMOTE_SESSION_ID"], "tool_name": tool, "tool_input": given or {}, **data}
        r = subprocess.run([sys.executable, str(HOOKS / f"{name}.py")], input=json.dumps(data), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertIn(r.returncode, (0, 2) if name == "check_reply_shape" else (0,), r.stderr)
        return '"deny"' in r.stdout or r.returncode == 2

    def done(self, tool=CARD, given=None, event="PostToolUse", **data):
        self.hook("record_event", event, tool, given, **data)

    def details(self, hook=None, env=None):
        with mock.patch.dict(os.environ, env or self.a, clear=True):
            return effects.details(events.db_path(), hook)[0]

    def row(self, hook):
        with mock.patch.dict(os.environ, self.b, clear=True):
            return next(r for r in effects.report(events.db_path())[0] if r["hook"] == hook)

    def test_a_card_that_was_corrected(self):
        self.assertTrue(self.hook("check_remarks", given={"question": QUESTION}))
        self.assertEqual(self.details()[0]["result"], "waiting")
        self.done(given={"question": QUESTION.replace("マージしますか", "今すぐマージしますか")})
        found = self.details(env=self.b)  # ほかのスレッドからも読める
        self.assertEqual([(d["hook"], d["name"], d["operation"], d["result"], d["asked"]) for d in found], [("check_remarks", "cse_a", CARD, "changed", None)])
        self.assertIn(QUESTION, found[0]["before"])
        self.assertIn("今すぐ", found[0]["after"])
        self.assertEqual(len(found[0]["changes"]), 1)
        self.assertIn("今すぐ", found[0]["changes"][0][1])
        self.assertGreaterEqual(found[0]["ms"], 0)
        r = self.row("check_remarks")
        self.assertEqual((r["stops"], r["changed"], r["same"], r["none"], r["waiting"]), (1, 1, 0, 0, 0))

    def test_a_card_that_was_sent_unchanged_is_saved_for_every_hook_that_stopped_it(self):
        post = {"text": "検索の受け入れをお願いします。", "update_type": "needs_you"}
        self.assertTrue(self.hook("check_remarks", tool=POST, given=post))
        self.done(POST, post)
        self.done(POST, post)  # 2 回目は、もう数えない
        for hook in ("check_pending", "check_remarks"):
            r = self.row(hook)
            self.assertEqual((r["stops"], r["changed"], r["same"]), (1, 0, 1), hook)
        self.assertEqual(list((self.root / "cse_a").glob("stops/*")), [])

    def test_another_operation_is_not_the_corrected_one(self):
        self.assertTrue(self.hook("check_claims", tool="Bash", given={"command": "git commit -m 検索の改善"}))
        self.done("Bash", {"command": "ls -la /var/log"})
        self.done(POST, {"text": "git commit -m 検索の改善"})
        self.assertEqual(self.details()[0]["result"], "waiting")
        with mock.patch.object(effects, "WINDOW", 0):
            self.assertEqual(self.details()[0]["result"], "none")

    def test_another_question_is_not_the_corrected_one(self):
        options = [{"label": "はい", "consequence": "進める"}, {"label": "いいえ", "consequence": "進めない"}]
        self.assertTrue(self.hook("check_remarks", given={"question": QUESTION, "options": options}))
        self.done(given={"question": "通知の宛先は、全員と担当者のどちらにしますか？", "options": options})
        self.assertEqual(self.details()[0]["result"], "waiting")
        self.done(given={"question": "「検索」の PR 12 を main にマージしますか？差分は、並び替えの追加だけです。", "options": options})
        self.assertEqual(self.details()[0]["result"], "changed")

    def test_the_operation_a_hook_asked_for(self):
        command = {"command": "git commit -m 検索の改善"}
        self.assertTrue(self.hook("check_claims", tool="Bash", given=command))
        self.done("mcp__plugin_agent-coordinator_agent-coordinator__claims")
        self.done("Bash", command)
        self.assertEqual((self.details()[0]["result"], self.details()[0]["asked"]), ("same", False))
        self.hook("check_claims", tool="Bash", given=command, env=self.b)
        self.done("mcp__plugin_agent-coordinator_agent-coordinator__claim", {"target": "検索"}, env=self.b)
        self.done("Bash", command, env=self.b)
        r = self.row("check_claims")
        self.assertEqual((r["stops"], r["same"], r["asked"]), (2, 2, 1))

    def test_the_text_of_files_and_pages_is_not_saved(self):
        given = {"file_path": "/work/a.md", "content": "SECRET 1"}
        self.assertTrue(self.hook("check_claims", tool="Write", given=given))
        self.done("Write", {**given, "content": "SECRET 2 はまったく別の内容"})
        d = self.details()[0]
        self.assertEqual((d["result"], d["before"], d["after"]), ("changed", "/work/a.md", "/work/a.md"))
        self.assertTrue(self.hook("check_claims", tool="mcp__x__publish_version", given={"title": "検索", "content": "SECRET 3"}, env=self.b))
        self.assertEqual(self.details()[0]["before"], "title：検索")
        script = "cat > a.txt <<'EOF'\nSECRET 4\nEOF\ngit commit -m 追加"
        c = self.machine("cse_d")
        self.assertTrue(self.hook("check_claims", tool="Bash", given={"command": script}, env=c))
        self.assertNotIn("SECRET", "".join(p.read_text(encoding="utf-8") for p in self.root.glob("cse_*/stops/*/*")))
        self.done("Bash", {"command": script.replace("SECRET 4", "SECRET 5")}, env=c)
        d = self.details()[0]
        self.assertEqual((d["name"], d["result"]), ("cse_d", "changed"))
        self.assertIn("git commit -m 追加", d["before"])
        self.assertNotIn("SECRET", str([r["summary"] for f in (self.root / "library").rglob("*.db") for r in events.read(f) if r["kind"].startswith("hook_")]))

    def test_long_requests_are_compared_in_full(self):
        long = "手順を更新する。" * 2000
        with mock.patch.dict(os.environ, self.a, clear=True):
            data = {"hook_event_name": "PostToolUse", "cwd": str(self.root), "session_id": "s", "tool_name": "mcp__x__start_remote_control", "tool_input": {"instructions": long}}
            effects.stopped(data, "check_handoff")
            effects.after({**data, "tool_input": {"instructions": long + "過去の指摘"}})
        d = self.details("check_handoff")[0]
        self.assertEqual(d["result"], "changed")
        self.assertLessEqual(len(d["before"]), effects.TEXT_MAX)

    def test_what_an_ended_conversation_left_is_removed(self):
        self.hook("check_remarks", given={"question": QUESTION})
        left = next((self.root / "cse_a").glob("stops/*/*"))
        os.utime(left, (1, 1))
        self.hook("check_remarks", given={"question": "別の質問ですか？"}, session_id="t")
        self.assertFalse(left.exists())
        self.assertEqual(len(list((self.root / "cse_a").glob("stops/*/*"))), 1)

    def test_every_hook_that_stops_saves_it(self):
        stops = {p.stem for p in HOOKS.glob("*.py") if '"deny"' in p.read_text(encoding="utf-8") or "stop_hook_active" in p.read_text(encoding="utf-8")}
        self.assertEqual(stops - set(effects.HOOKS), set())
        self.assertEqual({h for h in effects.HOOKS if not (HOOKS / f"{h}.py").exists()}, set())
        for name in stops:
            self.assertRegex((HOOKS / f"{name}.py").read_text(encoding="utf-8"), r"effects\.stopped\(|save_stop\(", name)
        who = {"agent_type": "agent-coordinator:coordinator"}
        cases = [("check_agent_call", "Agent", {"prompt": "調べる"}), ("check_artifact_read", "Artifact", {"action": "read"}),
                 ("check_write", "Write", {"file_path": "/work/a.md"}), ("check_git_write", "Bash", {"command": "git push"}),
                 ("check_remarks", CARD, {"question": QUESTION}), ("check_remarks", POST, {"update_type": "needs_you", "text": "確認してください"}),
                 ("check_handoff", "mcp__x__start_remote_control", {"instructions": "更新"})]
        for name, tool, given in cases:
            self.assertTrue(self.hook(name, tool=tool, given=given, **(who if name not in ("check_remarks", "check_handoff") else {})), name)
        self.assertTrue(self.hook("check_claims", tool="Bash", given={"command": "git push"}))
        note = '<webhook-payload>{"event":"comment","thread":"12345678-abcd","slug":"12345678-efgh"}</webhook-payload>'
        self.hook("check_notices", "PostToolUse", "ReadNotifications", tool_response=note)
        self.assertTrue(self.hook("check_notices", tool="Bash", given={"command": "ls"}))
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        mark = self.root / ".git/agent-coordinator/approval-pending/a"
        mark.parent.mkdir(parents=True)
        mark.write_text("")
        self.assertTrue(self.hook("check_reply_shape", "Stop", last_assistant_message="完了", **who))
        self.done(event="Stop", last_assistant_message="完了", stop_hook_active=False)  # 止まった返信そのもの
        self.done(event="Stop", last_assistant_message="https://github.com/a/b/pull/1", stop_hook_active=True)
        self.assertEqual({d["hook"] for d in self.details()}, set(effects.HOOKS))
        self.assertEqual(self.details("check_reply_shape")[0]["result"], "changed")

    def test_a_failure_of_saving_does_not_change_the_hook(self):
        blocker = self.root / "file"
        blocker.write_text("x")
        broken = {**self.a, "CLAUDE_PLUGIN_DATA": str(blocker / "x"), "AGENT_COORDINATOR_DATA": str(blocker / "y")}
        self.assertTrue(self.hook("check_git_write", tool="Bash", given={"command": "git push"}, env=broken, agent_type="agent-coordinator:coordinator"))
        self.done("Bash", {"command": "git push"}, env=broken)
        self.done("Bash", None)
        self.hook("record_event", "PostToolUse", "Bash", tool_input="壊れた入力")

    def test_the_list_and_the_details_as_text(self):
        out = self.cli(self.a, "effects")
        for hook in effects.HOOKS:
            self.assertRegex(out, rf"(?m)^{hook}\t[^\t]+\t0\t0\t0\t0\t0\t")
        self.hook("check_remarks", given={"question": QUESTION})
        self.done(given={"question": QUESTION + "差分は 2 件"})
        self.assertRegex(self.cli(self.b, "effects"), r"(?m)^check_remarks\t過去の指摘との照合\t1\t1\t0\t0\t0\t-\t\d+\t\d+$")
        out = self.cli(self.b, "effects", "check_remarks")
        self.assertIn("内容を直して送り直した", out)
        self.assertIn("止める前：question：" + QUESTION, out)
        self.assertTrue(re.search(r"変わった箇所：「.*」から「.*差分は 2 件.*」", out), out)
        self.assertIn("止めた操作 0 件", self.cli(self.b, "effects", "check_write"))
        self.assertIn("check_remarks", self.cli(self.b, "effects", "ない", code=1))

    def test_stops_are_not_counted_as_operations(self):
        self.hook("check_remarks", given={"question": QUESTION})
        self.done(given={"question": QUESTION})
        with mock.patch.dict(os.environ, self.a, clear=True):
            self.assertEqual(events.totals(events.db_path())["threads"][0]["count"], 1)


if __name__ == "__main__":
    unittest.main()
