import importlib.util
import io
import json
import pathlib
import subprocess
import tempfile
import unittest

HOOK = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/check_reply_shape.py"
spec = importlib.util.spec_from_file_location("check_reply_shape", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

URL = "https://claude.ai/artifact/abc123"


def run(message, agent_type="agent-coordinator:coordinator", **extra):
    err = io.StringIO()
    raw = json.dumps({"hook_event_name": "Stop", "agent_type": agent_type, "last_assistant_message": message, **extra})
    return hook.check({}, raw, err), err.getvalue()


class CheckReplyShape(unittest.TestCase):
    def test_location_on_first_line_passes(self):
        self.assertEqual(run(f"{URL}\n承認をお願いします。")[0], 0)
        self.assertEqual(run(f"\n\n{URL}\n承認をお願いします。")[0], 0)
        self.assertEqual(run("https://claude.ai/code/artifact/0a1b\n承認をお願いします。")[0], 0)
        self.assertEqual(run("/tmp/job/approval-1.html\n承認をお願いします。")[0], 0)

    def test_location_on_a_later_line_is_blocked(self):
        code, err = run(f"承認をお願いします。\n{URL}")
        self.assertEqual(code, 2)
        self.assertIn("先頭の 1 行", err)
        self.assertIn("2 行目から", err)
        self.assertEqual(run("結果です。承認が要ります。\n\n/tmp/approval.html")[0], 2)

    def test_replies_without_both_parts_pass(self):
        self.assertEqual(run(f"図はここです。\n{URL}"), (0, ""))
        self.assertEqual(run("承認をお願いします。"), (0, ""))
        self.assertEqual(run("承認が要る件の画面は後で作ります。\nreport.html"), (0, ""))

    def test_rewrite_in_progress_passes(self):
        self.assertEqual(run(f"承認をお願いします。\n{URL}", stop_hook_active=True), (0, ""))

    def test_only_the_coordinator_is_checked(self):
        self.assertEqual(run(f"承認をお願いします。\n{URL}", agent_type="agent-coordinator:thread"), (0, ""))
        self.assertEqual(run(f"承認をお願いします。\n{URL}", agent_type=None), (0, ""))

    def test_unreadable_input_does_not_block(self):
        for raw in ["{not json", "", "[]", "null", '{"agent_type": "agent-coordinator:coordinator"}',
                    '{"agent_type": "agent-coordinator:coordinator", "last_assistant_message": 5}']:
            with self.subTest(raw=raw):
                err = io.StringIO()
                self.assertEqual(hook.check({}, raw, err), 0)
                self.assertEqual(err.getvalue(), "")


class PendingApproval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        subprocess.run(["git", "init", "-q", self.tmp.name], check=True)
        self.dir = pathlib.Path(self.tmp.name) / ".git" / "agent-coordinator" / "approval-pending"
        self.dir.mkdir(parents=True)
        (self.dir / "csv-reader").write_text("")

    def test_pending_without_location_is_blocked(self):
        code, err = run("csv-reader ができました。マージしてよいですか。", cwd=self.tmp.name)
        self.assertEqual(code, 2)
        self.assertIn("csv-reader", err)
        self.assertIn("approval-screen", err)

    def test_pending_with_location_first_passes_and_is_marked_asked(self):
        self.assertEqual(run(f"{URL}\n承認をお願いします。", cwd=self.tmp.name), (0, ""))
        self.assertTrue((self.dir / "csv-reader.asked").exists())
        self.assertEqual(run("別の質問への答えです。", cwd=self.tmp.name), (0, ""))

    def test_pending_is_ignored_for_other_roles_and_rewrites(self):
        self.assertEqual(run("できました。", agent_type="agent-coordinator:thread", cwd=self.tmp.name), (0, ""))
        self.assertEqual(run("できました。", stop_hook_active=True, cwd=self.tmp.name), (0, ""))


if __name__ == "__main__":
    unittest.main()
