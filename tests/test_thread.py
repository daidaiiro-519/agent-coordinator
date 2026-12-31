import io
import importlib.util
import json
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

__import__("os").environ["AGENT_COORDINATOR_LIBRARY"] = ""  # 本物のライブラリに、試験の行を足さない

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/scripts/thread.py"
spec = importlib.util.spec_from_file_location("thread", SCRIPT)
thread = importlib.util.module_from_spec(spec)
spec.loader.exec_module(thread)
claude = thread.DRIVERS["claude"]

ROOT = "/work/repo"


def row(name, sid, started, cwd=ROOT, **extra):
    return {"name": name, "id": sid[:8], "sessionId": sid, "startedAt": started, "cwd": cwd, "state": "done", **extra}


class Fake:
    """subprocess.run の代わり。呼ばれたコマンドを記録し、決めた出力を返す。"""

    def __init__(self, rows, bg_out="backgrounded · 1234abcd · x\n", after_start=None, pr_list="[]", pr_view="{}", merge_rc=0):
        self.rows = rows
        self.pr_list = pr_list
        self.pr_view = pr_view
        self.merge_rc = merge_rc
        self.after_start = after_start
        self.bg_out = bg_out
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if cmd[:2] == ["git", "rev-parse"]:
            return subprocess.CompletedProcess(cmd, 0, ROOT + "\n", "")
        if cmd[:2] == ["claude", "agents"]:
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.rows), "")
        if cmd[:2] == ["claude", "--bg"]:
            if self.after_start:
                self.rows = self.rows + [self.after_start]
            return subprocess.CompletedProcess(cmd, 0, self.bg_out, "")
        if cmd[:3] == ["gh", "pr", "list"]:
            return subprocess.CompletedProcess(cmd, 0, self.pr_list, "")
        if cmd[:3] == ["gh", "pr", "view"]:
            return subprocess.CompletedProcess(cmd, 0, self.pr_view, "")
        if cmd[:3] == ["gh", "pr", "merge"]:
            return subprocess.CompletedProcess(cmd, self.merge_rc, "", "" if not self.merge_rc else "failed")
        return subprocess.CompletedProcess(cmd, 0, "", "")


