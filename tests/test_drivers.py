"""ドライバー（scripts/drivers/）と、thread.py からの呼び分け。codex の代わりに、Codex の標準の機能のまねをする偽のコマンドを使う。"""
import contextlib, io, json, os, pathlib, stat, subprocess, sys, tempfile, time, types, unittest
from unittest import mock

PLUGIN = pathlib.Path(__file__).resolve().parent.parent / "plugins" / "agent-coordinator"
sys.path.insert(0, str(PLUGIN / "scripts"))
import thread
import drivers
from drivers import DRIVERS, codex, codex_cloud

sys.path.insert(0, str(PLUGIN / "hooks"))
import role

# 偽の codex。スレッドは FAKE_CODEX_STATE（JSON）に持つ。app-server は、stdio の JSON-RPC で thread/list ・ thread/read ・ thread/name/set に答える。
FAKE = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
args = sys.argv[1:]
state_path = os.environ["FAKE_CODEX_STATE"]
def load():
    try:
        return json.load(open(state_path))
    except (OSError, ValueError):
        return []
def save(threads):
    json.dump(threads, open(state_path, "w"))
def turn(text):
    return {"status": os.environ.get("FAKE_CODEX_END", "completed"), "items": [{"type": "userMessage"}, {"type": "agentMessage", "text": text}]}
open(os.environ["FAKE_CODEX_CALLS"], "a").write(json.dumps({"args": args, "cwd": os.getcwd(), "role": os.environ.get("AGENT_COORDINATOR_ROLE"), "thread": os.environ.get("AGENT_COORDINATOR_THREAD")}) + "\n")
if args == ["app-server"]:
    for line in sys.stdin:
        d = json.loads(line)
        if "id" not in d:
            continue
        method, params, threads = d.get("method"), d.get("params") or {}, load()
        by_id = {t["id"]: t for t in threads}
        if method == "initialize":
            result = {"userAgent": "fake"}
        elif method == "thread/list":
            result = {"data": [{k: v for k, v in t.items() if k != "turns"} for t in threads]}
        elif method == "thread/read" and params.get("threadId") in by_id:
            result = {"thread": by_id[params["threadId"]]}
        elif method == "thread/name/set" and params.get("threadId") in by_id:
            by_id[params["threadId"]]["name"] = params["name"]
            save(threads)
            result = {}
        else:
            print(json.dumps({"jsonrpc": "2.0", "id": d["id"], "error": {"code": -1, "message": "unknown"}}), flush=True)
            continue
        print(json.dumps({"jsonrpc": "2.0", "id": d["id"], "result": result}), flush=True)
elif args[:1] == ["exec"] and "--cloud" in args:
    print(json.dumps({"type": "thread.started", "thread_id": "c-1"}), flush=True)
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": os.environ.get("FAKE_CODEX_REPLY", "完了")}}), flush=True)
    print(json.dumps({"type": os.environ.get("FAKE_CODEX_CLOUD_END", "turn.completed")}), flush=True)
elif args[:1] == ["exec"]:
    threads = load()
    new = "t-%d" % (len(threads) + 1)
    tree = os.path.join(os.environ["FAKE_CODEX_TREES"], new)
    subprocess.run(["git", "worktree", "add", "-q", "--detach", tree], check=True, capture_output=True)
    origin = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()
    threads.append({"id": new, "name": None, "cwd": tree, "createdAt": 1700000000 + len(threads), "updatedAt": 1700000000,
                    "gitInfo": {"sha": "0", "branch": None, "originUrl": origin + ".git" if origin else None},
                    "turns": [] if os.environ.get("FAKE_CODEX_END") == "none" else [turn(os.environ.get("FAKE_CODEX_REPLY", "完了"))]})
    save(threads)
    print("起動の知らせ（JSON でない行）", flush=True)
    print(json.dumps({"type": "thread.started", "thread_id": new}), flush=True)
elif args[:1] == ["queue"]:
    if os.environ.get("FAKE_CODEX_QUEUE_FAILS"):
        print("daemon is not running", file=sys.stderr)
        sys.exit(1)
    threads = load()
    for t in threads:
        if t["id"] == args[args.index("--thread") + 1]:
            t["turns"].append(turn("続きの返事"))
    save(threads)
