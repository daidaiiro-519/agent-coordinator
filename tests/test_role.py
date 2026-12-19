import pathlib
import tempfile
"""hook が見分ける役割（hooks/role.py）と、Codex の形の入力での hook の判定。"""
import json, os, pathlib, sys, tempfile, unittest
from unittest import mock

HOOKS = pathlib.Path(__file__).resolve().parent.parent / "plugins" / "agent-coordinator" / "hooks"
sys.path.insert(0, str(HOOKS))
import check_git_write, check_write, role

REAL_START_SWEEP = check_git_write.start_sweep
check_git_write.start_sweep = lambda *a, **k: None  # テストから、本物の片づけを始めない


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

    def test_a_recorded_codex_thread_is_a_thread_without_the_environment(self):
        """続きの依頼は、Codex の常駐プロセスが動かし、環境変数を持たない。立てたときに記録した id で、スレッドと見分ける。"""
        self.assertIsNone(role.of({"session_id": "th-1"}, self.env))
        role.remember_thread("th-1", self.env)
        self.assertEqual(role.codex_threads(self.env), ["th-1"])
        self.assertEqual(role.of({"session_id": "th-1"}, self.env), "thread")
        self.assertIsNone(role.of({"session_id": "th-2"}, self.env))

    def test_a_recorded_thread_is_never_recorded_as_a_coordinator(self):
        role.remember_thread("th-1", self.env)
        role.remember_codex_coordinator({**self.env, "CODEX_THREAD_ID": "th-1"})
        role.remember_from_command({"session_id": "th-1", "tool_input": {"command": "python3 /p/scripts/thread.py list"}}, {**self.env, "PLUGIN_ROOT": "/p"})
        self.assertEqual(role.codex_coordinators(self.env), [])
        self.assertEqual(role.of({"session_id": "th-1"}, self.env), "thread")

    def test_a_thread_wins_over_an_earlier_coordinator_record(self):
        role.remember("s-1", self.env)
        role.remember_thread("s-1", self.env)
        self.assertEqual(role.of({"session_id": "s-1"}, self.env), "thread")

    def test_the_thread_record_falls_back_to_the_temporary_folder(self):
        blocked = pathlib.Path(self.tmp.name) / "blocked"
        blocked.write_text("")  # フォルダを作れない（同じ名前のファイルがある）
        env = {"XDG_STATE_HOME": str(blocked), "AGENT_COORDINATOR_TMP": self.tmp.name + "/tmp"}
        role.remember_thread("th-9", env)
        self.assertEqual(role.of({"session_id": "th-9"}, env), "thread")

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


class CoordinatorShellWrites(unittest.TestCase):
    """コーディネーターは、シェルでもファイルを書けない（/tmp と memory と /dev は書ける）。Claude Code でも Codex でも同じ。"""

    def decide(self, command, agent_type="agent-coordinator:coordinator"):
        return check_git_write.decide({}, json.dumps({"tool_name": "Bash", "agent_type": agent_type, "cwd": "/repo", "tool_input": {"command": command}}))

    def test_writes_to_work_files_are_stopped(self):
        for command in ("printf 'x\\n' >> README.md", "echo x > src/a.py", "echo x>a.txt", "cat > notes.md <<'EOF'\nx\nEOF", "echo x | tee -a README.md",
                        "sed -i 's/a/b/' README.md", "truncate -s 225 README.md", "rm README.md", "touch new.txt", "mkdir -p src/new",
                        "mv a.txt b.txt", "cp /tmp/a.txt ./a.txt", "dd if=/dev/zero of=big.bin count=1", "FOO=1 echo x > a.txt", "ls && echo x > /repo/a.txt"):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_reading_and_allowed_places_pass(self):
        for command in ("python3 scripts/thread.py list 2>&1", "gh pr view 3 --json body > /tmp/pr.json", "git status >/dev/null 2>&1", "ls -la | head -3",
                        "mkdir -p /tmp/approval && cp /tmp/a.json /tmp/approval/a.json", "echo x >> ~/.claude/projects/p/memory/MEMORY.md",
                        "grep -n '>' README.md", "sed -n 1,5p README.md", "python3 scripts/thread.py wait csv"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command))

    def test_threads_and_other_sessions_write_freely(self):
        self.assertIsNone(self.decide("echo x > a.txt", agent_type="agent-coordinator:thread"))
        self.assertIsNone(self.decide("echo x > a.txt", agent_type="general-purpose"))