class ThreadCommand(unittest.TestCase):
    def setUp(self):
        # 記録は、利用者の events.db ではなく、試験用の場所に書く
        self._data = tempfile.TemporaryDirectory()
        self.addCleanup(self._data.cleanup)
        patcher = mock.patch.dict("os.environ", {"CLAUDE_PLUGIN_DATA": self._data.name, "CLAUDE_CODE_PROJECTS_SESSION": ""})
        patcher.start()
        self.addCleanup(patcher.stop)
        # Claude Code のスレッドだけを見る
        only = mock.patch.dict(thread.DRIVERS, {"claude": claude}, clear=True)
        only.start()
        self.addCleanup(only.stop)

    def run_main(self, fake, *args):
        with mock.patch.object(thread.subprocess, "run", fake), mock.patch.object(thread.time, "sleep"), \
                mock.patch("sys.stdout") as out, mock.patch("sys.stderr") as err:
            try:
                thread.main(list(args))
                code = 0
            except SystemExit as e:
                code = e.code
        written = "".join(c.args[0] for c in out.write.call_args_list)
        errors = "".join(c.args[0] for c in err.write.call_args_list)
        return code, written, errors

    def test_start_uses_worktree_settings_and_the_request_as_it_is(self):
        fake = Fake([], after_start=row("csv-reader", "s-1", 1))
        code, out, _ = self.run_main(fake, "start", "csv-reader", "default", "sonnet", "目的：CSV を読む")
        self.assertEqual(code, 0)
        bg = [c for c in fake.calls if c[:2] == ["claude", "--bg"]][0]
        self.assertEqual(bg[2:], ["-n", "csv-reader", "--worktree", "csv-reader",
                                    "--model", "sonnet", "--settings", claude.settings("csv-reader"), "目的：CSV を読む" + claude.LAST_LINE])
        self.assertEqual(json.loads(claude.settings("csv-reader")), {"env": {"CLAUDE_CODE_TASK_LIST_ID": "", "AGENT_COORDINATOR_ROLE": "thread", "AGENT_COORDINATOR_THREAD": "csv-reader"}, "permissions": {"deny": ["TaskCreate"]}})
        self.assertIn("session: s-1", out)

    def test_start_passes_a_chosen_agent_and_a_request_that_looks_like_a_flag(self):
        fake = Fake([], after_start=row("csv-reader", "s-1", 1))
        self.assertEqual(self.run_main(fake, "start", "csv-reader", "readme-drafter", "default", "- CSV を読む")[0], 0)
        bg = [c for c in fake.calls if c[:2] == ["claude", "--bg"]][0]
        self.assertEqual(bg[2:4], ["--agent", "readme-drafter"])
        self.assertEqual(bg[-1], "\n- CSV を読む" + claude.LAST_LINE)

    def test_start_rejects_bad_name(self):
        fake = Fake([])
        code, _, err = self.run_main(fake, "start", "CSV_reader", "a", "haiku", "x")
        self.assertEqual(code, 1)
        self.assertIn("小文字の英数字をハイフンでつないだ名前", err)
        self.assertFalse([c for c in fake.calls if c[:2] == ["claude", "--bg"]])

    def test_start_rejects_used_name(self):
        fake = Fake([row("csv-reader", "s-1", 1)])
        code, _, err = self.run_main(fake, "start", "csv-reader", "a", "haiku", "x")
        self.assertEqual(code, 1)
        self.assertIn("resume", err)
        self.assertFalse([c for c in fake.calls if c[:2] == ["claude", "--bg"]])

    def test_names_in_other_repositories_are_ignored(self):
        fake = Fake([row("csv-reader", "s-9", 1, cwd="/other/repo")], after_start=row("csv-reader", "s-1", 2))
        code, out, _ = self.run_main(fake, "start", "csv-reader", "a", "haiku", "x")
        self.assertEqual(code, 0)
        self.assertIn("session: s-1", out)

    def test_resume_stopped_thread_by_newest_session_id_without_flags(self):
        fake = Fake([row("csv-reader", "s-old", 1), row("csv-reader", "s-new", 2, cwd=ROOT + "/.claude/worktrees/csv-reader")])
        code, out, _ = self.run_main(fake, "resume", "csv-reader", "続き")
        self.assertEqual(code, 0)
        bg = [c for c in fake.calls if c[:2] == ["claude", "--bg"]][0]
        self.assertEqual(bg, ["claude", "--bg", "--resume", "s-new", "続き"])
        self.assertIn("session: s-new", out)

    def test_a_request_that_starts_with_a_hyphen_is_not_read_as_a_flag(self):
        fake = Fake([row("csv-reader", "s-1", 1)])
        self.run_main(fake, "resume", "csv-reader", "- 見出しを直す")
        self.assertEqual([c for c in fake.calls if c[:2] == ["claude", "--bg"]][0][-1], "\n- 見出しを直す")

    def test_resume_refuses_running_thread(self):
        fake = Fake([row("csv-reader", "s-1", 1, pid=42, status="idle")])
        code, _, err = self.run_main(fake, "resume", "csv-reader", "続き")
        self.assertEqual(code, 1)
        self.assertIn("SendMessage", err)
        self.assertFalse([c for c in fake.calls if c[:2] == ["claude", "--bg"]])

    def test_resume_stops_the_copy_and_fails(self):
        out_text = "note: session s-1 is already running in the background, so this started a copy as fdf6cda0. `claude attach s-1` opens the original.\n"
        fake = Fake([row("csv-reader", "s-1", 1)], bg_out=out_text)
        code, out, err = self.run_main(fake, "resume", "csv-reader", "続き")
        self.assertEqual(code, 1)
        self.assertIn(["claude", "stop", "fdf6cda0"], fake.calls)
        self.assertIn(["claude", "rm", "fdf6cda0"], fake.calls)
        self.assertIn("SendMessage", err)
        self.assertNotIn("session: fdf6cda0", out)

    def test_resume_unknown_name(self):
        code, _, err = self.run_main(Fake([]), "resume", "nothing", "続き")
        self.assertEqual(code, 1)
        self.assertIn("thread.py list", err)

    def test_wait_returns_when_state_stops_being_working(self):
        fake = Fake([row("w1", "s-1", 1, state="working")])
        orig = fake.__call__
        seen = []

        def seq(cmd, **kw):
            if cmd[:2] == ["claude", "agents"]:
                seen.append(1)
                fake.rows = [row("w1", "s-1", 1, state="working" if len(seen) < 3 else "stopped")]
            return orig(cmd, **kw)
        code, out, _ = self.run_main(seq, "wait", "w1")
        self.assertEqual((code, out), (0, "w1 stopped\n"))
        self.assertEqual(len(seen), 3)

    def test_wait_reports_done_and_missing(self):
        self.assertEqual(self.run_main(Fake([row("w1", "s-1", 1)]), "wait", "w1")[1], "w1 done\n")
        self.assertEqual(self.run_main(Fake([row("w1", "s-1", 1, cwd="/other")]), "wait", "w1")[1], "w1 見つからない\n")

    def test_wait_says_who_merges_an_open_pr(self):
        """止まったスレッドに開いている PR があれば、チェックの有無で、次の手を出す。"""
        open_pr = json.dumps([{"url": "https://github.com/o/r/pull/1", "state": "OPEN"}])
        out = self.run_main(Fake([row("w1", "s-1", 1)], pr_list=open_pr, pr_view=json.dumps({"statusCheckRollup": []})), "wait", "w1")[1]
        self.assertIn("自動レビューもチェックも無い", out)
        self.assertIn("ユーザーにマージを頼む", out)
        out = self.run_main(Fake([row("w1", "s-1", 1)], pr_list=open_pr, pr_view=json.dumps({"statusCheckRollup": [{"name": "review"}]})), "wait", "w1")[1]
        self.assertIn("thread.py merge を行う", out)
        self.assertEqual(len(out.splitlines()), 1)

    def test_wait_with_a_limit_stops_while_the_thread_is_still_working(self):
        working = row("w1", "s-1", 1)
        working["status"] = "busy"
        out = self.run_main(Fake([working]), "wait", "w1", "0")[1]
        self.assertEqual(out, "w1 working（まだ動いている。もう一度 wait を行う）\n")

    def test_wait_survives_a_failed_listing(self):
        fake = Fake([row("w1", "s-1", 1)])
        orig = fake.__call__
        n = []

        def flaky(cmd, **kw):
            if cmd[:2] == ["claude", "agents"] and not n:
                n.append(1)
                raise subprocess.CalledProcessError(1, cmd)
            return orig(cmd, **kw)
        self.assertEqual(self.run_main(flaky, "wait", "w1")[1], "w1 done\n")

    def test_a_listing_the_tool_in_use_cannot_return_fails_with_the_next_step(self):
        class Unreadable:
            NAME = "claude"

            @staticmethod
            def rows(root):
                raise ValueError("一覧を返しませんでした。サンドボックスの外での実行を求めて、同じコマンドをやり直してください。")
        with mock.patch.dict(thread.DRIVERS, {"claude": Unreadable}, clear=True), \
                mock.patch("sys.stderr", io.StringIO()) as err, self.assertRaises(SystemExit):
            thread.run(["list"])
        self.assertIn("サンドボックスの外", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_list_shows_state_pr_and_report(self):
        fake = Fake([row("csv-reader", "s-1", 1), row("", "s-2", 2)])
        code, out, _ = self.run_main(fake, "list")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("\n"), 1)
        self.assertIn("csv-reader\tdone\ts-1\tPR -\t報告 -", out)

    def test_list_adds_age_context_and_cache(self):
        fake = Fake([row("csv-reader", "s-1", 1)])
        with mock.patch.object(claude, "activity", return_value=(1000.0, 180000, 3600)), mock.patch.object(thread.time, "time", return_value=1000.0 + 600):
            code, out, _ = self.run_main(fake, "list")
        self.assertIn("経過 10分\t文脈 180k\tキャッシュ 有", out)
        with mock.patch.object(claude, "activity", return_value=(1000.0, 180000, 3600)), mock.patch.object(thread.time, "time", return_value=1000.0 + 7200):
            code, out, _ = self.run_main(fake, "list")
        self.assertIn("経過 120分\t文脈 180k\tキャッシュ 無", out)

    def test_activity_reads_last_usage_and_cache_tier(self):
        with tempfile.TemporaryDirectory() as home:
            d = pathlib.Path(home) / ".claude" / "projects" / "-x"
            d.mkdir(parents=True)
            lines = [
                {"type": "assistant", "timestamp": "2026-12-12T10:00:00Z", "message": {"usage": {"input_tokens": 1, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 9, "cache_creation": {"ephemeral_1h_input_tokens": 9, "ephemeral_5m_input_tokens": 0}}}},
                {"type": "user", "timestamp": "2026-12-12T10:05:00Z", "message": {"content": "x"}},
                {"type": "assistant", "timestamp": "2026-12-12T10:10:00Z", "message": {"usage": {"input_tokens": 2, "cache_read_input_tokens": 200, "cache_creation_input_tokens": 0, "cache_creation": {"ephemeral_1h_input_tokens": 0, "ephemeral_5m_input_tokens": 0}}}},
            ]
            (d / "s-1.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
            with mock.patch.object(thread.pathlib.Path, "home", return_value=pathlib.Path(home)):
                ts, ctx, ttl = claude.activity({"sessionId": "s-1"})
        self.assertEqual(ctx, 202)
        self.assertEqual(ttl, 3600)
        self.assertEqual(ts, 1797070200.0)

    def test_accept_appends_numbers_and_prints_whole_list(self):
        with tempfile.TemporaryDirectory() as root:
            fake = Fake([row("csv-reader", "s-1", 1, cwd=root)])
            with mock.patch.object(thread, "repo", return_value=pathlib.Path(root)):
                self.run_main(fake, "accept", "csv-reader", "矢印が箱に届く")
                code, out, _ = self.run_main(fake, "accept", "csv-reader", "余白を揃える")
            self.assertEqual(code, 0)
            self.assertEqual(out, "1. [ ] 矢印が箱に届く\n2. [ ] 余白を揃える\n")
            self.assertFalse((pathlib.Path(root) / ".claude").exists())

    def test_accept_done_closes_one_item_and_rejects_bad_numbers(self):
        with tempfile.TemporaryDirectory() as root:
            fake = Fake([row("csv-reader", "s-1", 1, cwd=root)])
            with mock.patch.object(thread, "repo", return_value=pathlib.Path(root)):
                self.run_main(fake, "accept", "csv-reader", "矢印が箱に届く")
                self.run_main(fake, "accept", "csv-reader", "余白を揃える")
                code, out, _ = self.run_main(fake, "accept", "csv-reader", "--done", "1")
                self.assertEqual((code, out), (0, "1. [x] 矢印が箱に届く\n2. [ ] 余白を揃える\n"))
                code, _, err = self.run_main(fake, "accept", "csv-reader", "--done", "1")
                self.assertEqual(code, 1)
                self.assertIn("確認済み", err)
                code, _, err = self.run_main(fake, "accept", "csv-reader", "--done", "9")
                self.assertEqual(code, 1)
                self.assertIn("ありません", err)

    def merge_fake(self, body, mergeable="MERGEABLE", checks=None, state="OPEN", findings=True, **kw):
        if findings:
            body += "\n## 分かったこと\n特になし"
        view = json.dumps({"headRefOid": "abcdef1234567", "body": body, "mergeable": mergeable, "statusCheckRollup": checks if checks is not None else [{"name": "review", "conclusion": "SUCCESS"}]})
        return Fake([row("csv-reader", "s-1", 1)], pr_list=json.dumps([{"url": "https://github.com/o/r/pull/1", "state": state}]), pr_view=view, **kw)

    def test_pr_is_looked_up_by_the_branch_the_worktree_is_on(self):
        """同じスレッドに続きを頼むと、worktree は新しいブランチに移る。PR は、名前ではなく、いま居るブランチで探す。"""
        with tempfile.TemporaryDirectory() as root:
            tree = pathlib.Path(root) / ".claude" / "worktrees" / "csv-reader"
            tree.mkdir(parents=True)
            base = self.merge_fake("## 人の承認が要るか\n要らない")
            base.rows = [row("csv-reader", "s-1", 1, cwd=root)]

            def run(cmd, **kw):
                if cmd[:2] == ["git", "rev-parse"]:
                    base.calls.append(cmd)
                    return subprocess.CompletedProcess(cmd, 0, root + "\n", "")
                if cmd == ["git", "-C", str(tree), "branch", "--show-current"]:
                    return subprocess.CompletedProcess(cmd, 0, "worktree-csv-reader-2\n", "")
                return base(cmd, **kw)
            run.calls = base.calls
            code, _, _ = self.run_main(run, "merge", "csv-reader")
        self.assertEqual(code, 0)
        heads = [c[c.index("--head") + 1] for c in base.calls if c[:3] == ["gh", "pr", "list"]]
        self.assertTrue(heads and set(heads) == {"worktree-csv-reader-2"})

    def test_merge_merges_when_no_approval_no_conflict_and_checks_pass(self):
        fake = self.merge_fake("## 人の承認が要るか\n要らない")
        code, out, _ = self.run_main(fake, "merge", "csv-reader")
        self.assertEqual(code, 0)
        self.assertIn(["gh", "pr", "merge", "https://github.com/o/r/pull/1", "--squash", "--delete-branch", "--match-head-commit", "abcdef1234567"], fake.calls)
        self.assertIn(["git", "pull", "--ff-only"], fake.calls)

    def test_merge_hides_the_warning_gh_prints_on_success(self):
        base = self.merge_fake("## 人の承認が要るか\n要らない")

        def run(cmd, **kw):
            if cmd[:3] == ["gh", "pr", "merge"]:
                return subprocess.CompletedProcess(cmd, 0, "", "! Could not remove worktree x; skipping local branch delete\n")
            return base(cmd, **kw)
        code, out, _ = self.run_main(run, "merge", "csv-reader")
        self.assertEqual(code, 0)
        self.assertNotIn("Could not remove", out)

    def test_merge_stops_when_approval_needed_unless_approved(self):
        fake = self.merge_fake("人の承認が要るか：要る（動いた振る舞いの受け入れ）")
        code, _, err = self.run_main(fake, "merge", "csv-reader")
        self.assertEqual(code, 1)
        self.assertIn("https://github.com/o/r/pull/1", err)
        self.assertIn("--approved abcdef1234567", err)  # 承認を求めたときのコミットを、承認の後に調べ直さずに渡せる
        self.assertFalse([c for c in fake.calls if c[:3] == ["gh", "pr", "merge"]])
        code, _, _ = self.run_main(fake, "merge", "csv-reader", "--approved", "abcdef1234567")
        self.assertEqual(code, 0)
        self.assertTrue([c for c in fake.calls if c[:3] == ["gh", "pr", "merge"]])

    def test_merge_stops_when_the_pull_request_changed_after_the_approval(self):
        for approved in ("1234567", "abc", "", "true"):  # 別のコミット、短すぎる値、空、前の版の値
            fake = self.merge_fake("人の承認が要るか：要る")
            code, _, err = self.run_main(fake, "merge", "csv-reader", "--approved", approved)
            self.assertEqual(code, 1, approved)
            self.assertIn("もう一度承認" if approved else "承認を頼んで", err)
            self.assertFalse([c for c in fake.calls if c[:3] == ["gh", "pr", "merge"]])
        self.assertEqual(self.run_main(self.merge_fake("人の承認が要るか：要る"), "merge", "csv-reader", "--approved", "abcdef1")[0], 0)

    def test_merge_stops_without_approval_section(self):
        fake = self.merge_fake("作業だけ")
        code, _, err = self.run_main(fake, "merge", "csv-reader")
        self.assertEqual(code, 1)
        self.assertIn("人の承認が要るか", err)

    def test_a_comment_left_under_the_heading_is_skipped(self):
        fake = self.merge_fake("## 人の承認が要るか\n<!-- 「要らない」か「要る」 -->\n要る（画面が変わる）")
        code, _, err = self.run_main(fake, "merge", "csv-reader")
        self.assertEqual(code, 1)
        self.assertIn("人の承認が要る PR", err)

    def test_a_failed_update_of_the_local_main_still_tells_that_it_is_merged(self):
        base = self.merge_fake("## 人の承認が要るか\n要らない")

        def run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 1, "", "diverged") if cmd[:2] == ["git", "pull"] else base(cmd, **kw)
        code, out, err = self.run_main(run, "merge", "csv-reader")
        self.assertEqual(code, 1)
        self.assertIn("merged: ", out)
        self.assertIn("マージは済んでいます", err)

    def test_an_approved_merge_does_not_need_the_headings(self):
        fake = self.merge_fake("作業だけ", findings=False)
        self.assertEqual(self.run_main(fake, "merge", "csv-reader", "--approved", "abcdef1234567")[0], 0)
        self.assertTrue([c for c in fake.calls if c[:3] == ["gh", "pr", "merge"]])

    def test_merge_accepts_the_headings_of_the_repository(self):
        fake = self.merge_fake("## Summary\nx\n\n人の承認が要るか：要らない", findings=False)
        self.assertEqual(self.run_main(fake, "merge", "csv-reader")[0], 0)

    def follow_out(self, rows, activity_value, now=10000.0):
        fake = Fake(rows)
        with mock.patch.object(claude, "activity", return_value=activity_value), mock.patch.object(thread.time, "time", return_value=now):
            code, out, _ = self.run_main(fake, "follow", "csv-reader")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("\n"), 1)
        return out.split("\t")[0], out

    def test_follow_unknown_name_starts(self):
        self.assertEqual(self.follow_out([], None)[0], "start")

    def test_follow_with_live_cache_sends_when_running_and_resumes_when_stopped(self):
        self.assertEqual(self.follow_out([row("csv-reader", "s-1", 1, pid=99)], (9000.0, 100, 3600))[0], "send")
        self.assertEqual(self.follow_out([row("csv-reader", "s-1", 1)], (9000.0, 100, 3600))[0], "resume")

    def test_follow_without_cache_shows_both_ways(self):
        word, out = self.follow_out([row("csv-reader", "s-1", 1, pid=99)], (1000.0, 100, 300))
        self.assertEqual(word, "new")
        self.assertIn("PR と報告の場所", out)
        self.assertIn("同じスレッドに SendMessage で頼む", out)  # 前の会話を使う作業は、キャッシュが切れても続ける
        self.assertIn("同じスレッドに resume で頼む", self.follow_out([row("csv-reader", "s-1", 1)], (1000.0, 100, 300))[1])
        self.assertEqual(self.follow_out([row("csv-reader", "s-1", 1)], None)[0], "new")

    def test_merge_without_checks_needs_the_user(self):
        fake = self.merge_fake("人の承認が要るか：要らない", checks=[])
        code, _, err = self.run_main(fake, "merge", "csv-reader")
        self.assertEqual(code, 1)
        self.assertIn("自動レビューもチェックも無い", err)
        self.assertIn("--approved abcdef1234567", err)
        fake = self.merge_fake("人の承認が要るか：要らない", checks=[])
        with mock.patch.object(thread, "sweep"):
            code, _, _ = self.run_main(fake, "merge", "csv-reader", "--approved", "abcdef1234567")
        self.assertEqual(code, 0)

    def test_help_prints_commands_only(self):
        code, out, _ = self.run_main(Fake([]), "help")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("thread.py help"))
        self.assertIn("thread.py merge <名前> [--approved <コミット>]", out)
        self.assertNotIn("立てるとき：", out)

    def test_merge_stops_on_conflict(self):
        fake = self.merge_fake("人の承認が要るか：要らない", mergeable="CONFLICTING")
        code, _, err = self.run_main(fake, "merge", "csv-reader")
        self.assertEqual(code, 1)
        self.assertIn("スレッドに解消を頼み", err)
        self.assertFalse([c for c in fake.calls if c[:3] == ["gh", "pr", "merge"]])

    def test_merge_stops_when_checks_fail(self):
        fake = self.merge_fake("人の承認が要るか：要らない", checks=[{"name": "review", "conclusion": "FAILURE"}])
        code, _, err = self.run_main(fake, "merge", "csv-reader")
        self.assertEqual(code, 1)
        self.assertIn("review", err)

    def test_merge_without_open_pr(self):
        fake = self.merge_fake("x", state="MERGED")
        code, _, err = self.run_main(fake, "merge", "csv-reader")
        self.assertEqual(code, 1)
        self.assertIn("開いている PR", err)

    def test_sweep_ends_merged_threads_and_keeps_dirty_worktrees(self):
        with tempfile.TemporaryDirectory() as root:
            root = pathlib.Path(root)
            (root / ".claude" / "worktrees" / "dirty").mkdir(parents=True)
            (root / ".claude" / "worktrees" / "clean").mkdir(parents=True)
            fake_rows = [row("clean", "c-1111", 1, cwd=str(root)), row("dirty", "d-2222", 2, cwd=str(root))]
            base = Fake(fake_rows, pr_list=json.dumps([{"url": "u", "state": "MERGED"}]))

            def run(cmd, **kw):
                if cmd[:3] == ["git", "-C", str(root / ".claude" / "worktrees" / "dirty")]:
                    return subprocess.CompletedProcess(cmd, 0, " M a.py\n", "")
                if cmd[:2] == ["git", "-C"]:
                    return subprocess.CompletedProcess(cmd, 0, "", "")
                return base(cmd, **kw)
            with mock.patch.object(thread, "repo", return_value=root):
                code, out, _ = self.run_main(run, "sweep")
            self.assertEqual(code, 0)
            self.assertIn("残す：dirty", out)
            self.assertIn("片づける：clean", out)
            self.assertIn(["claude", "stop", "c-1111"], base.calls)
            self.assertNotIn(["claude", "stop", "d-2222"], base.calls)

    def test_end_stops_and_removes(self):
        fake = Fake([row("csv-reader", "s-1", 1)])
        code, _, _ = self.run_main(fake, "end", "csv-reader")
        self.assertEqual(code, 0)
        self.assertIn(["claude", "stop", "s-1"], fake.calls)
        self.assertIn(["claude", "rm", "s-1"], fake.calls)

    def test_end_starts_the_service_when_it_is_down_and_stops_it_after(self):
        base = Fake([row("csv-reader", "s-1", 1)])
        state = {"up": False}

        def run(cmd, **kw):
            if cmd == ["claude", "daemon", "status"]:
                base.calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, "pid: 1\n" if state["up"] else "not running\n", "")
            if cmd == ["claude", "rm", "s-1"] and not state["up"]:
                base.calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 1, "", "couldn't remove")
            return base(cmd, **kw)

        def popen(cmd, **kw):
            base.calls.append(cmd)
            state["up"] = True
        with mock.patch.object(thread.subprocess, "Popen", popen):
            code, _, _ = self.run_main(run, "end", "csv-reader")
        self.assertEqual(code, 0)
        calls = base.calls
        self.assertLess(calls.index(["claude", "daemon", "run"]), calls.index(["claude", "rm", "s-1"]))
        self.assertEqual(calls[-1], ["claude", "daemon", "stop", "--any", "--keep-workers"])

    def test_end_leaves_a_running_service_alone(self):
        base = Fake([row("csv-reader", "s-1", 1)])

        def run(cmd, **kw):
            if cmd == ["claude", "daemon", "status"]:
                return subprocess.CompletedProcess(cmd, 0, "pid: 1\n", "")
            return base(cmd, **kw)
        with mock.patch.object(thread.subprocess, "Popen", side_effect=AssertionError("起動しない")):
            code, _, _ = self.run_main(run, "end", "csv-reader")
        self.assertEqual(code, 0)
        self.assertNotIn(["claude", "daemon", "stop", "--any", "--keep-workers"], base.calls)

    def test_end_passes_short_id_not_session_id(self):
        sid = "3222bff6-bcd2-4785-9cf2-e20fcaded6ba"
        fake = Fake([row("csv-reader", sid, 1)])
        code, _, _ = self.run_main(fake, "end", "csv-reader")
        self.assertEqual(code, 0)
        self.assertIn(["claude", "stop", "3222bff6"], fake.calls)
        self.assertIn(["claude", "rm", "3222bff6"], fake.calls)
        self.assertNotIn(["claude", "stop", sid], fake.calls)

    def test_end_fails_when_claude_fails(self):
        base = Fake([row("csv-reader", "3222bff6-bcd2", 1)])

        def run(cmd, **kw):
            if cmd[:2] == ["claude", "rm"]:
                return subprocess.CompletedProcess(cmd, 1, "", "No session matching")
            return base(cmd, **kw)
        code, _, err = self.run_main(run, "end", "csv-reader")
        self.assertEqual(code, 1)
        self.assertIn("claude stop <id>", err)

    def logged(self):
        return [(r["kind"], r["thread"]) for r in thread.events.find(thread.events.db_path())[0]]

    def test_start_logs_thread_start_with_model(self):
        fake = Fake([], after_start=row("csv-reader", "s-1", 1))
        self.run_main(fake, "start", "csv-reader", "default", "sonnet", "x")
        rec = thread.events.find(thread.events.db_path())[0]
        self.assertEqual([(r["kind"], r["thread"], r["model"]) for r in rec], [("thread_start", "csv-reader", "sonnet")])
        self.assertIn("s-1", rec[0]["summary"])

    def test_rejected_start_logs_nothing(self):
        self.run_main(Fake([row("csv-reader", "s-1", 1)]), "start", "csv-reader", "a", "haiku", "x")
        self.run_main(Fake([]), "start", "BAD_name", "a", "haiku", "x")
        self.assertEqual(self.logged(), [])

    def test_resume_logs_only_on_success(self):
        self.run_main(Fake([row("csv-reader", "s-1", 1, pid=42)]), "resume", "csv-reader", "続き")
        self.assertEqual(self.logged(), [])
        self.run_main(Fake([row("csv-reader", "s-1", 1)]), "resume", "csv-reader", "続き")
        self.assertEqual(self.logged(), [("thread_resume", "csv-reader")])

    def test_accept_merge_end_are_logged(self):
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(thread, "repo", return_value=pathlib.Path(root)):
                self.run_main(Fake([row("csv-reader", "s-1", 1, cwd=root)]), "accept", "csv-reader", "矢印が届く")
                self.run_main(self.merge_fake("人の承認が要るか：要る"), "merge", "csv-reader", "--approved", "abcdef1234567")
                self.run_main(Fake([row("csv-reader", "s-1", 1, cwd=root)]), "end", "csv-reader")
        self.assertEqual(self.logged(), [("accept", "csv-reader"), ("thread_merge", "csv-reader"), ("thread_end", "csv-reader")])
        merged = [r for r in thread.events.find(thread.events.db_path())[0] if r["kind"] == "thread_merge"][0]
        self.assertIn("approved=abcdef1234567", merged["summary"])

    def test_refused_merge_logs_nothing(self):
        self.run_main(self.merge_fake("人の承認が要るか：要る"), "merge", "csv-reader")
        self.run_main(self.merge_fake("## 人の承認が要るか\n要らない", mergeable="CONFLICTING"), "merge", "csv-reader")
        self.assertEqual(self.logged(), [])

    def test_sweep_keeps_threads_with_live_cache(self):
        with tempfile.TemporaryDirectory() as root:
            root = pathlib.Path(root)
            base = Fake([row("warm", "w-1111", 1, cwd=str(root)), row("cold", "c-2222", 2, cwd=str(root))], pr_list=json.dumps([{"url": "u", "state": "MERGED"}]))
            now = thread.time.time()
            acts = {"w-1111": (now - 60, 40000, 3600), "c-2222": (now - 7200, 40000, 3600)}
            with mock.patch.object(thread, "repo", return_value=root), mock.patch.object(claude, "activity", side_effect=lambda row: acts[row["sessionId"]]):
                code, out, _ = self.run_main(base, "sweep")
        self.assertEqual(code, 0)
        self.assertIn("残す：warm", out)
        self.assertIn("キャッシュが生きている", out)
        self.assertEqual(self.logged(), [("thread_end", "cold")])

    def test_merge_runs_sweep_after_merging(self):
        fake = self.merge_fake("## 人の承認が要るか\n要らない")
        with mock.patch.object(thread, "sweep") as sweep:
            code, _, _ = self.run_main(fake, "merge", "csv-reader")
        self.assertEqual(code, 0)
        sweep.assert_called_once()

    def test_a_failed_sweep_does_not_make_the_merge_fail(self):
        fake = self.merge_fake("## 人の承認が要るか\n要らない")
        with mock.patch.object(thread, "sweep", side_effect=lambda: thread.fail("一覧を読めない")):
            code, out, _ = self.run_main(fake, "merge", "csv-reader")
        self.assertEqual(code, 0)
        self.assertIn("merged: ", out)

    def test_sweep_logs_end_for_cleaned_threads_only(self):
        with tempfile.TemporaryDirectory() as root:
            root = pathlib.Path(root)
            (root / ".claude" / "worktrees" / "dirty").mkdir(parents=True)
            base = Fake([row("clean", "c-1111", 1, cwd=str(root)), row("dirty", "d-2222", 2, cwd=str(root))], pr_list=json.dumps([{"url": "u", "state": "MERGED"}]))

            def run(cmd, **kw):
                if cmd[:3] == ["git", "-C", str(root / ".claude" / "worktrees" / "dirty")]:
                    return subprocess.CompletedProcess(cmd, 0, " M a.py\n", "")
                return base(cmd, **kw)
            with mock.patch.object(thread, "repo", return_value=root):
                self.run_main(run, "sweep")
        self.assertEqual(self.logged(), [("thread_end", "clean")])

    def test_logging_failure_does_not_stop_the_command(self):
        fake = Fake([row("csv-reader", "s-1", 1)])
        with mock.patch.object(thread.events, "record", side_effect=OSError("disk full")):
            code, _, _ = self.run_main(fake, "end", "csv-reader")
        self.assertEqual(code, 0)
        self.assertIn(["claude", "rm", "s-1"], fake.calls)

    def test_events_command_prints_this_repository_only(self):
        thread.events.record(thread.events.db_path(), kind="tool", tool="Bash", summary="mine", repo=str(pathlib.Path("/work")))
        thread.events.record(thread.events.db_path(), kind="tool", tool="Bash", summary="other", repo=str(pathlib.Path("/else")))
        code, out, _ = self.run_main(Fake([]), "events")
        self.assertEqual(code, 0)
        self.assertIn("mine", out)
        self.assertNotIn("other", out)

    def test_bad_arguments_print_usage(self):
        code, _, err = self.run_main(Fake([]), "start", "only-name")
        self.assertEqual(code, 1)
        self.assertIn("thread.py start", err)

    def test_outside_git_repository(self):
        def run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 128, "", "fatal")
        code, _, err = self.run_main(run, "list")
        self.assertEqual(code, 1)
        self.assertIn("git のリポジトリの中で実行してください", err)


