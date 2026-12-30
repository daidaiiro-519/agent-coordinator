import importlib.util
import json
import os
import pathlib
import unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/check_agent_call.py"
spec = importlib.util.spec_from_file_location("check_agent_call", SCRIPT)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def call(role, tool="Agent"):
    with mock.patch.dict(os.environ, {"AGENT_COORDINATOR_ROLE": role, "CLAUDE_CODE_PROJECTS_SESSION": ""}):
        return hook.decide(json.dumps({"tool_name": tool, "tool_input": {"prompt": "src を調べて"}}))


class CheckAgentCall(unittest.TestCase):
    def test_coordinator_agent_call_is_denied(self):
        out = call("coordinator")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNotNone(call("coordinator", tool="Task"))  # 前の名前
        self.assertIn("thread.py start", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_thread_and_other_sessions_may_call(self):
        self.assertIsNone(call("thread"))
        self.assertIsNone(call(""))

    def test_other_tools_are_allowed(self):
        self.assertIsNone(call("coordinator", tool="Bash"))

    def test_broken_input_is_allowed(self):
        self.assertIsNone(hook.decide("{"))
        self.assertIsNone(hook.decide("[]"))


if __name__ == "__main__":
    unittest.main()
