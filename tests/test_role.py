"""hook が見分ける役割（hooks/role.py）と、役割ごとの判定。"""
import json, pathlib, sys, tempfile, unittest
from unittest import mock

HOOKS = pathlib.Path(__file__).resolve().parent.parent / "plugins" / "agent-coordinator" / "hooks"
sys.path.insert(0, str(HOOKS))
import check_git_write, check_write, role

BOSS = {"AGENT_COORDINATOR_ROLE": "coordinator"}
RELAY = '<relay from="coordinator" session="x">検索の画面を直して</relay>'


class Role(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)
        patcher = mock.patch.object(role.tempfile, "gettempdir", return_value=tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def record(self, *said):
        """会話の記録。最初に、Claude Code が足した発言を置く。"""
        path = self.tmp / "talk.jsonl"
        rows = [{"type": "summary"}, {"type": "user", "isMeta": True, "message": {"content": "meta"}}, *({"type": "user", "message": {"content": x}} for x in said)]
        path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows), encoding="utf-8")
        return str(path)

    def test_the_environment_decides(self):
        self.assertEqual(role.of({"session_id": "s"}, BOSS), "coordinator")
        self.assertEqual(role.of({"session_id": "s"}, {"AGENT_COORDINATOR_ROLE": "thread"}), "thread")
        self.assertEqual(check_git_write.role_of({"AGENT_COORDINATOR_ROLE": "thread"}, {"session_id": "s"}), "thread")
        for env in ({}, {"AGENT_COORDINATOR_ROLE": ""}, {"AGENT_COORDINATOR_ROLE": "x"}):
            self.assertIsNone(role.of({"session_id": "s"}, env))

    def test_the_setting_does_not_reach_subagents_and_the_cloud(self):
        self.assertIsNone(role.of({"session_id": "s", "agent_id": "a1"}, BOSS))
        self.assertIsNone(role.of({"session_id": "s"}, {**BOSS, "CLAUDE_CODE_PROJECTS_SESSION": "1"}))

    def test_a_project_session_on_the_pc_is_not_the_coordinator(self):
        for i, said in enumerate((RELAY, "\n<wake reason=\"spawn\">x</wake>", [{"type": "text", "text": RELAY}])):
            self.assertIsNone(role.of({"session_id": f"r{i}", "transcript_path": self.record(said, "続き")}, BOSS))

    def test_a_project_session_is_known_before_its_record_is_written(self):
        missing = str(self.tmp / "none.jsonl")
        self.assertIsNone(role.of({"session_id": "s", "transcript_path": missing, "prompt": RELAY}, BOSS))
        self.assertIsNone(role.of({"session_id": "s", "transcript_path": missing}, BOSS))  # 最初の操作
        self.assertEqual(role.of({"session_id": "other", "transcript_path": missing}, BOSS), "coordinator")

    def test_no_mark_is_left_without_a_session_id(self):
        self.assertIsNone(role.of({"prompt": RELAY}, BOSS))
        self.assertEqual(role.of({}, BOSS), "coordinator")

    def test_only_the_first_words_of_the_conversation_count(self):
        path = self.record("こんにちは", RELAY)
        self.assertEqual(role.of({"session_id": "s", "transcript_path": path, "prompt": RELAY}, BOSS), "coordinator")
        for said in ("<relayed> とは何？", "説明して：" + RELAY):
            self.assertEqual(role.of({"session_id": "s", "prompt": said}, BOSS), "coordinator")

    def test_an_unreadable_record_does_not_raise(self):
        path = self.tmp / "bad.jsonl"
        for text in ("{", "[]", '{"type": "user"}', '{"type": "user", "message": {"content": [1]}}'):
            path.write_text(text)
            self.assertEqual(role.of({"session_id": "s", "transcript_path": str(path)}, BOSS), "coordinator")

    def test_a_session_with_no_role_is_left_alone(self):
        for tool_input in ({"file_path": "/repo/src/a.py"}, {}, None, {"file_path": 1}):
            self.assertIsNone(check_write.decide(json.dumps({"session_id": "s", "tool_name": "Write", "tool_input": tool_input}), {}))

    def test_a_write_without_a_path_does_not_stop_the_coordinator(self):
        for tool_input in ({}, None, {"file_path": 1}):
            self.assertIsNone(check_write.decide(json.dumps({"tool_name": "Write", "tool_input": tool_input}), BOSS))


if __name__ == "__main__":
    unittest.main()