class AgentTools(unittest.TestCase):
    def write(self, root, name, front):
        d = pathlib.Path(root) / ".claude" / "agents"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.md").write_text(f"---\nname: {name}\n{front}---\n\n本文\n", encoding="utf-8")

    def test_agent_without_skill_or_send_message_is_reported(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(pathlib.Path, "home", return_value=pathlib.Path(root) / "home"):
            self.write(root, "drafter", "tools: Read, Write, Edit\n")
            self.assertEqual(claude.missing_tools(root, "drafter"), ["Skill", "SendMessage"])
            self.write(root, "lister", "tools:\n  - Read\n  - Skill\n  - SendMessage\n")
            self.assertEqual(claude.missing_tools(root, "lister"), [])
            self.write(root, "denied", "disallowedTools: SendMessage\n")
            self.assertEqual(claude.missing_tools(root, "denied"), ["SendMessage"])

    def test_agent_without_tools_or_definition_is_allowed(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(pathlib.Path, "home", return_value=pathlib.Path(root) / "home"):
            self.write(root, "open", "description: x\n")
            self.assertEqual(claude.missing_tools(root, "open"), [])
            self.assertEqual(claude.missing_tools(root, "unknown"), [])
            self.assertEqual(claude.missing_tools(root, "default"), [])

    def test_start_refuses_agent_that_cannot_reply(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(pathlib.Path, "home", return_value=pathlib.Path(root) / "home"):
            self.write(root, "drafter", "tools: Read, Write\n")
            err = io.StringIO()
            with mock.patch.object(thread, "repo", return_value=pathlib.Path(root)), mock.patch.object(thread, "sessions", return_value=[]), \
                    mock.patch.dict("os.environ", {"CLAUDE_CODE_PROJECTS_SESSION": ""}), mock.patch("sys.stderr", err), self.assertRaises(SystemExit):
                thread.start("readme", "drafter", "haiku", "依頼")
            self.assertIn("サブエージェントとして使う", err.getvalue())


if __name__ == "__main__":
    unittest.main()
