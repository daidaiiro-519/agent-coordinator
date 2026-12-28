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

URL = "https://github.com/example/shop/pull/12"


def run(message, agent_type="agent-coordinator:coordinator", **extra):
    err = io.StringIO()
    raw = json.dumps({"hook_event_name": "Stop", "agent_type": agent_type, "last_assistant_message": message, **extra})
    return hook.check({}, raw, err), err.getvalue()


class CheckReplyShape(unittest.TestCase):
    def test_replies_without_a_pending_approval_pass(self):
        for message in (f"検索画面を直しました。\n{URL}", "承認をお願いします。", f"承認は要りません。\n{URL}"):
            self.assertEqual(run(message), (0, ""))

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

    def test_pending_without_the_pull_request_first_is_blocked(self):
        code, err = run("csv-reader ができました。マージしてよいですか。", cwd=self.tmp.name)
        self.assertEqual(code, 2)
        self.assertIn("csv-reader", err)
        self.assertIn("PR の URL", err)
        self.assertIn("変更の要点", err)
        self.assertEqual(run(f"承認をお願いします。\n{URL}", cwd=self.tmp.name)[0], 2)

    def test_pending_with_the_pull_request_first_passes_and_is_marked_asked(self):
        self.assertEqual(run(f"\n[検索画面の修正]({URL})\n承認をお願いします。", cwd=self.tmp.name), (0, ""))
        self.assertTrue((self.dir / "csv-reader.asked").exists())
        self.assertEqual(run("別の質問への答えです。", cwd=self.tmp.name), (0, ""))

    def test_pending_is_ignored_for_other_roles_and_rewrites(self):
        self.assertEqual(run("できました。", agent_type="agent-coordinator:thread", cwd=self.tmp.name), (0, ""))
        self.assertEqual(run("できました。", stop_hook_active=True, cwd=self.tmp.name), (0, ""))

    def test_an_approval_asked_in_the_rewritten_reply_is_not_asked_again(self):
        self.assertEqual(run("できました。", cwd=self.tmp.name)[0], 2)
        self.assertEqual(run(f"{URL} の承認をお願いします。", stop_hook_active=True, cwd=self.tmp.name), (0, ""))
        self.assertEqual(run("別の質問への答えです。", cwd=self.tmp.name), (0, ""))


if __name__ == "__main__":
    unittest.main()