elif args[:1] == ["archive"]:
    if os.environ.get("FAKE_CODEX_ARCHIVE_FAILS"):
        print("no such thread", file=sys.stderr)
        sys.exit(1)
    save([t for t in load() if t["id"] != args[1]])
'''


class WithFakeCodex(unittest.TestCase):
    def setUp(self):
        if os.name == "nt":  # Windows は PATH から codex.exe だけを探すので、偽の codex ではなく、本物が動いてしまう
            self.skipTest("Windows では、本物の Codex を起動しないために実行しない")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = pathlib.Path(self.tmp.name).resolve()
        self.base, self.root = base, base / "repo"
        self.root.mkdir()
        for cmd in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "first"],
                    ["remote", "add", "origin", "https://example.com/o/r"]):
            subprocess.run(["git", "-C", str(self.root), *cmd], check=True)
        bin_dir = base / "bin"
        bin_dir.mkdir()
        (base / "trees").mkdir()
        fake = bin_dir / "codex"
        fake.write_text(FAKE)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self.calls = base / "calls.jsonl"
        # 役割の記録は、利用者の状態のフォルダではなく、試験用の場所に書く
        self.env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_CODEX_CALLS": str(self.calls), "FAKE_CODEX_STATE": str(base / "state.json"),
                    "FAKE_CODEX_TREES": str(base / "trees"), "XDG_STATE_HOME": str(base / "xdg"), "AGENT_COORDINATOR_TMP": str(base / "tmp")}
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)

    def called(self, first=None):
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()]
        return [c for c in calls if first is None or c["args"][:1] == [first]]

    def row(self, driver, name):
        return [r for r in driver.rows(self.root) if r["name"] == name][0]


class LocalCodex(WithFakeCodex):
    """手元の Codex のスレッドは、Codex の標準の機能（exec --worktree ・ app-server ・ queue ・ archive）だけで扱う。"""

    def test_start_uses_the_managed_worktree_and_names_the_thread(self):
        found, why = codex.start(self.root, "csv", "-", "default", "依頼")
        self.assertEqual((found, why), ("t-1", None))
        call = self.called("exec")[0]
        self.assertEqual(call["args"][:4], ["exec", "--approve-for-me", "--worktree", "--json"])
        self.assertEqual(len(call["args"]), 5)
        self.assertEqual((pathlib.Path(call["cwd"]), call["role"], call["thread"]), (self.root, "thread", "csv"))
        text = call["args"][4]
        self.assertIn("thread-rules", text)
        self.assertIn(str(PLUGIN / "skills" / "thread-rules" / "SKILL.md"), text)
        self.assertIn("git switch -c thread-csv", text)
        self.assertTrue(text.endswith("\n\n依頼"))
        row = self.row(codex, "csv")
        self.assertEqual((row["id"], row["sessionId"], row["state"], row["tool"]), ("t-1", "t-1", "done", "codex"))
        self.assertEqual(row["tree"], str(self.base / "trees" / "t-1"))
        self.assertEqual(row["startedAt"], 1700000000 * 1000)
        self.assertFalse((self.root / ".claude").exists())
        self.assertFalse((self.root / ".git" / "agent-coordinator" / "codex").exists())

    def test_start_passes_the_model_and_records_the_thread_role(self):
        codex.start(self.root, "csv", "-", "gpt-x", "依頼")
        self.assertEqual(self.called("exec")[0]["args"][4:6], ["-m", "gpt-x"])
        self.assertEqual(role.of({"session_id": "t-1"}, dict(os.environ, AGENT_COORDINATOR_ROLE="")), "thread")

    def test_start_without_a_thread_id_gives_the_reason(self):
        with mock.patch.dict(os.environ, {"FAKE_CODEX_TREES": str(self.calls)}):  # 偽の codex が、worktree を作れずに終わる
            found, why = codex.start(self.root, "csv", "-", "default", "依頼")
        self.assertIsNone(found)
        self.assertIn("id を返しませんでした", why)
        self.assertEqual(codex.rows(self.root), [])

    def test_start_succeeds_while_codex_still_holds_its_output(self):
        """Windows では、codex が動いている間、出力のファイルを消せない（WinError 32）。それでも、スレッドは立ったと返す。"""
        held = PermissionError(13, "別のプロセスが使用中です")
        with mock.patch.object(tempfile, "tempdir", str(self.base)):
            with mock.patch.object(codex.os, "unlink", side_effect=held):
                self.assertEqual(codex.start(self.root, "csv", "-", "default", "依頼"), ("t-1", None))
            self.assertEqual(self.row(codex, "csv")["state"], "done")
            left, = self.base.glob("agent-coordinator-codex-csv-*.jsonl")
            codex.start(self.root, "web", "-", "default", "依頼")
            self.assertTrue(left.exists())  # 新しい物は、ほかの起動が使っているかもしれないので残す
            os.utime(left, (1, 1))
            other = self.base / "agent-coordinator-export.jsonl"  # 起動の出力ではないファイルは、古くても消さない
            other.write_text("x")
            os.utime(other, (1, 1))
            codex.start(self.root, "doc", "-", "default", "依頼")
        self.assertEqual(list(self.base.glob("agent-coordinator-*.jsonl")), [other])

    def test_start_without_a_thread_id_gives_the_reason_while_the_output_is_held(self):
        with mock.patch.dict(os.environ, {"FAKE_CODEX_TREES": str(self.calls)}), mock.patch.object(tempfile, "tempdir", str(self.base)), \
                mock.patch.object(codex.os, "unlink", side_effect=PermissionError(13, "使用中")):
            self.assertIn("id を返しませんでした", codex.start(self.root, "csv", "-", "default", "依頼")[1])

    def test_start_stops_the_process_when_the_thread_cannot_be_named(self):
        with mock.patch.object(codex, "rpc", return_value=[None]), mock.patch.object(codex.time, "sleep"), mock.patch.object(codex, "stop") as stopped:
            found, why = codex.start(self.root, "csv", "-", "default", "依頼")
        self.assertIsNone(found)
        self.assertIn("名前を付けられませんでした", why)
        self.assertIsInstance(stopped.call_args.args[0], int)

    def test_rows_keep_only_named_threads_of_this_repository(self):
        codex.start(self.root, "csv", "-", "default", "依頼")
        state = json.loads((self.base / "state.json").read_text())
        state.append({**state[0], "id": "t-8", "name": None})  # 名前の無いスレッド（コーディネーターが立てた物ではない）
        state.append({**state[0], "id": "t-9", "name": "other", "gitInfo": {"originUrl": "https://example.com/o/else.git"}})
        (self.base / "state.json").write_text(json.dumps(state))
        self.assertEqual([r["name"] for r in codex.rows(self.root)], ["csv"])
        listing = [c for c in self.called("app-server")]
        self.assertTrue(all(pathlib.Path(c["cwd"]) == self.root for c in listing))

    def test_without_an_origin_the_working_folder_decides(self):
        subprocess.run(["git", "-C", str(self.root), "remote", "remove", "origin"], check=True)
        inside = {"id": "t-1", "name": "in", "cwd": str(self.root / "sub"), "createdAt": 1, "gitInfo": None, "turns": []}
        outside = {"id": "t-2", "name": "out", "cwd": str(self.base / "elsewhere"), "createdAt": 2, "gitInfo": None, "turns": []}
        (self.base / "state.json").write_text(json.dumps([inside, outside]))
        self.assertEqual([r["name"] for r in codex.rows(self.root)], ["in"])

    def test_state_comes_from_the_last_turn(self):
        self.assertEqual(codex.read([]), ("working", ""))
        for status, state in (("completed", "done"), ("failed", "failed"), ("interrupted", "working"), ("inProgress", "working")):
            turns = [{"status": "completed", "items": [{"type": "agentMessage", "text": "前"}]},
                     {"status": status, "items": [{"type": "agentMessage", "text": "a"}, {"type": "userMessage"}, {"type": "agentMessage", "text": "最後"}]}]
            self.assertEqual(codex.read(turns), (state, "最後"))
        with mock.patch.dict(os.environ, {"FAKE_CODEX_END": "none"}):
            codex.start(self.root, "new", "-", "default", "依頼")
        self.assertEqual(self.row(codex, "new")["state"], "working")

    def test_rows_fail_when_the_app_server_does_not_answer(self):
        with mock.patch.object(codex, "rpc", return_value=[None]), self.assertRaises(ValueError):
            codex.rows(self.root)

    def test_rpc_answers_several_requests_in_one_process(self):
        codex.start(self.root, "csv", "-", "default", "依頼")
        before = len(self.called("app-server"))
        listed, missing, detail = codex.rpc(self.root, [("thread/list", {}), ("thread/read", {"threadId": "nothing"}), ("thread/read", {"threadId": "t-1"})])
        self.assertEqual(listed["data"][0]["name"], "csv")
        self.assertIsNone(missing)
        self.assertEqual(detail["thread"]["id"], "t-1")
        self.assertEqual(len(self.called("app-server")), before + 1)

    def test_resume_queues_the_follow_up_on_the_same_thread(self):
        codex.start(self.root, "csv", "-", "default", "依頼")
        self.assertIsNone(codex.resume(self.root, self.row(codex, "csv"), "続き"))
        call = self.called("queue")[0]
        self.assertEqual(call["args"], ["queue", "--thread", "t-1", "--message", "続き", "--resume"])
        self.assertEqual(pathlib.Path(call["cwd"]), self.root)
        self.assertEqual(self.row(codex, "csv")["lastMessage"], "続きの返事")

    def test_resume_refuses_a_working_thread_and_reports_a_failed_queue(self):
        codex.start(self.root, "csv", "-", "default", "依頼")
        row = self.row(codex, "csv")
        self.assertIn("動いています", codex.resume(self.root, {**row, "state": "working"}, "続き"))
        self.assertEqual(self.called("queue"), [])
        with mock.patch.dict(os.environ, {"FAKE_CODEX_QUEUE_FAILS": "1"}):
            self.assertIn("daemon is not running", codex.resume(self.root, row, "続き"))

    def test_report_is_the_last_reply_and_follow_depends_on_the_state(self):
        with mock.patch.dict(os.environ, {"FAKE_CODEX_REPLY": "報告の本文"}):
            codex.start(self.root, "csv", "-", "default", "依頼")
        row = self.row(codex, "csv")
        path = codex.report(self.root, row)
        self.assertEqual(pathlib.Path(path), self.root / ".git" / "agent-coordinator" / "reports" / "csv.md")
        self.assertEqual(pathlib.Path(path).read_text(), "報告の本文\n")
        self.assertIsNone(codex.report(self.root, {**row, "lastMessage": ""}))
        self.assertIsNone(codex.activity(row))
        self.assertEqual(codex.follow(row)[0], "resume")
        self.assertEqual(codex.follow({**row, "state": "working"})[0], "wait")

    def test_end_archives_and_removes_the_worktree_but_keeps_a_dirty_one(self):
        codex.start(self.root, "csv", "-", "default", "依頼")
        codex.start(self.root, "web", "-", "default", "依頼")
        dirty, clean = self.row(codex, "csv"), self.row(codex, "web")
        (pathlib.Path(dirty["tree"]) / "left.txt").write_text("x")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIn("変更が残っている", codex.end(self.root, dirty))
            self.assertIsNone(codex.end(self.root, clean))
        self.assertTrue(pathlib.Path(dirty["tree"]).exists())
        self.assertFalse(pathlib.Path(clean["tree"]).exists())
        self.assertEqual([c["args"] for c in self.called("archive")], [["archive", "t-1"], ["archive", "t-2"]])
        self.assertEqual(codex.rows(self.root), [])

    def test_end_stops_when_the_archive_fails(self):
        codex.start(self.root, "csv", "-", "default", "依頼")
        row = self.row(codex, "csv")
        with mock.patch.dict(os.environ, {"FAKE_CODEX_ARCHIVE_FAILS": "1"}):
            self.assertIn("no such thread", codex.end(self.root, row))
        self.assertTrue(pathlib.Path(row["tree"]).exists())


class CloudCodex(WithFakeCodex):
    """クラウドのスレッドは、手元の一覧に出ないので、リポジトリの記録に持つ。"""

    def settle(self, name):
        for _ in range(100):
            found = self.row(codex_cloud, name)
            if found["state"] != "working":
                return found
            time.sleep(0.05)
        self.fail("スレッドが止まらない")

    def test_a_cloud_thread_starts_with_the_cloud_flag_the_model_and_the_rules_themselves(self):
        """クラウドの側には、利用者のプラグインが無いことがあるので、ルールの本文を依頼文に入れて渡す。"""
        self.assertEqual(codex_cloud.start(self.root, "web", "-", "gpt-x", "依頼"), ("c-1", None))
        row = self.settle("web")
        self.assertEqual((row["state"], row["sessionId"], row["tool"], row["tree"]), ("done", "c-1", "codex-cloud", None))
        call = self.called("exec")[0]
        self.assertEqual(call["args"][:5], ["exec", "--cloud", "--json", "-m", "gpt-x"])
        self.assertEqual((pathlib.Path(call["cwd"]), call["role"], call["thread"]), (self.root, "thread", "web"))
        text = call["args"][5]
        rules = (PLUGIN / "skills" / "thread-rules" / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[-1].strip()
        self.assertIn(rules, text)
        self.assertTrue(text.endswith("依頼"))
        self.assertNotIn("name:", text.split("<スレッドのルール>")[1][:40])
        self.assertIn("web", json.loads((self.root / ".git" / "agent-coordinator" / "codex" / "threads.json").read_text()))

    def test_resume_continues_the_same_thread_by_id_and_report_is_the_last_reply(self):
        codex_cloud.start(self.root, "web", "-", "default", "依頼")
        row = self.settle("web")
        self.assertEqual(pathlib.Path(codex_cloud.report(self.root, row)).read_text(), "完了\n")
        self.assertIn("動いています", codex_cloud.resume(self.root, {**row, "state": "working"}, "続き"))
        self.assertIsNone(codex_cloud.resume(self.root, row, "続き"))
        self.settle("web")
        self.assertEqual(self.called("exec")[1]["args"], ["exec", "--json", "resume", "--cloud", "c-1", "続き"])

    def test_a_failed_turn_is_failed(self):
        with mock.patch.dict(os.environ, {"FAKE_CODEX_CLOUD_END": "turn.failed"}):
            codex_cloud.start(self.root, "web", "-", "default", "依頼")
            self.assertEqual(self.settle("web")["state"], "failed")

    def test_end_archives_and_drops_the_record(self):
        codex_cloud.start(self.root, "web", "-", "default", "依頼")
        row = self.settle("web")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(codex_cloud.end(self.root, row))
        self.assertEqual(codex_cloud.rows(self.root), [])
        self.assertEqual(self.called("archive")[0]["args"], ["archive", "c-1"])


class ThreadCommandOnCodex(WithFakeCodex):
    """thread.py のコマンドが、行の tool のドライバーで、Codex のスレッドを扱う。"""

    def run_main(self, *args, env=None):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        only = {name: DRIVERS[name] for name in ("codex", "codex-cloud")}  # 試験が、本物の claude を呼ばない
        with mock.patch.dict(os.environ, {"AGENT_COORDINATOR_TOOL": "codex", **(env or {})}), mock.patch.object(thread, "repo", return_value=self.root), \
                mock.patch.dict(thread.DRIVERS, only, clear=True), mock.patch.object(thread, "log"), mock.patch.object(thread, "pr_info", return_value=None), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                thread.main(list(args))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_start_follow_resume_wait_list_and_end(self):
        code, out, _ = self.run_main("start", "csv", "-", "default", "依頼")
        self.assertEqual((code, out.strip()), (0, "session: t-1"))
        self.assertTrue(self.run_main("follow", "csv")[1].startswith("resume\t"))
        self.assertEqual(self.run_main("resume", "csv", "続き"), (0, "session: t-1\n", ""))
        self.assertEqual(self.run_main("wait", "csv")[1], "csv done\n")
        code, out, _ = self.run_main("list")
        self.assertIn("csv\tdone\tt-1\tPR -\t報告 ", out)
        self.assertIn("reports/csv.md\t経過 -", out)
        self.assertEqual(self.run_main("end", "csv")[0], 0)
        self.assertEqual(self.run_main("follow", "csv")[1].split("\t")[0], "start")
        self.assertFalse((self.base / "trees" / "t-1").exists())

    def test_local_and_cloud_threads_are_listed_together_and_each_goes_to_its_driver(self):
        self.run_main("start", "csv", "-", "default", "依頼")
        code, out, _ = self.run_main("start", "web", "-", "default", "依頼", env={"AGENT_COORDINATOR_TOOL": "codex-cloud"})
        self.assertEqual((code, out.strip()), (0, "session: c-1"))
        for _ in range(100):
            if codex_cloud.rows(self.root)[0]["state"] != "working":
                break
            time.sleep(0.05)
        out = self.run_main("list")[1]
        self.assertIn("csv\tdone\tt-1", out)
        self.assertIn("web\tdone\tc-1", out)
        self.assertEqual(self.run_main("end", "web")[0], 0)  # 実行環境の環境変数は codex のまま。行の tool で、クラウドのドライバーが片づける
        self.assertEqual(self.called("archive")[-1]["args"], ["archive", "c-1"])
        self.assertEqual([r["name"] for r in thread.sessions(self.root, "codex")], ["csv"])

    def test_start_refuses_a_name_in_use(self):
        self.run_main("start", "csv", "-", "default", "依頼")
        code, _, err = self.run_main("start", "csv", "-", "default", "依頼")
        self.assertEqual(code, 1)
        self.assertIn("すでにあります", err)
        self.assertEqual(len(self.called("exec")), 1)

    def test_the_branch_is_the_one_the_managed_worktree_is_on(self):
        self.run_main("start", "csv", "-", "default", "依頼")
        row = self.row(codex, "csv")
        self.assertEqual(thread.branch(self.root, "csv", row), "worktree-csv")  # ブランチの無い状態では、名前から決める
        subprocess.run(["git", "-C", row["tree"], "switch", "-q", "-c", "thread-csv"], check=True)
        self.assertEqual(thread.branch(self.root, "csv", row), "thread-csv")

    def test_the_place_follows_the_environment(self):
        with mock.patch.dict(os.environ, {"AGENT_COORDINATOR_TOOL": "", "CODEX_THREAD_ID": "x"}):
            self.assertEqual(thread.tool(), "codex")
        with mock.patch.dict(os.environ, {"AGENT_COORDINATOR_TOOL": "codex-cloud"}):
            self.assertEqual(thread.tool(), "codex-cloud")
        env = {k: v for k, v in os.environ.items() if k not in ("AGENT_COORDINATOR_TOOL", "CODEX_THREAD_ID", "CLAUDE_CODE_PROJECTS_SESSION")}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(thread.tool(), "claude")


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
                mock.patch.object(thread.role, "remember_codex_coordinator"), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                thread.main(list(args))
            except SystemExit as e:
                code = e.code
            except OSError as e:
                code = f"OSError: {e}"
        return code, out.getvalue(), err.getvalue()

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


class CodexUsage(unittest.TestCase):
    """Codex のスレッドのトークンは、Codex が残す会話の記録の、最後の token_count から読む。"""

    def test_reads_the_last_cumulative_total_and_splits_cached_input(self):
        import json as _json, tempfile as _tempfile, pathlib as _pathlib
        from drivers import codex as _codex
        with _tempfile.TemporaryDirectory() as tmp:
            path = _pathlib.Path(tmp) / "rollout.jsonl"
            def count(i, c, w, o):
                return _json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": i, "cached_input_tokens": c, "cache_write_input_tokens": w, "output_tokens": o}}}})
            path.write_text("\n".join([count(100, 40, 0, 5), "not json token_count", count(1000, 700, 20, 90), _json.dumps({"type": "other"})]) + "\n", encoding="utf-8")
            self.assertEqual(_codex.usage({"path": str(path)}), {"input_tokens": 300, "cache_read_tokens": 700, "cache_write_tokens": 20, "output_tokens": 90})
            self.assertIsNone(_codex.usage({"path": str(path) + ".missing"}))
            self.assertIsNone(_codex.usage({}))
            path.write_text("{}\n", encoding="utf-8")
            self.assertIsNone(_codex.usage({"path": str(path)}))


if __name__ == "__main__":
    unittest.main()
