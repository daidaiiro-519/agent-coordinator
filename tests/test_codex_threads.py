"""Codex のスレッド（scripts/codex_threads.py と、thread.py からの呼び分け）。codex の代わりに、決めた JSON の行を出す偽のコマンドを使う。"""
import json, os, pathlib, stat, subprocess, sys, tempfile, time, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "plugins" / "agent-coordinator" / "scripts"))
import codex_threads, thread

FAKE = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
open(os.environ["FAKE_CODEX_CALLS"], "a").write(json.dumps({"args": args, "cwd": os.getcwd()}) + "\\n")
if args[:1] == ["exec"]:
    print(json.dumps({"type": "thread.started", "thread_id": "t-1"}), flush=True)
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": os.environ.get("FAKE_CODEX_REPLY", "完了")}}), flush=True)
    print(json.dumps({"type": os.environ.get("FAKE_CODEX_END", "turn.completed")}), flush=True)
"""


class CodexThreads(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self.tmp.name)
        self.root = base / "repo"
        self.root.mkdir()
        for cmd in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "first"]):
            subprocess.run(["git", "-C", str(self.root), *cmd], check=True)
        bin_dir = base / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "codex"
        fake.write_text(FAKE)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self.calls = base / "calls.jsonl"
        patch = mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_CODEX_CALLS": str(self.calls)})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def called(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def settle(self, name):
        for _ in range(100):
            thread_row = [r for r in codex_threads.rows(self.root) if r["name"] == name][0]
            if thread_row["state"] != "working":
                return thread_row
            time.sleep(0.05)
        self.fail("スレッドが止まらない")

    def test_a_local_thread_runs_in_its_own_worktree_and_reports_its_last_reply(self):
        found, why = codex_threads.start(self.root, "csv", codex_threads.LOCAL, "default", "依頼")
        self.assertEqual((found, why), ("t-1", ""))
        row = self.settle("csv")
        self.assertEqual((row["state"], row["sessionId"], row["tool"]), ("done", "t-1", "codex"))
        call = self.called()[0]
        self.assertEqual(call["args"], ["exec", "--approve-for-me", "--json", "依頼"])
        self.assertEqual(pathlib.Path(call["cwd"]), self.root / ".claude" / "worktrees" / "csv")
        self.assertEqual(codex_threads.report_path(self.root, "csv").read_text(), "完了\n")

    def test_a_cloud_thread_starts_with_the_cloud_flag_and_the_model(self):
        codex_threads.start(self.root, "csv", codex_threads.CLOUD, "gpt-x", "依頼")
        self.settle("csv")
        call = self.called()[0]
        self.assertEqual(call["args"], ["exec", "--cloud", "--json", "-m", "gpt-x", "依頼"])
        self.assertFalse((self.root / ".claude" / "worktrees" / "csv").exists())

    def test_resume_continues_the_same_thread_by_id(self):
        codex_threads.start(self.root, "csv", codex_threads.LOCAL, "default", "依頼")
        self.settle("csv")
        codex_threads.resume(self.root, "csv", "続き")
        self.settle("csv")
        self.assertEqual(self.called()[1]["args"], ["exec", "--approve-for-me", "--json", "resume", "t-1", "続き"])
        codex_threads.start(self.root, "web", codex_threads.CLOUD, "default", "依頼")
        self.settle("web")
        codex_threads.resume(self.root, "web", "続き")
        self.settle("web")
        self.assertEqual(self.called()[3]["args"], ["exec", "--json", "resume", "--cloud", "t-1", "続き"])

    def test_a_failed_turn_is_failed(self):
        with mock.patch.dict(os.environ, {"FAKE_CODEX_END": "turn.failed"}):
            codex_threads.start(self.root, "csv", codex_threads.LOCAL, "default", "依頼")
            self.assertEqual(self.settle("csv")["state"], "failed")

    def test_end_removes_the_thread_and_its_worktree_and_keeps_a_dirty_one(self):
        codex_threads.start(self.root, "csv", codex_threads.LOCAL, "default", "依頼")
        self.settle("csv")
        tree = self.root / ".claude" / "worktrees" / "csv"
        (tree / "left.txt").write_text("x")
        self.assertIn("消せませんでした", codex_threads.end(self.root, "csv"))
        self.assertIn("csv", codex_threads.load(self.root))
        (tree / "left.txt").unlink()
        self.assertEqual(codex_threads.end(self.root, "csv"), "")
        self.assertFalse(tree.exists())
        self.assertEqual(codex_threads.load(self.root), {})
        self.assertEqual(self.called()[-1]["args"], ["archive", "t-1"])


class ThreadCommandOnCodex(CodexThreads):
    """thread.py のコマンドが、スレッドの置き場所が Codex のとき、Codex のスレッドを扱う。"""

    def run_main(self, *args, env=None):
        import contextlib, io
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with mock.patch.dict(os.environ, {"AGENT_COORDINATOR_TOOL": "codex", **(env or {})}), mock.patch.object(thread, "repo", return_value=self.root), \
                mock.patch.object(thread, "log"), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                thread.main(list(args))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_start_follow_resume_and_end(self):
        code, out, _ = self.run_main("start", "csv", "-", "default", "依頼")
        self.assertEqual((code, out.strip()), (0, "session: t-1"))
        self.assertIn("thread-rules", self.called()[0]["args"][-1])
        self.settle("csv")
        self.assertTrue(self.run_main("follow", "csv")[1].startswith("resume\t"))
        self.assertEqual(self.run_main("resume", "csv", "続き")[0], 0)
        self.settle("csv")
        code, out, _ = self.run_main("list")
        self.assertIn("csv\tdone\tt-1", out)
        self.assertIn("csv.report.md", out)
        self.assertEqual(self.run_main("end", "csv")[0], 0)
        self.assertEqual(self.run_main("follow", "csv")[1].split("\t")[0], "start")

    def test_a_cloud_thread_gets_the_rules_themselves(self):
        """クラウドの側には、利用者のプラグインが無いことがあるので、決まりの本文を依頼文に入れて渡す。"""
        code, _, _ = self.run_main("start", "web", "-", "default", "依頼", env={"AGENT_COORDINATOR_TOOL": "codex-cloud"})
        self.assertEqual(code, 0)
        text = self.called()[0]["args"][-1]
        rules = (pathlib.Path(thread.PLUGIN) / "skills" / "thread-rules" / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[-1].strip()
        self.assertIn(rules, text)
        self.assertTrue(text.endswith("依頼"))
        self.assertNotIn("name:", text.split("<スレッドの決まり>")[1][:40])

    def test_start_refuses_a_name_in_use(self):
        self.run_main("start", "csv", "-", "default", "依頼")
        code, _, err = self.run_main("start", "csv", "-", "default", "依頼")
        self.assertEqual(code, 1)
        self.assertIn("すでにあります", err)

    def test_the_place_follows_the_environment(self):
        with mock.patch.dict(os.environ, {"AGENT_COORDINATOR_TOOL": "", "CODEX_THREAD_ID": "x"}):
            self.assertEqual(thread.tool(), "codex")
        with mock.patch.dict(os.environ, {"AGENT_COORDINATOR_TOOL": "codex-cloud"}):
            self.assertEqual(thread.tool(), "codex-cloud")
        env = {k: v for k, v in os.environ.items() if k not in ("AGENT_COORDINATOR_TOOL", "CODEX_THREAD_ID")}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(thread.tool(), "claude")


if __name__ == "__main__":
    unittest.main()
