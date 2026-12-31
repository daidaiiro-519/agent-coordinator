"""Claude Projects のクラウドの中での、スレッドのコマンド。GitHub は REST（gh api）だけを使い、gh pr は使わない。"""
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

__import__("os").environ["AGENT_COORDINATOR_LIBRARY"] = ""  # 本物のライブラリに、試験の行を足さない
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_thread import thread

CLOUD = {"CLAUDE_CODE_PROJECTS_SESSION": "1", "CLAUDE_CODE_REMOTE": "true", "AGENT_COORDINATOR_TOOL": ""}
BODY = "## 結果\n### 分かったこと\nx\n### 人の承認が要るか\n要らない\n"


def pull(number, ref, state="open", merged=None, repo="o/r", created="2026-12-24T00:00:00Z"):
    return {"number": number, "html_url": f"https://github.com/o/r/pull/{number}", "state": state, "merged_at": merged, "title": f"題 {number}", "created_at": created,
            "body": BODY, "mergeable": True, "head": {"ref": ref, "sha": f"{number:040x}", "repo": {"full_name": repo}}, "base": {"repo": {"full_name": "o/r"}}}


class Cloud(unittest.TestCase):
    def setUp(self):
        self._root = tempfile.TemporaryDirectory()
        self.addCleanup(self._root.cleanup)
        env = mock.patch.dict("os.environ", {**CLOUD, "CLAUDE_PLUGIN_DATA": self._root.name})
        env.start()
        self.addCleanup(env.stop)
        self.pulls = [pull(3, "claude/new"), pull(2, "claude/old", "closed", "2026-12-23T00:00:00Z"), pull(1, "claude/new", "closed"),
                      pull(4, "feature"), pull(5, "claude/fork", repo="x/r")]
        self.checks = [{"name": "test", "status": "completed", "conclusion": "success"}]
        self.refused = ()
        self.calls = []

    def gh(self, cmd, **kw):
        self.calls.append(cmd)
        done = lambda value, code=0, err="": subprocess.CompletedProcess(cmd, code, value if isinstance(value, str) else json.dumps(value), err)
        if cmd[:2] == ["git", "rev-parse"]:
            return done(self._root.name)
        if cmd[0] == "claude":
            return done([])
        if cmd[0] != "gh":
            raise FileNotFoundError(2, "無い", cmd[0])
        if cmd[1] != "api":
            return done("", 1, "HTTP 403: GitHub GraphQL is not available")
        path = cmd[2]
        if any(part in path and "-X" in cmd for part in self.refused):
            return done("", 1, "HTTP 409: refused")
        if "/check-runs" in path:
            page = int(path.rpartition("&page=")[2])
            return done({"check_runs": self.checks[100 * (page - 1):100 * page]})
        if "/status" in path:
            return done({"statuses": []})
        if "/pulls?" in path:
            return done(self.pulls)
        if "-X" in cmd:
            return done("")
        return done(next(p for p in self.pulls if path.endswith(f"/pulls/{p['number']}")))

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(subprocess, "run", self.gh), redirect_stdout(out), redirect_stderr(err):
            try:
                thread.run(list(args))
                code = 0
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def writes(self):
        return [c for c in self.calls if "-X" in c]

    def test_list_shows_the_last_pull_request_of_each_thread(self):
        code, out, _ = self.main("list")
        self.assertEqual(code, 0)
        self.assertEqual([line.split("\t")[:4] for line in out.splitlines()], [
            ["new", "open", "claude/new", "PR https://github.com/o/r/pull/3 OPEN"], ["old", "merged", "claude/old", "PR https://github.com/o/r/pull/2 MERGED"]])

    def test_list_keeps_every_open_thread_and_only_the_newest_finished_ones(self):
        self.pulls = [pull(100 - n, f"claude/done-{n}", "closed", "2026-12-23T00:00:00Z") for n in range(30)] + [pull(1, "claude/waiting")]
        names = [line.split("\t")[0] for line in self.main("list")[1].splitlines()]
        self.assertEqual(len(names), 11)
        self.assertIn("done-0", names)
        self.assertIn("waiting", names)

    def test_merge_checks_then_merges_the_checked_commit_without_graphql(self):
        code, out, err = self.main("merge", "new", "--approved", f"{3:040x}")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("merged: https://github.com/o/r/pull/3", out)
        put, delete = self.writes()
        self.assertEqual(put[2], "repos/o/r/pulls/3/merge")
        self.assertIn(f"sha={3:040x}", put)
        self.assertIn("merge_method=squash", put)
        self.assertEqual(delete[2], "repos/o/r/git/refs/heads/claude/new")
        self.assertFalse([c for c in self.calls if c[:2] == ["gh", "pr"] or c[:2] == ["git", "pull"]])

    def test_merge_stops_for_the_same_reasons_as_on_a_computer(self):
        cases = [("CONFLICTING", {"mergeable": False}, None), ("mergeable", {"mergeable": None}, None),
                 ("test", {}, [{"name": "test", "status": "in_progress", "conclusion": None}])]
        for word, change, checks in cases:
            with self.subTest(word):
                self.pulls[0] = {**pull(3, "claude/new"), **change}
                self.checks = [{"name": "test", "status": "completed", "conclusion": "success"}] if checks is None else checks
                code, _, err = self.main("merge", "new", "--approved", f"{3:040x}")
                self.assertEqual(code, 1)
                self.assertIn(word, err)
                self.assertEqual(self.writes(), [])

    def test_a_failure_after_the_first_hundred_checks_stops_the_merge(self):
        self.checks = [{"name": f"c{n}", "status": "completed", "conclusion": "success"} for n in range(100)] + [{"name": "last", "status": "completed", "conclusion": "failure"}]
        code, _, err = self.main("merge", "new", "--approved", f"{3:040x}")
        self.assertEqual((code, self.writes()), (1, []))
        self.assertIn("last", err)

    def test_a_cancelled_check_counts_as_its_passed_twin_only(self):
        run = lambda name, result: {"name": name, "status": "completed", "conclusion": result}
        for twins, ok in (([run("test", "cancelled"), run("test", "success")], True), ([run("test", "cancelled")], False),
                          ([run("test", "cancelled"), run("lint", "success")], False), ([run("test", "failure"), run("test", "success")], False)):
            with self.subTest(twins):
                self.calls.clear()
                self.checks = twins
                code, out, err = self.main("merge", "new", "--approved", f"{3:040x}")
                self.assertEqual((code, len(self.writes())), (0, 2) if ok else (1, 0), err)
                self.assertIn("中止された方を数えないチェック：test" if ok else "test", out if ok else err)

    def test_an_approved_merge_does_not_need_the_headings(self):
        for body in ("## 変更\n見出しの無い説明文", "人の承認が要るか：要らない", None):
            with self.subTest(body):
                self.calls.clear()
                self.pulls[0] = {**pull(3, "claude/new"), "body": body}
                code, out, err = self.main("merge", "new", "--approved", f"{3:040x}")
                self.assertEqual((code, err), (0, ""))
                self.assertIn("merged:", out)
                self.assertEqual(self.writes()[0][2], "repos/o/r/pulls/3/merge")

    def test_merge_is_always_the_users_decision(self):
        for body in (BODY, BODY.replace("要らない", "要る"), "見出しの無い説明文"):
            self.pulls[0] = {**pull(3, "claude/new"), "body": body}
            code, _, err = self.main("merge", "new")
            self.assertEqual(code, 1)
            self.assertIn("利用者に", err)
            self.assertEqual(self.writes(), [])

    def test_a_refused_merge_fails_and_keeps_the_branch(self):
        self.refused = ("/merge",)
        code, out, err = self.main("merge", "new", "--approved", f"{3:040x}")
        self.assertEqual(code, 1)
        self.assertIn("409", out)
        self.assertEqual(len(self.writes()), 1)

    def test_a_branch_that_cannot_be_deleted_does_not_undo_the_merge(self):
        self.refused = ("/git/refs",)
        code, out, _ = self.main("merge", "new", "--approved", f"{3:040x}")
        self.assertEqual(code, 0)
        self.assertIn("消せなかった", out)

    def test_wait_follow_and_accept_find_the_thread(self):
        self.assertIn("new open", self.main("wait", "new")[1])
        self.assertTrue(self.main("follow", "new")[1].startswith("send\t"))
        self.assertEqual(self.main("accept", "new", "矢印が届く")[1], "1. [ ] 矢印が届く\n")

    def test_what_only_the_project_can_do_says_where_to_do_it(self):
        for args in (("start", "abc", "a", "default", "x"), ("resume", "new", "x"), ("end", "new")):
            code, _, err = self.main(*args)
            self.assertEqual(code, 1)
            self.assertIn("プロジェクトのスレッドのツール", err)

    def test_sweep_leaves_the_threads_to_the_project(self):
        self.assertEqual(self.main("sweep"), (0, "", ""))

    def test_an_unreadable_github_fails_with_the_reason(self):
        self.gh_ok, self.gh = self.gh, lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "HTTP 401") if cmd[0] == "gh" else self.gh_ok(cmd, **kw)
        code, _, err = self.main("list")
        self.assertEqual(code, 1)
        self.assertIn("HTTP 401", err)

    def test_on_a_computer_no_cloud_thread_is_looked_up(self):
        with mock.patch.dict("os.environ", {"CLAUDE_CODE_REMOTE": ""}):
            self.assertEqual(thread.tool(), "claude")
            self.assertEqual(thread.DRIVERS["projects"].rows("/x"), [])


if __name__ == "__main__":
    unittest.main()