class CodexCoordinatorRecord(unittest.TestCase):
    """Codex のコーディネーターは、thread.py を呼ぶコマンドを Bash の hook が見たときに、記録される。"""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.env = {"XDG_STATE_HOME": self.dir.name + "/state", "AGENT_COORDINATOR_TMP": self.dir.name + "/tmp", "PLUGIN_ROOT": "/p"}

    def call(self, command, session="s1", env=None):
        return check_git_write.decide(env or self.env, json.dumps({"tool_name": "Bash", "session_id": session, "cwd": "/repo", "tool_input": {"command": command}}))

    def test_calling_thread_py_makes_the_session_a_coordinator(self):
        self.assertIsNone(self.call("echo x > a.txt"))
        self.assertIsNone(self.call("python3 /home/u/.codex/plugins/cache/agent-coordinator/agent-coordinator/0.39.2/scripts/thread.py list"))
        self.assertEqual(self.call("echo x > a.txt")["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.call("git commit -m x")["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self.call("echo x > a.txt", session="other"))

    def test_a_variable_path_is_also_seen(self):
        self.assertIsNone(self.call("python3 ${load('p')}/scripts/thread.py list"))
        self.assertEqual(role.of({"session_id": "s1"}, self.env), "coordinator")

    def test_a_thread_is_never_recorded(self):
        env = {**self.env, "AGENT_COORDINATOR_ROLE": "thread"}
        self.call("python3 /p/scripts/thread.py list", env=env)
        self.assertEqual(role.codex_coordinators(self.env), [])

    def test_falls_back_to_the_temporary_folder_when_the_state_folder_is_not_writable(self):
        blocked = pathlib.Path(self.dir.name) / "state"
        blocked.write_text("")  # フォルダを作れない（同じ名前のファイルがある）
        role.remember("s9", self.env)
        self.assertIn("s9", role.codex_coordinators(self.env))
        self.assertEqual(role.of({"session_id": "s9"}, self.env), "coordinator")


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


class SweepWhenTheCodexCoordinatorIsKnown(unittest.TestCase):
    """Codex のコーディネーターが決まったとき（初めて thread.py を呼ぶとき）に、1 回だけ片づけを始める。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = {"XDG_STATE_HOME": self.tmp.name, "PLUGIN_ROOT": "/p"}
        self.started = []
        self.original = REAL_START_SWEEP
        patcher = mock.patch.object(check_git_write, "start_sweep", lambda cwd, session=None, **k: self.started.append(cwd))
        patcher.start()
        self.addCleanup(patcher.stop)

    def bash(self, session, command):
        return json.dumps({"tool_name": "Bash", "session_id": session, "cwd": "/repo", "tool_input": {"command": command}})

    def test_the_first_thread_py_call_starts_one_sweep_in_the_session_directory(self):
        check_git_write.decide(self.env, self.bash("cx-1", "python3 /p/scripts/thread.py list"))
        check_git_write.decide(self.env, self.bash("cx-1", "python3 /p/scripts/thread.py list"))
        self.assertEqual(self.started, ["/repo"])

    def test_other_commands_threads_and_claude_code_do_not_start_a_sweep(self):
        check_git_write.decide(self.env, self.bash("cx-2", "git status"))
        role.remember_thread("th-1", self.env)
        check_git_write.decide(self.env, self.bash("th-1", "python3 /p/scripts/thread.py list"))
        check_git_write.decide({"XDG_STATE_HOME": self.tmp.name}, self.bash("cc-1", "python3 /p/scripts/thread.py list"))
        self.assertEqual(self.started, [])

    def test_start_sweep_runs_thread_py_sweep_detached_and_ignores_failures(self):
        calls = []
        self.original("/repo", popen=lambda cmd, **kw: calls.append((cmd, kw)))
        self.assertEqual(calls[0][0][1:], [str(check_git_write.THREAD), "sweep"])
        self.assertEqual((calls[0][1]["cwd"], calls[0][1]["start_new_session"]), ("/repo", True))

        def boom(cmd, **kw):
            raise OSError("no")
        self.original("/repo", popen=boom)
        self.original(None, popen=boom)

        once = []
        env = {"AGENT_COORDINATOR_TMP": self.tmp.name}
        for _ in range(2):  # 同じセッションで 2 回呼ばれても、始めるのは 1 回
            self.original("/repo", "cx/9", popen=lambda cmd, **kw: once.append(cmd), env=env)
        self.original("/repo", "cx-10", popen=lambda cmd, **kw: once.append(cmd), env=env)
        self.assertEqual(len(once), 2)

        def bad(cmd, **kw):
            raise ValueError("embedded null byte")
        self.original("/re\x00po", popen=bad)
