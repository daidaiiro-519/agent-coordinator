"""hook が見分ける役割（hooks/role.py）と、役割ごとの判定。"""
import json, pathlib, sys, unittest

HOOKS = pathlib.Path(__file__).resolve().parent.parent / "plugins" / "agent-coordinator" / "hooks"
sys.path.insert(0, str(HOOKS))
import check_git_write, check_write, role


class Role(unittest.TestCase):
    def test_claude_code_roles_come_from_the_agent_type(self):
        self.assertEqual(role.of({"agent_type": "agent-coordinator:coordinator"}, {}), "coordinator")
        self.assertEqual(role.of({"agent_type": "agent-coordinator:thread"}, {}), "thread")
        self.assertIsNone(role.of({"agent_type": "general-purpose", "session_id": "s"}, {}))

    def test_a_thread_is_known_by_the_environment(self):
        self.assertEqual(role.of({"session_id": "s"}, {"AGENT_COORDINATOR_ROLE": "thread"}), "thread")
        self.assertEqual(check_git_write.role_of({"AGENT_COORDINATOR_ROLE": "thread"}, {"session_id": "s"}), "thread")

    def test_a_session_with_no_role_is_left_alone(self):
        for tool_input in ({"file_path": "/repo/src/a.py"}, {}, None, {"file_path": 1}):
            self.assertIsNone(check_write.decide(json.dumps({"session_id": "s", "tool_name": "Write", "tool_input": tool_input}), {}))

    def test_a_write_without_a_path_does_not_stop_the_coordinator(self):
        for tool_input in ({}, None, {"file_path": 1}):
            self.assertIsNone(check_write.decide(json.dumps({"agent_type": "agent-coordinator:coordinator", "tool_name": "Write", "tool_input": tool_input}), {}))


if __name__ == "__main__":
    unittest.main()
