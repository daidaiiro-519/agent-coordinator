import importlib.util
import json
import pathlib
import unittest
from unittest import mock

HOOK = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/check_git_write.py"
spec = importlib.util.spec_from_file_location("check_git_write", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

COORDINATOR, THREAD = ({"AGENT_COORDINATOR_ROLE": r} for r in ("coordinator", "thread"))


def call(command, env=COORDINATOR, cwd="/work", branch="feature", default="main"):
    """git の問い合わせは偽物に差し替える。branch は今のブランチ、default は origin/HEAD の指す先。"""
    def fake_git(_cwd, *args):
        if args[0] == "symbolic-ref" and "--short" in args:
            return branch
        if args[0] == "symbolic-ref":
            return f"refs/remotes/origin/{default}" if default else None
        return None
    raw = json.dumps({"tool_name": "Bash", "cwd": cwd, "tool_input": {"command": command}})
    with mock.patch.object(hook, "run_git", fake_git):
        return hook.decide(env, raw)


class Coordinator(unittest.TestCase):
    def test_work_in_a_branch_is_allowed(self):
        for command in ["git commit -m x", "git push", "git push -u origin feature", "git checkout -b new", "git switch -c new", "git branch new main"]:
            with self.subTest(command=command):
                self.assertIsNone(call(command))

    def test_main_is_protected_as_in_a_thread(self):
        for command in ["git push origin main", "git push -f", "gh pr merge 1", "git -C /x push origin HEAD:main", "git -c user.name=a push origin main",
                        "GIT_TRACE=1 git push origin main", "git add . && git push origin main", "echo a | git push origin main", "git status\ngit push origin main"]:
            with self.subTest(command=command):
                self.assertEqual(call(command), call(command, THREAD))
                self.assertIn("ツール merge", call(command)["hookSpecificOutput"]["permissionDecisionReason"])

    def test_subagents_are_seen(self):
        raw = json.dumps({"tool_name": "Bash", "agent_id": "a1", "cwd": "/work", "tool_input": {"command": "git push origin main"}})
        self.assertIsNotNone(hook.decide(COORDINATOR, raw))

    def test_unreadable_command_is_allowed(self):
        self.assertIsNone(call("git push origin main 'unclosed"))


class Thread(unittest.TestCase):
    def test_force_push_is_denied(self):
        for command in ["git push -f", "git push --force origin x", "git push --force-with-lease", "git push origin +x", "git push origin +x:y", "git push -fu origin x"]:
            with self.subTest(command=command):
                out = call(command, THREAD)
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
                self.assertIn("ツール merge", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_push_to_default_branch_is_denied(self):
        for command in ["git push origin main", "git push --all", "(git push origin main)", "{ git push origin main; }", "git push origin --all", "git push --mirror", "git push origin --branches", "git push origin master", "git push origin HEAD:main", "git push origin x:refs/heads/main",
                        "git -C /r push origin main"]:
            with self.subTest(command=command):
                self.assertIsNotNone(call(command, THREAD))
        self.assertIsNotNone(call("git push origin trunk", THREAD, default="trunk"))

    def test_the_folder_after_cd_is_used(self):
        seen = []
        with mock.patch.object(hook, "run_git", lambda cwd, *args: seen.append(cwd)):
            hook.decide(THREAD, json.dumps({"tool_name": "Bash", "cwd": "/work", "tool_input": {"command": "cd ../other && git push"}}))
        self.assertEqual(set(seen), {"/work/../other"})

    def test_push_without_refspec_depends_on_current_branch(self):
        self.assertIsNotNone(call("git push", THREAD, branch="main"))
        self.assertIsNotNone(call("git push origin", THREAD, branch="trunk", default="trunk"))
        self.assertIsNotNone(call("git push origin HEAD", THREAD, branch="main"))
        self.assertIsNotNone(call("git push origin HEAD worktree-x", THREAD, branch="main"))
        self.assertIsNone(call("git push", THREAD, branch="worktree-x"))
        self.assertIsNone(call("git push -u origin HEAD", THREAD, branch="worktree-x"))

    def test_work_branch_push_is_allowed(self):
        for command in ["git push -u origin worktree-x", "git push origin worktree-x:worktree-x", "git commit -m x", "git checkout -b y"]:
            with self.subTest(command=command):
                self.assertIsNone(call(command, THREAD, default=None))

    def test_gh_pr_merge_is_denied(self):
        self.assertIsNotNone(call("gh pr merge 1 --squash", THREAD))
        self.assertIsNone(call("gh pr create --fill", THREAD))


class Others(unittest.TestCase):
    def test_other_roles_and_tools_are_ignored(self):
        self.assertIsNone(call("git commit -m x", {}))
        self.assertIsNone(call("git push -f", {}))
        raw = json.dumps({"tool_name": "Write", "tool_input": {"command": "git commit"}})
        self.assertIsNone(hook.decide(COORDINATOR, raw))

    def test_bad_input_does_not_block(self):
        for raw in ["not json", "[]", "null", "", json.dumps({"tool_name": "Bash", "tool_input": {}}),
                    json.dumps({"tool_name": "Bash", "tool_input": {"command": 5}})]:
            with self.subTest(raw=raw):
                self.assertIsNone(hook.decide(COORDINATOR, raw))


if __name__ == "__main__":
    unittest.main()
