import importlib.util
import json
import pathlib
import unittest
from unittest import mock

HOOK = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/check_git_write.py"
spec = importlib.util.spec_from_file_location("check_git_write", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)
hook.start_sweep = lambda *a, **k: None  # テストから、本物の片づけを始めない

COORDINATOR = "agent-coordinator:coordinator"
THREAD = "agent-coordinator:thread"


def call(command, agent_type=COORDINATOR, env=None, cwd="/work", branch="feature", default="main"):
    """git の問い合わせは偽物に差し替える。branch は今のブランチ、default は origin/HEAD の指す先。"""
    def fake_git(_cwd, *args):
        if args[0] == "symbolic-ref" and "--short" in args:
            return branch
        if args[0] == "symbolic-ref":
            return f"refs/remotes/origin/{default}" if default else None
        return None
    raw = json.dumps({"agent_type": agent_type, "tool_name": "Bash", "cwd": cwd, "tool_input": {"command": command}})
    with mock.patch.object(hook, "run_git", fake_git):
        return hook.decide(env or {}, raw)


class Coordinator(unittest.TestCase):
    def test_commit_push_and_branch_creation_are_denied(self):
        for command in ["git commit -m x", "git push", "git push origin feature", "git checkout -b new", "git checkout -B new",
                        "git switch -c new", "git switch -C new", "git branch new", "git branch new main"]:
            with self.subTest(command=command):
                out = call(command)
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
                self.assertIn("thread.py merge", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_wrappers_and_chains_are_seen(self):
        for command in ["git -C /x commit -m y", "git -c user.name=a commit -m y", "GIT_AUTHOR_NAME=a git commit -m y",
                        "git add . && git commit -m y", "ls; git push", "echo a | git push", "git status\ngit commit -m y"]:
            with self.subTest(command=command):
                self.assertIsNotNone(call(command))

    def test_reads_and_other_branch_operations_are_allowed(self):
        for command in ["git status", "git log --oneline", "git diff", "git branch", "git branch -a", "git branch --list x", "git branch -d old",
                        "git checkout main", "git switch main", "git pull --ff-only", "git fetch", "echo git commit", "gh pr view 1"]:
            with self.subTest(command=command):
                self.assertIsNone(call(command))

    def test_unreadable_command_is_allowed(self):
        self.assertIsNone(call("git commit -m 'unclosed"))


class Thread(unittest.TestCase):
    def test_force_push_is_denied(self):
        for command in ["git push -f", "git push --force origin x", "git push --force-with-lease", "git push origin +x", "git push origin +x:y", "git push -fu origin x"]:
            with self.subTest(command=command):
                out = call(command, THREAD)
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
                self.assertIn("コーディネーターに返信", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_push_to_default_branch_is_denied(self):
        for command in ["git push origin main", "git push origin master", "git push origin HEAD:main", "git push origin x:refs/heads/main",
                        "git -C /r push origin main"]:
            with self.subTest(command=command):
                self.assertIsNotNone(call(command, THREAD))
        self.assertIsNotNone(call("git push origin trunk", THREAD, default="trunk"))

    def test_push_without_refspec_depends_on_current_branch(self):
        self.assertIsNotNone(call("git push", THREAD, branch="main"))
        self.assertIsNotNone(call("git push origin", THREAD, branch="trunk", default="trunk"))
        self.assertIsNotNone(call("git push origin HEAD", THREAD, branch="main"))
        self.assertIsNone(call("git push", THREAD, branch="worktree-x"))
        self.assertIsNone(call("git push -u origin HEAD", THREAD, branch="worktree-x"))

    def test_work_branch_push_is_allowed(self):
        for command in ["git push -u origin worktree-x", "git push origin worktree-x:worktree-x", "git commit -m x", "git checkout -b y"]:
            with self.subTest(command=command):
                self.assertIsNone(call(command, THREAD, default=None))

    def test_gh_pr_merge_is_denied(self):
        self.assertIsNotNone(call("gh pr merge 1 --squash", THREAD))
        self.assertIsNone(call("gh pr create --fill", THREAD))
        self.assertIsNone(call("gh pr merge 1", COORDINATOR))

    def test_thread_is_found_by_env_too(self):
        self.assertIsNotNone(call("git push -f", None, env={"AGENT_COORDINATOR_ROLE": "thread"}))


PROJECTS = {"CLAUDE_CODE_PROJECTS_SESSION": "1"}


class Projects(unittest.TestCase):
    """Claude Projects の会話は、入力に役割の情報が無い。"""

    def denied(self, command, **kw):
        out = call(command, agent_type=None, env=PROJECTS, **kw)
        return bool(out) and "Claude Projects" in out["hookSpecificOutput"]["permissionDecisionReason"]

    def test_push_to_default_branch_force_push_and_merge_are_denied(self):
        for command in ["git push origin main", "git push origin HEAD:main", "git push github feature:refs/heads/main", "git -C /r push origin master",
                        "git push -f origin feature", "git push --force origin feature", "git push origin +feature", "git push --force-with-lease origin main",
                        "gh pr merge 1", "gh api -X PUT repos/o/r/pulls/1/merge", "gh api repos/o/r/pulls/1/merge --method PUT -f merge_method=squash",
                        "gh api --method=PUT repos/o/r/pulls/1/ccr/auto_merge"]:
            with self.subTest(command=command):
                self.assertTrue(self.denied(command))

    def test_work_is_allowed(self):
        for command in ["git commit -m x", "git checkout -b new", "git push -u origin claude/x", "git push --force-with-lease origin claude/x", "git push",
                        "echo a > /work/f", "gh api repos/o/r/pulls -f title=x -f head=claude/x -f base=main", "gh api repos/o/r/pulls/1/merge",
                        "gh api repos/o/r/pulls/1", "git fetch origin main", "git merge origin/main"]:
            with self.subTest(command=command):
                self.assertFalse(self.denied(command))

    def test_push_without_refspec_looks_at_the_folder_after_cd(self):
        seen = []

        def fake_git(cwd, *args):
            seen.append(cwd)
            return "main" if "--short" in args else None
        raw = json.dumps({"tool_name": "Bash", "cwd": "/home/user", "tool_input": {"command": "cd repo && git push"}})
        with mock.patch.object(hook, "run_git", fake_git):
            self.assertIsNotNone(hook.decide(PROJECTS, raw))
        self.assertEqual(set(seen), {"/home/user/repo"})

    def test_first_push_to_an_empty_repository_is_allowed(self):
        raw = json.dumps({"tool_name": "Bash", "cwd": "/r", "tool_input": {"command": "git push -u origin main"}})
        with mock.patch.object(hook, "run_git", lambda _cwd, *args: "" if args[0] == "ls-remote" else None):
            self.assertIsNone(hook.decide(PROJECTS, raw))

    def test_text_that_mentions_a_push_is_not_a_push(self):
        for command in ["cat > a.md <<'EOF'\ngit push origin main\nEOF", "git commit -m 'x\ngit push origin main\ny'", 'echo "a && git push origin main"',
                        "git status # don't\nls", "# git push origin main\nls"]:
            with self.subTest(command=command):
                self.assertFalse(self.denied(command))

    def test_a_push_around_text_is_still_seen(self):
        for command in ["cat > a.md <<'EOF'\nx\nEOF\ngit push origin main", "cat <<EOF > a && git push origin main\nx\nEOF", "bash <<'EOF'\ngit push origin main\nEOF",
                        "bash -c 'cd /r && git push origin main'", "ls # don't\ngit push origin main", "sleep 1 & git push origin main", "git commit -m 'x' && git push origin main",
                        "echo it's\ngit push origin main", "git push origin main 2>&1 | tail -3"]:
            with self.subTest(command=command):
                self.assertTrue(self.denied(command))

    def test_branch_changes_inside_the_command_count(self):
        self.assertFalse(self.denied("git checkout -b claude/x && git commit -m y && git push -u origin HEAD", branch="main"))
        self.assertFalse(self.denied("git switch -c claude/x\ngit push", branch="main"))
        self.assertTrue(self.denied("git switch main && git push", branch="feature"))
        self.assertTrue(self.denied("git checkout a.txt && git push", branch="main"))

    def test_pushes_that_do_not_change_a_shared_main_are_allowed(self):
        for command in ["git push --dry-run origin main", "git push --tags", "git push origin --tags", "git push origin v1.0", "git push origin --delete claude/x",
                        "git push --force-with-lease --force-if-includes origin claude/x", "git push /tmp/origin.git main"]:
            with self.subTest(command=command):
                self.assertFalse(self.denied(command, branch="main"))
        for command in ["git push --follow-tags", "git push --tags origin main", "git push --force-if-includes --force origin claude/x"]:
            with self.subTest(command=command):
                self.assertTrue(self.denied(command, branch="main"))

    def test_known_roles_keep_their_own_rules(self):
        self.assertIn("thread.py merge", call("git commit -m x", env=PROJECTS)["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNotNone(call("git push --force-with-lease origin feature", agent_type=THREAD, env=PROJECTS))

    def test_outside_projects_nothing_changes(self):
        for env in ({}, {"CLAUDE_CODE_PROJECTS_SESSION": "0"}):
            self.assertIsNone(call("git push origin main", agent_type=None, env=env))


class Others(unittest.TestCase):
    def test_other_roles_and_tools_are_ignored(self):
        self.assertIsNone(call("git commit -m x", None))
        self.assertIsNone(call("git push -f", "other:agent"))
        raw = json.dumps({"agent_type": COORDINATOR, "tool_name": "Write", "tool_input": {"command": "git commit"}})
        self.assertIsNone(hook.decide({}, raw))

    def test_bad_input_does_not_block(self):
        for raw in ["not json", "[]", "null", "", json.dumps({"agent_type": COORDINATOR, "tool_name": "Bash", "tool_input": {}}),
                    json.dumps({"agent_type": COORDINATOR, "tool_name": "Bash", "tool_input": {"command": 5}})]:
            with self.subTest(raw=raw):
                self.assertIsNone(hook.decide({}, raw))


if __name__ == "__main__":
    unittest.main()
