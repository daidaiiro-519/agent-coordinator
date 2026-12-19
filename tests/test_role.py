"""hook が見分ける役割（hooks/role.py）と、Codex の形の入力での hook の判定。"""
import json, os, pathlib, sys, tempfile, unittest

HOOKS = pathlib.Path(__file__).resolve().parent.parent / "plugins" / "agent-coordinator" / "hooks"
sys.path.insert(0, str(HOOKS))
import check_git_write, check_write, role


class Role(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = {"XDG_STATE_HOME": self.tmp.name}

    def test_claude_code_roles_come_from_the_agent_type(self):
        self.assertEqual(role.of({"agent_type": "agent-coordinator:coordinator"}, self.env), "coordinator")
        self.assertEqual(role.of({"agent_type": "agent-coordinator:thread"}, self.env), "thread")
        self.assertIsNone(role.of({"agent_type": "general-purpose", "session_id": "s"}, self.env))

    def test_a_thread_is_known_by_the_environment(self):
        self.assertEqual(role.of({"session_id": "s"}, {**self.env, "AGENT_COORDINATOR_ROLE": "thread"}), "thread")

    def test_a_codex_session_that_used_thread_py_is_the_coordinator(self):
        self.assertIsNone(role.of({"session_id": "cx-1"}, self.env))
        role.remember_codex_coordinator({**self.env, "CODEX_THREAD_ID": "cx-1"})
        self.assertEqual(role.of({"session_id": "cx-1"}, self.env), "coordinator")
        self.assertIsNone(role.of({"session_id": "cx-2"}, self.env))

    def test_a_codex_thread_that_uses_thread_py_is_not_recorded(self):
        role.remember_codex_coordinator({**self.env, "CODEX_THREAD_ID": "cx-1", "AGENT_COORDINATOR_ROLE": "thread"})
        self.assertEqual(role.codex_coordinators(self.env), [])

    def test_outside_codex_nothing_is_recorded(self):
        role.remember_codex_coordinator(self.env)
        self.assertFalse(role.coordinators_path(self.env).exists())


class CodexInput(Role):
    """Codex の hook の入力（agent_type が無く、ファイルの変更は apply_patch のパッチの文）。"""

    def patch(self, *lines):
        return json.dumps({"session_id": "cx-1", "cwd": "/repo", "tool_name": "apply_patch",
                           "tool_input": {"command": "*** Begin Patch\n" + "\n".join(lines) + "\n*** End Patch"}})

    def test_the_codex_coordinator_cannot_patch_a_work_file_but_can_write_under_tmp(self):
        role.remember_codex_coordinator({**self.env, "CODEX_THREAD_ID": "cx-1"})
        denied = check_write.decide(self.patch("*** Update File: src/a.py", "@@", "-x", "+y"), self.env)
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(check_write.decide(self.patch("*** Add File: /tmp/approval.json", "+{}"), self.env))
        mixed = check_write.decide(self.patch("*** Add File: /tmp/a.json", "+{}", "*** Update File: README.md", "@@", "-x", "+y"), self.env)
        self.assertEqual(mixed["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_session_with_no_role_is_left_alone(self):
        self.assertIsNone(check_write.decide(self.patch("*** Update File: src/a.py", "@@", "-x", "+y"), self.env))

    def test_a_codex_thread_cannot_merge_its_own_pr(self):
        env = {**self.env, "AGENT_COORDINATOR_ROLE": "thread"}
        self.assertEqual(check_git_write.role_of(env, {"session_id": "cx-9"}), "thread")
        self.assertEqual(check_git_write.role_of(self.env, {"session_id": "cx-9"}), None)


class CodexManifest(unittest.TestCase):
    def test_the_codex_manifest_names_the_hooks_file(self):
        """Codex は、プラグインの定義が hook のファイルを指定しないと、プラグインの hook を読まない（実物で確かめた）。"""
        plugin = HOOKS.parent
        manifest = json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))
        named = manifest["extensions"]["com.openai"]["hooks"]
        self.assertTrue(named.startswith("./"))
        self.assertTrue((plugin / named).is_file())


if __name__ == "__main__":
    unittest.main()
