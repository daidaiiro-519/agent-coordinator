import importlib.util
import json
import os
import pathlib
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/check_agent_call.py"
os.environ.pop("AGENT_COORDINATOR_ROLE", None)  # スレッドの中で動かしても、同じ結果にする
spec = importlib.util.spec_from_file_location("check_agent_call", SCRIPT)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def call(agent_type, tool="Agent"):
    return hook.decide(json.dumps({"agent_type": agent_type, "tool_name": tool, "tool_input": {"prompt": "src を調べて"}}))


class CheckAgentCall(unittest.TestCase):
    def test_coordinator_agent_call_is_denied(self):
        out = call("agent-coordinator:coordinator")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNotNone(call("agent-coordinator:coordinator", tool="Task"))  # 前の名前
        self.assertIn("thread.py start", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_thread_and_other_sessions_may_call(self):
        self.assertIsNone(call("agent-coordinator:thread"))
        self.assertIsNone(call(None))

    def test_other_tools_are_allowed(self):
        self.assertIsNone(call("agent-coordinator:coordinator", tool="Bash"))

    def test_broken_input_is_allowed(self):
        self.assertIsNone(hook.decide("{"))
        self.assertIsNone(hook.decide("[]"))


if __name__ == "__main__":
    unittest.main()
