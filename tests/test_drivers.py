"""ドライバー（scripts/drivers/）と、thread.py からの呼び分け。"""
import contextlib, io, os, pathlib, subprocess, sys, tempfile, time, types, unittest
from unittest import mock

PLUGIN = pathlib.Path(__file__).resolve().parent.parent / "plugins" / "agent-coordinator"
sys.path.insert(0, str(PLUGIN / "scripts"))
import thread
import drivers


class Dispatch(unittest.TestCase):
    """thread.py は、実行環境を知らない。行の tool のドライバーを、同じ形で呼ぶ。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.calls = []
        self.threads = []
        note = lambda *a: self.calls.append(a)

        def start(root, name, agent, model, body):
            note("start", name, agent, model, body)
            if name == "bad":
                return None, "立てられない理由"
            self.threads.append({"name": name, "id": "f-1", "sessionId": "f-1", "state": "done", "startedAt": 1, "tool": "fake", "tree": None})
            return "f-1", None

        def end(root, row):
            note("end", row["name"])
            self.threads[:] = [t for t in self.threads if t["name"] != row["name"]]

        self.fake = types.SimpleNamespace(
            NAME="fake", rows=lambda root: list(self.threads), start=start, end=end,
            resume=lambda root, row, body: note("resume", row["name"], body) or ("続けられない理由" if body == "だめ" else None),
            follow=lambda row: ("resume", "偽の理由"), report=lambda root, row: "/reports/" + row["name"], activity=lambda row: None)

        def broken(root):
            raise OSError("入っていない")
        self.absent = types.SimpleNamespace(NAME="absent", rows=broken)

    def run_main(self, *args, tool="fake", pr=None):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with mock.patch.dict(os.environ, {"AGENT_COORDINATOR_TOOL": tool}), mock.patch.dict(thread.DRIVERS, {"fake": self.fake, "absent": self.absent}, clear=True), \
                mock.patch.object(thread, "repo", return_value=self.root), mock.patch.object(thread, "log"), mock.patch.object(thread, "pr_info", return_value=pr), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                thread.main(list(args))
            except SystemExit as e:
                code = e.code
            except OSError as e:
                code = f"OSError: {e}"
        return code, out.getvalue(), err.getvalue()

    def test_the_place_follows_the_environment(self):
        env = {k: v for k, v in os.environ.items() if k not in ("AGENT_COORDINATOR_TOOL", "CLAUDE_CODE_PROJECTS_SESSION")}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(thread.tool(), "claude")
        with mock.patch.dict(os.environ, {**env, "CLAUDE_CODE_PROJECTS_SESSION": "1", "CLAUDE_CODE_REMOTE": "true"}, clear=True):
            self.assertEqual(thread.tool(), "projects")
        with mock.patch.dict(os.environ, {**env, "AGENT_COORDINATOR_TOOL": "codex"}, clear=True):  # 無くした実行環境の名前は、使わない
            self.assertEqual(thread.tool(), "claude")

    def test_every_command_goes_to_the_driver_of_the_row(self):
        self.assertEqual(self.run_main("start", "csv", "an-agent", "a-model", "依頼"), (0, "session: f-1\n", ""))
        self.assertEqual(self.calls[-1], ("start", "csv", "an-agent", "a-model", "依頼"))
        self.assertEqual(self.run_main("follow", "csv")[1], "resume\t偽の理由\n")
        self.assertEqual(self.run_main("list")[1], "csv\tdone\tf-1\tPR -\t報告 /reports/csv\t経過 -\t文脈 -\tキャッシュ -\n")
        self.assertEqual(self.run_main("resume", "csv", "続き"), (0, "session: f-1\n", ""))
        self.assertEqual(self.calls[-1], ("resume", "csv", "続き"))
        self.assertEqual(self.run_main("wait", "csv")[1], "csv done\n")
        self.assertEqual(self.run_main("end", "csv")[0], 0)
        self.assertEqual(self.calls[-1], ("end", "csv"))
        self.assertEqual(self.run_main("wait", "csv")[1], "csv 見つからない\n")

    def test_the_reason_a_driver_returns_fails_the_command(self):
        code, out, err = self.run_main("start", "bad", "-", "default", "依頼")
        self.assertEqual((code, out, err), (1, "", "立てられない理由\n"))
        self.run_main("start", "csv", "-", "default", "依頼")
        code, out, err = self.run_main("resume", "csv", "だめ")
        self.assertEqual((code, out, err), (1, "", "続けられない理由\n"))

    def test_a_place_that_cannot_be_read_stops_only_when_it_is_the_one_in_use(self):
        self.assertEqual(self.run_main("list")[0], 0)
        self.assertEqual(self.run_main("list", tool="absent")[0], "OSError: 入っていない")
        self.run_main("start", "csv", "-", "default", "依頼")
        self.assertEqual(self.run_main("list", tool="absent")[0], 0)  # ほかの実行環境にスレッドがあれば、それを見せる

    def test_sweep_uses_the_tree_and_the_activity_of_the_row(self):
        trees = {}
        for name in ("clean", "dirty", "warm"):
            trees[name] = self.root / "managed" / name
            subprocess.run(["git", "init", "-q", str(trees[name])], check=True)
            self.threads.append({"name": name, "id": name, "sessionId": name, "state": "done", "startedAt": 1, "tool": "fake", "tree": str(trees[name])})
        (trees["dirty"] / "left.txt").write_text("x")
        self.fake.activity = lambda row: (time.time() - 60, 1000, 3600) if row["name"] == "warm" else None
        code, out, _ = self.run_main("sweep", pr={"url": "u", "state": "MERGED"})
        self.assertEqual(code, 0)
        self.assertIn("片づける：clean", out)
        self.assertIn("残す：dirty", out)
        self.assertIn("残す：warm", out)
        self.assertEqual([c for c in self.calls if c[0] == "end"], [("end", "clean")])



class Processes(unittest.TestCase):
    """プロセスの確認と停止。確認しただけのプロセスは、止まらない（どの OS でも）。"""

    def sleeping(self):
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def test_checking_does_not_stop_the_process(self):
        process = self.sleeping()
        for _ in range(3):
            self.assertTrue(drivers.alive(process.pid))
            time.sleep(0.1)
        self.assertIsNone(process.poll())

    def test_a_stopped_process_is_not_alive(self):
        process = self.sleeping()
        drivers.stop(process.pid)
        process.wait(10)
        self.assertFalse(drivers.alive(process.pid))
        self.assertFalse(drivers.alive(None))


if __name__ == "__main__":
    unittest.main()
