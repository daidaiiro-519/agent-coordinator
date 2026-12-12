import importlib.util
import json
import pathlib
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/check_artifact_read.py"
spec = importlib.util.spec_from_file_location("check_artifact_read", SCRIPT)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def call(agent_type, tool="Artifact", action="read", **extra):
    return hook.decide(json.dumps({"agent_type": agent_type, "tool_name": tool, "tool_input": {"action": action, **extra}}))


class CheckArtifactRead(unittest.TestCase):
    def test_coordinator_read_is_denied(self):
        out = call("agent-coordinator:coordinator")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("スレッドに頼み", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_coordinator_read_with_path_is_denied(self):
        self.assertIsNotNone(call("agent-coordinator:coordinator", path="index.html"))

    def test_coordinator_publish_is_allowed(self):
        self.assertIsNone(call("agent-coordinator:coordinator", action="publish"))

    def test_thread_and_other_sessions_may_read(self):
        self.assertIsNone(call("agent-coordinator:thread"))
        self.assertIsNone(call(None))

    def test_other_tools_and_bad_input_are_ignored(self):
        self.assertIsNone(call("agent-coordinator:coordinator", tool="Bash"))
        self.assertIsNone(hook.decide("not json"))
        self.assertIsNone(hook.decide("[]"))


if __name__ == "__main__":
    unittest.main()
