import importlib.util
import json
import pathlib
import subprocess
import unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/scripts/thread.py"
spec = importlib.util.spec_from_file_location("thread", SCRIPT)
thread = importlib.util.module_from_spec(spec)
spec.loader.exec_module(thread)

ROOT = "/work/repo"


def row(name, sid, started, cwd=ROOT, **extra):
    return {"name": name, "id": sid[:8], "sessionId": sid, "startedAt": started, "cwd": cwd, "state": "done", **extra}


class Fake:
    """subprocess.run の代わり。呼ばれたコマンドを記録し、決めた出力を返す。"""

    def __init__(self, rows, bg_out="backgrounded · 1234abcd · x\n", after_start=None):
        self.rows = rows
        self.after_start = after_start
        self.bg_out = bg_out
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if cmd[:2] == ["git", "rev-parse"]:
            return subprocess.CompletedProcess(cmd, 0, ROOT + "\n", "")
        if cmd[:2] == ["claude", "agents"]:
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.rows), "")
        if cmd[:2] == ["claude", "--bg"]:
            if self.after_start:
                self.rows = self.rows + [self.after_start]
            return subprocess.CompletedProcess(cmd, 0, self.bg_out, "")
        if cmd[:2] == ["gh", "pr"]:
            return subprocess.CompletedProcess(cmd, 0, "[]", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")


class ThreadCommand(unittest.TestCase):
    def run_main(self, fake, *args):
        with mock.patch.object(thread.subprocess, "run", fake), mock.patch.object(thread.time, "sleep"), \
                mock.patch("sys.stdout") as out, mock.patch("sys.stderr") as err:
            try:
                thread.main(list(args))
                code = 0
            except SystemExit as e:
                code = e.code
        written = "".join(c.args[0] for c in out.write.call_args_list)
        errors = "".join(c.args[0] for c in err.write.call_args_list)
        return code, written, errors

    def test_start_uses_worktree_settings_and_first_line(self):
        fake = Fake([], after_start=row("csv-reader", "s-1", 1))
        code, out, _ = self.run_main(fake, "start", "csv-reader", "agent-coordinator:thread", "sonnet", "目的：CSV を読む")
        self.assertEqual(code, 0)
        bg = [c for c in fake.calls if c[:2] == ["claude", "--bg"]][0]
        self.assertEqual(bg[2:12], ["--agent", "agent-coordinator:thread", "-n", "csv-reader", "--worktree", "csv-reader",
                                    "--model", "sonnet", "--settings", thread.SETTINGS])
        self.assertEqual(json.loads(thread.SETTINGS), {"env": {"CLAUDE_CODE_TASK_LIST_ID": "", "AGENT_COORDINATOR_ROLE": "thread"}})
        self.assertTrue(bg[12].startswith("作業を始める前に、Skill「agent-coordinator:thread-rules」を呼んで"))
        self.assertTrue(bg[12].endswith("目的：CSV を読む"))
        self.assertIn("session: s-1", out)

    def test_start_rejects_bad_name(self):
        fake = Fake([])
        code, _, err = self.run_main(fake, "start", "CSV_reader", "a", "haiku", "x")
        self.assertEqual(code, 1)
        self.assertIn("小文字の英数字をハイフンでつないだ名前", err)
        self.assertFalse([c for c in fake.calls if c[:2] == ["claude", "--bg"]])

    def test_start_rejects_used_name(self):
        fake = Fake([row("csv-reader", "s-1", 1)])
        code, _, err = self.run_main(fake, "start", "csv-reader", "a", "haiku", "x")
        self.assertEqual(code, 1)
        self.assertIn("resume", err)
        self.assertFalse([c for c in fake.calls if c[:2] == ["claude", "--bg"]])

    def test_names_in_other_repositories_are_ignored(self):
        fake = Fake([row("csv-reader", "s-9", 1, cwd="/other/repo")], after_start=row("csv-reader", "s-1", 2))
        code, out, _ = self.run_main(fake, "start", "csv-reader", "a", "haiku", "x")
        self.assertEqual(code, 0)
        self.assertIn("session: s-1", out)

    def test_resume_stopped_thread_by_newest_session_id_without_flags(self):
        fake = Fake([row("csv-reader", "s-old", 1), row("csv-reader", "s-new", 2, cwd=ROOT + "/.claude/worktrees/csv-reader")])
        code, out, _ = self.run_main(fake, "resume", "csv-reader", "続き")
        self.assertEqual(code, 0)
        bg = [c for c in fake.calls if c[:2] == ["claude", "--bg"]][0]
        self.assertEqual(bg, ["claude", "--bg", "--resume", "s-new", "続き"])
        self.assertIn("session: s-new", out)

    def test_resume_refuses_running_thread(self):
        fake = Fake([row("csv-reader", "s-1", 1, pid=42, status="idle")])
        code, _, err = self.run_main(fake, "resume", "csv-reader", "続き")
        self.assertEqual(code, 1)
        self.assertIn("SendMessage", err)
        self.assertFalse([c for c in fake.calls if c[:2] == ["claude", "--bg"]])

    def test_resume_reports_copy(self):
        out_text = "note: session s-1 is already running in the background, so this started a copy as fdf6cda0. `claude attach s-1` opens the original.\n"
        fake = Fake([row("csv-reader", "s-1", 1)], bg_out=out_text)
        code, out, _ = self.run_main(fake, "resume", "csv-reader", "続き")
        self.assertIn("session: fdf6cda0", out)

    def test_resume_unknown_name(self):
        code, _, err = self.run_main(Fake([]), "resume", "nothing", "続き")
        self.assertEqual(code, 1)
        self.assertIn("thread.py list", err)

    def test_list_shows_state_pr_and_report(self):
        fake = Fake([row("csv-reader", "s-1", 1), row("", "s-2", 2)])
        code, out, _ = self.run_main(fake, "list")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("\n"), 1)
        self.assertIn("csv-reader\tdone\ts-1\tPR -\t報告 -", out)

    def test_end_stops_and_removes(self):
        fake = Fake([row("csv-reader", "s-1", 1)])
        code, _, _ = self.run_main(fake, "end", "csv-reader")
        self.assertEqual(code, 0)
        self.assertIn(["claude", "stop", "s-1"], fake.calls)
        self.assertIn(["claude", "rm", "s-1"], fake.calls)

    def test_end_passes_short_id_not_session_id(self):
        sid = "3222bff6-bcd2-4785-9cf2-e20fcaded6ba"
        fake = Fake([row("csv-reader", sid, 1)])
        code, _, _ = self.run_main(fake, "end", "csv-reader")
        self.assertEqual(code, 0)
        self.assertIn(["claude", "stop", "3222bff6"], fake.calls)
        self.assertIn(["claude", "rm", "3222bff6"], fake.calls)
        self.assertNotIn(["claude", "stop", sid], fake.calls)

    def test_end_fails_when_claude_fails(self):
        base = Fake([row("csv-reader", "3222bff6-bcd2", 1)])

        def run(cmd, **kw):
            if cmd[:2] == ["claude", "stop"]:
                return subprocess.CompletedProcess(cmd, 1, "", "No session matching")
            return base(cmd, **kw)
        code, _, err = self.run_main(run, "end", "csv-reader")
        self.assertEqual(code, 1)
        self.assertIn("claude stop <id>", err)

    def test_bad_arguments_print_usage(self):
        code, _, err = self.run_main(Fake([]), "start", "only-name")
        self.assertEqual(code, 1)
        self.assertIn("thread.py start", err)

    def test_outside_git_repository(self):
        def run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 128, "", "fatal")
        code, _, err = self.run_main(run, "list")
        self.assertEqual(code, 1)
        self.assertIn("git のリポジトリの中で実行してください", err)


if __name__ == "__main__":
    unittest.main()
