import importlib.util
import json
import pathlib
import tempfile
import unittest

HOOK = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/write_report.py"
spec = importlib.util.spec_from_file_location("write_report", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def raw(message, agent_type="agent-coordinator:thread", tool="SendMessage"):
    return json.dumps({"agent_type": agent_type, "tool_name": tool, "tool_input": {"to": "coordinator", "message": message}})


class WriteReport(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.job = pathlib.Path(self._tmp.name) / "job"
        self.env = {"CLAUDE_JOB_DIR": str(self.job)}
        self.report = self.job / "tmp" / "report.md"

    def test_writes_message_and_creates_folder(self):
        hook.write(self.env, raw("報告です。\n承認の証拠"))
        self.assertEqual(self.report.read_text(encoding="utf-8"), "報告です。\n承認の証拠")

    def test_overwrites_previous_report(self):
        hook.write(self.env, raw("1 回目"))
        hook.write(self.env, raw("2 回目"))
        self.assertEqual(self.report.read_text(encoding="utf-8"), "2 回目")

    def test_thread_found_by_env_too(self):
        hook.write({**self.env, "AGENT_COORDINATOR_ROLE": "thread"}, raw("x", agent_type=None))
        self.assertTrue(self.report.exists())

    def test_other_roles_tools_and_missing_job_dir_write_nothing(self):
        hook.write(self.env, raw("x", agent_type="agent-coordinator:coordinator"))
        hook.write(self.env, raw("x", tool="Bash"))
        hook.write({}, raw("x"))
        self.assertFalse(self.job.exists())

    def test_unreadable_input_and_failed_write_do_not_raise(self):
        for text in ["{not json", "", "[]", "null", json.dumps({"agent_type": "agent-coordinator:thread", "tool_name": "SendMessage", "tool_input": {"message": {"a": 1}}})]:
            hook.write(self.env, text)
        self.assertFalse(self.job.exists())
        blocker = pathlib.Path(self._tmp.name) / "file"
        blocker.write_text("x")
        hook.write({"CLAUDE_JOB_DIR": str(blocker)}, raw("x"))


if __name__ == "__main__":
    unittest.main()
