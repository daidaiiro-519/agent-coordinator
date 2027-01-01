import collections
import importlib.util
import json
import os
import pathlib
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator"
os.environ["AGENT_COORDINATOR_LIBRARY"] = ""  # 本物のライブラリに、試験の行を足さない
sys.path.insert(0, str(PLUGIN / "scripts"))
import events  # noqa: E402

spec = importlib.util.spec_from_file_location("record_event", PLUGIN / "hooks/record_event.py")
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


class Events(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.tmp.name) / "x" / "events.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_rows_are_found_in_order(self):
        events.record(self.db, kind="tool", tool="Bash", summary="ls")
        events.record(self.db, kind="stop")
        self.assertEqual([r["kind"] for r in events.find(self.db)[0]], ["tool", "stop"])
        self.assertEqual([r["kind"] for r in events.find(self.db, 1)[0]], ["stop"])

    def test_rows_are_found_by_repository(self):
        events.record(self.db, kind="a", repo="/r1")
        events.record(self.db, kind="b", repo="/r2")
        self.assertEqual([r["kind"] for r in events.find(self.db, repo="/r2")[0]], ["b"])

    def test_db_path_env_then_newest_then_default(self):
        import os
        home = pathlib.Path(self.tmp.name) / "home"
        old = {k: os.environ.pop(k, None) for k in ("CLAUDE_PLUGIN_DATA", "HOME", "USERPROFILE")}
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(home)  # Windows は USERPROFILE を使う
        try:
            self.assertTrue(events.db_path().as_posix().endswith("data/agent-coordinator-agent-coordinator/events.db"))
            for n, age in (("agent-coordinator-inline", 0), ("agent-coordinator-synced", 100)):
                d = home / ".claude/plugins/data" / n; d.mkdir(parents=True); f = d / "events.db"; f.write_text("")
                os.utime(f, (1000 + age, 1000 + age))
            self.assertTrue(events.db_path().as_posix().endswith("agent-coordinator-synced/events.db"))
            os.environ["CLAUDE_PLUGIN_DATA"] = "/x/y"
            self.assertEqual(events.db_path().as_posix(), "/x/y/events.db")
        finally:
            for k, v in old.items():
                os.environ.pop(k, None)
                if v is not None: os.environ[k] = v

    def test_append_only(self):
        events.record(self.db, kind="tool")
        con = sqlite3.connect(self.db)
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute("UPDATE events SET kind='x'")
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute("DELETE FROM events")
        con.close()

    def test_summary_is_clipped_to_200(self):
        events.record(self.db, kind="prompt", summary="あ" * 500)
        self.assertEqual(len(events.find(self.db)[0][0]["summary"]), 200)

    def test_old_accept_text_is_kept_up_to_1000(self):
        events.record(self.db, kind="accept", summary="い" * 900)
        events.record(self.db, kind="accept", summary="い" * 1500)
        self.assertEqual([len(r["summary"]) for r in events.find(self.db)[0]], [900, 1000])

    def test_unknown_column_is_rejected(self):
        with self.assertRaises(ValueError):
            events.record(self.db, kind="tool", secret="x")

    def test_usage_totals_counts_each_message_once(self):
        t = pathlib.Path(self.tmp.name) / "t.jsonl"
        def msg(i, mid, o):
            return json.dumps({"message": {"role": "assistant", "id": mid, "usage": {"input_tokens": i, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 10, "output_tokens": o}}})
        t.write_text("\n".join([msg(1, "a", 5), msg(1, "a", 5), msg(2, "b", 7), json.dumps({"message": {"role": "user"}})]), encoding="utf-8")
        u = events.usage_totals(t)
        self.assertEqual((u["input_tokens"], u["cache_read_tokens"], u["cache_write_tokens"], u["output_tokens"]), (3, 200, 20, 12))
        self.assertEqual(u["context_tokens"], 112)

    def test_usage_totals_missing_file(self):
        self.assertIsNone(events.usage_totals(pathlib.Path(self.tmp.name) / "none"))


class Hook(unittest.TestCase):
    def test_bash_success_and_failure(self):
        ok = hook.row({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "git status"}, "session_id": "s", "duration_ms": 12})
        self.assertEqual((ok["tool"], ok["summary"], ok["success"], ok["duration_ms"]), ("Bash", "git status", 1, 12))
        ng = hook.row({"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "tool_input": {"command": "x"}})
        self.assertEqual(ng["success"], 0)

    def test_tool_output_is_not_stored(self):
        r = hook.row({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "c"}, "tool_response": {"stdout": "SECRET"}})
        self.assertNotIn("SECRET", json.dumps(r))

    def test_skill_and_agent_summary(self):
        self.assertEqual(hook.row({"hook_event_name": "PostToolUse", "tool_name": "Skill", "tool_input": {"skill": "agent-coordinator:thread-rules"}})["summary"], "agent-coordinator:thread-rules")
        self.assertIn("Explore", hook.row({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_input": {"subagent_type": "Explore", "description": "d"}})["summary"])

    def test_prompt_and_unknown_event(self):
        self.assertEqual(hook.row({"hook_event_name": "UserPromptSubmit", "prompt": "やって"})["summary"], "やって")
        self.assertIsNone(hook.row({"hook_event_name": "SessionStart"}))

    def test_role_from_env(self):
        import os
        os.environ["AGENT_COORDINATOR_ROLE"] = "thread"
        try:
            self.assertEqual(hook.row({"hook_event_name": "Stop", "agent_type": "x"})["role"], "thread")
        finally:
            del os.environ["AGENT_COORDINATOR_ROLE"]


HOOK = PLUGIN / "hooks/record_event.py"


def run_hook(payload, data_dir, raw=None):
    env = {**os.environ, "CLAUDE_PLUGIN_DATA": str(data_dir)}
    return subprocess.run([sys.executable, str(HOOK)], input=raw if raw is not None else json.dumps(payload), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")


class HookEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = pathlib.Path(self.tmp.name) / "data"
        self.repo = pathlib.Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)

    def rows(self):
        return events.find(self.data / "events.db")[0]

    def test_stdin_to_row(self):
        r = run_hook({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}, "session_id": "s", "cwd": str(self.repo)}, self.data)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        rows = self.rows()
        self.assertEqual([(x["kind"], x["tool"], x["summary"], x["success"]) for x in rows], [("tool", "Bash", "ls", 1)])
        self.assertEqual(rows[0]["repo"], str(self.repo.resolve()))

    def test_worktree_records_the_main_repository(self):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "i"], cwd=self.repo, check=True)
        wt = pathlib.Path(self.tmp.name) / "wt"
        subprocess.run(["git", "worktree", "add", "-q", str(wt)], cwd=self.repo, check=True)
        run_hook({"hook_event_name": "Stop", "cwd": str(wt)}, self.data)
        self.assertEqual(self.rows()[0]["repo"], str(self.repo.resolve()))

    def test_stop_records_usage_from_a_real_transcript_shape(self):
        fixture = pathlib.Path(__file__).parent / "fixtures" / "transcript.jsonl"
        run_hook({"hook_event_name": "Stop", "transcript_path": str(fixture), "cwd": str(self.repo), "model": "m"}, self.data)
        r = self.rows()[0]
        self.assertEqual((r["input_tokens"], r["cache_read_tokens"], r["cache_write_tokens"], r["output_tokens"], r["context_tokens"]),
                         (3, 64392, 18954, 343, 41674))

    def test_failures_never_break_or_print(self):
        for raw in ("", "not json", "[1]", json.dumps({"hook_event_name": "Stop", "transcript_path": "/none", "cwd": "/no/such/dir"})):
            r = run_hook(None, self.data, raw=raw)
            self.assertEqual((r.returncode, r.stdout), (0, ""), raw)
        blocked = pathlib.Path(self.tmp.name) / "file"
        blocked.write_text("")
        r = run_hook({"hook_event_name": "Stop", "cwd": str(self.repo)}, blocked / "sub")
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_thread_name_comes_from_env(self):
        env = {**os.environ, "CLAUDE_PLUGIN_DATA": str(self.data), "AGENT_COORDINATOR_THREAD": "csv-reader"}
        subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"hook_event_name": "Stop", "cwd": str(self.repo)}), env=env, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(self.rows()[0]["thread"], "csv-reader")

    def test_other_events_record_nothing(self):
        run_hook({"hook_event_name": "SessionStart", "cwd": str(self.repo)}, self.data)
        self.assertFalse((self.data / "events.db").exists())


class Library(unittest.TestCase):
    """Claude Projects のクラウド。スレッドごとにマシンが分かれ、ライブラリだけを共有する。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.library = self.root / "library"
        self.library.mkdir()

    def machine(self, name, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("AGENT_COORDINATOR_DATA", "AGENT_COORDINATOR_THREAD")}
        return {**env, "CLAUDE_CODE_PROJECTS_SESSION": "1", "CLAUDE_CODE_REMOTE": "true", "AGENT_COORDINATOR_LIBRARY": str(self.library),
                "CLAUDE_PLUGIN_DATA": str(self.root / name), "CLAUDE_CODE_REMOTE_SESSION_ID": name, **extra}

    def hook(self, env, **data):
        r = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"cwd": str(self.root), "session_id": "s-" + env["CLAUDE_CODE_REMOTE_SESSION_ID"], **data}), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout

    def tool(self, env, n, event="PostToolUse"):
        self.hook(env, hook_event_name=event, tool_name="Bash", tool_input={"command": f"c{n}"}, duration_ms=60000)

    def test_ended_thread_is_still_found_from_another_thread(self):
        a, b = self.machine("cse_a"), self.machine("cse_b")
        self.hook(a, hook_event_name="UserPromptSubmit", prompt='<wake reason="mention"> <project id="chan_1"> <thread ts="cmsg_A">')
        self.tool(a, 1)
        self.tool(a, 2, "PostToolUseFailure")
        self.tool(b, 1)
        self.assertFalse((self.root / "cse_a").exists())  # マシンの中には何も無い。消えても失わない
        with mock.patch.dict(os.environ, b, clear=True):
            found, size, unread = events.find(events.db_path())
            self.assertEqual((size, unread, {r["name"] for r in found}), (4, [], {"cmsg_A", "cse_b"}))
            self.assertEqual([r["summary"] for r in events.find(events.db_path(), 2)[0]], ["c2", "c1"])
        out = subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "events", "--thread", "cmsg_A"], cwd=self.root, env=b, capture_output=True, text=True, encoding="utf-8")
        self.assertIn("条件に合うログ 3 件", out.stdout, out.stderr)
        self.assertNotIn("cse_b", out.stdout)

    def test_coordinator_told_about_a_thread_is_not_counted_as_that_thread(self):
        a, c = self.machine("cse_a"), self.machine("cse_c")
        told = '<wake reason="thread-activity" current-time="2026-12-26T08:11:14Z">\n  <project id="chan_1" type="project">\n    <thread ts="cmsg_A">'
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=told.replace("thread-activity", "mention"))
        self.hook(c, hook_event_name="UserPromptSubmit", prompt=told)
        with mock.patch.dict(os.environ, c, clear=True):
            self.assertEqual([r["thread"] for r in events.find(events.db_path(), 1)[0]], [None])
            events.record_here(kind="prompt", thread="cmsg_A", summary=told)  # 0.45.0 が保存した行
            events.record_here(kind="prompt", thread="cmsg_A", summary=told.replace("thread-activity", "thread-message"))  # 0.45.1 が保存した行
            events.record_here(kind="prompt", thread="cmsg_A", summary=told.replace("thread-activity", "mention"))
            self.assertEqual(self.counts(), [("cmsg_A", 1), ("cse_c", 4)])

    def pc(self, *rows):
        """PC の events.db に行を足す。rows は (セッション, 件数, プロジェクト)。プロジェクトが None なら、プロジェクトを使わない作業。"""
        env = {k: v for k, v in self.machine("pc").items() if not k.startswith("CLAUDE_CODE_")}
        with mock.patch.dict(os.environ, env, clear=True):
            for session, count, project in rows:
                prompt = f'<wake reason="mention"> <project id="{project}" type="project"> <thread ts="cmsg_{session}">' if project else "このフォルダを整理して"
                events.record_here(session=session, kind="prompt", summary=prompt)
                for n in range(count - 1):
                    events.record_here(session=session, kind="tool", tool="Bash", summary=f"{session} {n}", success=1, duration_ms=1000)
        return env

    def fetch(self, pc, cloud, after=0):
        """PC の export の結果を、クラウドの hook に渡す。戻り値: (PC の出力, 会話に渡る文)"""
        out = subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "export", "chan_1", str(after)], cwd=self.root, env=pc, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        r = subprocess.run([sys.executable, str(PLUGIN / "hooks/collect_export.py")], env=cloud, capture_output=True, text=True, encoding="utf-8",
                           input=json.dumps({"hook_event_name": "PostToolUse", "tool_name": "mcp__remote-devices__plugin_agent-coordinator_agent-coordinator__export", "tool_response": [{"type": "text", "text": out.stdout}]}))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return out.stdout, json.loads(r.stdout)["hookSpecificOutput"]["updatedToolOutput"][0]["text"] if r.stdout else out.stdout

    def counts(self):
        """スレッドごとの、ログの行の件数。"""
        return sorted(collections.Counter(r["name"] for r in events.find(events.db_path(), 10**6)[0]).items())

    def totals_of(self, env):
        with mock.patch.dict(os.environ, env, clear=True):
            return self.counts()

    def test_pc_thread_is_counted_after_collecting_and_never_twice(self):
        cloud = self.machine("cse_a")
        self.tool(cloud, 1)
        pc = self.pc(("s1", 50, "chan_1"))
        raw, told = self.fetch(pc, cloud)
        self.assertIn(events.PACK, raw)
        self.assertNotIn(events.PACK, told)  # ログの中身は、会話に渡さない
        self.assertIn("受け取った 50 件のうち、新しい分は 50 件", told)
        self.assertEqual(dict(self.totals_of(cloud)), {"cse_a": 1, "cmsg_s1（PC）": 50})
        with mock.patch.dict(os.environ, cloud, clear=True):
            self.assertEqual(list(events.collected(events.db_path()).values()), [50])
        shown = subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "events"], cwd=self.root, env=cloud, capture_output=True, text=True, encoding="utf-8").stdout
        self.assertRegex(shown, r"回収済みの PC のログ：\w+ は番号 50 まで")
        self.assertIn("新しい分は 0 件", self.fetch(pc, cloud)[1])
        self.pc(("s1", 3, "chan_1"))
        self.assertIn("受け取った 53 件のうち、新しい分は 3 件", self.fetch(pc, cloud, after=50)[1])  # 前回の最後より少し前から送る
        self.assertEqual(dict(self.totals_of(cloud))["cmsg_s1（PC）"], 53)
        self.fetch(pc, self.machine("cse_b"))  # 別のクラウドの会話が、同じログを回収する
        self.assertEqual(dict(self.totals_of(cloud))["cmsg_s1（PC）"], 53)

    def test_only_rows_of_the_project_leave_the_pc(self):
        cloud = self.machine("cse_a")
        pc = self.pc(("mine", 5, None), ("s1", 4, "chan_1"), ("other", 6, "chan_2"), ("mine", 5, None))
        self.assertIn("受け取った 4 件", self.fetch(pc, cloud)[1])
        self.assertEqual([p.name.split("-", 2)[2] for p in (self.library / events.LOGS).glob("pc-*.db")], ["s1--cse_a.db"])
        out = subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "export", "chan_9"], cwd=self.root, env=pc, capture_output=True, text=True, encoding="utf-8")
        self.assertNotIn(events.PACK, out.stdout)

    def test_a_long_log_is_collected_in_parts(self):
        cloud, after, calls = self.machine("cse_a"), 0, 0
        pc = self.pc(("s1", 2, "chan_1"))
        with mock.patch.dict(os.environ, pc, clear=True):
            con = events.connect(events.db_path())
            with con:
                con.executemany("INSERT INTO events (ts, session, kind, summary) VALUES (1, 's1', 'tool', ?)", [(os.urandom(90).hex(),) for _ in range(1500)])
            con.close()
        while True:
            raw, _ = self.fetch(pc, cloud, after)
            calls += 1
            self.assertLess(len(raw), 50000)
            left = re.search(r"after に (\d+)", raw)
            if not left:
                break
            self.assertGreater(int(left.group(1)), after)
            after = int(left.group(1))
        self.assertGreater(calls, 1)
        self.assertEqual(self.totals_of(cloud), [("cmsg_s1（PC）", 1502)])

    def test_a_broken_pack_is_reported(self):
        r = subprocess.run([sys.executable, str(PLUGIN / "hooks/collect_export.py")], env=self.machine("cse_a"), capture_output=True, text=True, encoding="utf-8", input=json.dumps({"tool_response": events.PACK + "AAAA"}))
        self.assertIn("保存できなかった", json.loads(r.stdout)["hookSpecificOutput"]["updatedToolOutput"])

    def test_without_a_library_the_log_is_left_as_it_is(self):
        pc = self.pc(("s1", 3, "chan_1"))
        raw, told = self.fetch(pc, pc)
        self.assertEqual(raw, told)

    def test_a_busy_file_is_read_again(self):
        a, connect, tries = self.machine("cse_a"), sqlite3.connect, []
        self.tool(a, 1)

        def busy_once(*args, **kw):
            tries.append(1)
            if len(tries) == 1:
                raise sqlite3.OperationalError("database is locked")
            return connect(*args, **kw)
        with mock.patch.dict(os.environ, a, clear=True), mock.patch.object(events.sqlite3, "connect", busy_once), mock.patch.object(events.time, "sleep"):
            found, _, unread = events.find(events.db_path())
        self.assertEqual((len(found), unread), (1, []))

    def test_two_threads_writing_at_once_lose_no_rows(self):
        code = "import sys; sys.path.insert(0, %r); import events\nfor k in range(50): events.record_here(kind='tool', summary=str(k))" % str(PLUGIN / "scripts")
        procs = [subprocess.Popen([sys.executable, "-c", code], env=self.machine(n)) for n in ("cse_a", "cse_b")]
        self.assertEqual([p.wait() for p in procs], [0, 0])
        with mock.patch.dict(os.environ, self.machine("cse_c"), clear=True):
            self.assertEqual([n for _, n in self.counts()], [50, 50])

    def test_what_failed_can_be_read_from_another_thread(self):
        a, b = self.machine("cse_a"), self.machine("cse_b")
        long = "Exit code 1\n" + "x" * 3000 + "\nKeyError: 'id'"
        for error in ("git のリポジトリの中で\n実行してください", "git のリポジトリの中で\n実行してください", long):
            self.hook(a, hook_event_name="PostToolUseFailure", tool_name="Bash", tool_input={"command": "x"}, error=error)
        self.hook(a, hook_event_name="PostToolUse", tool_name="Bash", tool_input={"command": "x"}, tool_response="秘密の出力")
        self.assertNotIn("秘密の出力".encode(), next(self.library.glob("*/cse_a.db")).read_bytes())
        with mock.patch.dict(os.environ, b, clear=True):
            found, size, _ = events.find(events.db_path(), failed=True)
            self.assertEqual(events.find(events.db_path(), text="KeyError")[1], 1)
        self.assertEqual((size, {r["name"] for r in found}), (3, {"cse_a"}))
        self.assertTrue(found[-1]["error"].startswith("Exit code 1") and found[-1]["error"].endswith("KeyError: 'id'") and len(found[-1]["error"]) <= events.ERROR_MAX)
        out = subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "events", "--failed"], cwd=self.root, env=b, capture_output=True, text=True, encoding="utf-8")
        self.assertIn("条件に合うログ 3 件", out.stdout, out.stderr)
        self.assertIn("エラー：git のリポジトリの中で\n実行してください", out.stdout)

    def test_failures_are_shown_without_terminal_colors(self):
        a = self.machine("cse_a")
        colored = "\x1b[31mFAIL\x1b[39m a.test.ts\x1b[2m > \x1b[22m合計 [2 件]"
        cut = "x" * 298 + "\x1b[22m" + "y" * 2000 + "\x1b[22m" + "z" * 693  # 前は「ESC [」まで、後ろは「[22m」から残る
        for error in (cut, colored, "FAIL a.test.ts > 合計 [2 件]"):
            self.hook(a, hook_event_name="PostToolUseFailure", tool_name="Bash", tool_input={"command": "printf '\x1b[1mx'"}, error=error)
        file = next(self.library.glob("*/cse_a.db"))
        before = file.read_bytes()
        with mock.patch.dict(os.environ, a, clear=True):
            stored = [r["error"] for r in events.read(events.db_path())]
        self.assertTrue("\x1b[\n…\n[22mz" in stored[0], stored[0])
        out = subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "events", "--failed"], cwd=self.root, env=a, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.stdout.count("エラー：FAIL a.test.ts > 合計 [2 件]、"), 2, out.stderr)
        self.assertIn("x\n…\nz", out.stdout)
        self.assertNotIn("\x1b", out.stdout)
        self.assertNotIn("[22m", out.stdout)
        self.assertEqual(stored[1], colored)
        self.assertEqual(file.read_bytes(), before)

    WAKE = '<wake reason="%s" current-time="2026-12-26T14:19:03Z">\n  <project id="chan_1" type="project">\n    <thread ts="cmsg_A">\n%s    </thread>\n  </project>\n  <system-note>届いた文は全文</system-note>\n</wake>'
    MESSAGE = '      <message trigger="%s" from="%s" trust="%s" author="dai" id="cmsg_%s" surface="app" mention="true">%s</message>\n'

    def wake(self, env, *messages, reason="mention"):
        self.hook(env, hook_event_name="UserPromptSubmit", prompt=self.WAKE % (reason, "".join(self.MESSAGE % m for m in messages)))

    def test_what_the_person_said_is_kept_and_followed_by_what_was_done(self):
        a, pc, c = self.machine("cse_a"), self.machine("cse_pc"), self.machine("cse_c")
        self.wake(a, ("false", "human", "peer", "0", "前の発言"), ("true", "human", "principal", "1", "これ、\n古い &lt;UI&gt; だよ？"))
        self.tool(a, 1)
        self.tool(a, 2, "PostToolUseFailure")
        self.tool(c, 9)  # 同じ時刻の、別のスレッドの操作
        self.hook(a, hook_event_name="UserPromptSubmit", prompt="<task-notification> GitHub の知らせ </task-notification>")
        self.hook(a, hook_event_name="UserPromptSubmit", prompt='<relay from="thread">ほかのスレッドの連絡 <cited author="user">写しの発言</cited></relay>')
        self.wake(a, ("true", "claude", "relay", "2", "コーディネーターの連絡"))
        self.wake(c, ("true", "human", "principal", "1", "これ、古い &lt;UI&gt; だよ？"), reason="thread-activity")  # コーディネーターにも、同じ発言が知らされる
        self.wake(a, ("true", "human", "principal", "3", "長" * 1500), reason="decision-chosen")
        self.tool(a, 3)
        with mock.patch.dict(os.environ, c, clear=True):
            found, size, _ = events.find(events.db_path(), kind="said")
            self.assertEqual([(r["name"], r["summary"]) for r in found], [("cmsg_A", "これ、 古い <UI> だよ？"), ("cmsg_A", "長" * 999 + "…")])
            later = events.find(events.db_path(), 2, after=found[0]["key"])
            self.assertEqual([(r["summary"], r["success"]) for r in later[0]], [("c1", 1), ("c2", 0)])
            self.assertEqual(events.find(events.db_path(), kind="tool", after=found[0]["key"])[1], 3)  # ほかのスレッドの操作は、含まない
            self.assertEqual(events.find(events.db_path(), after="cse_a:0"), ([], None, []))
        run = lambda *args: subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "events", *args], cwd=self.root, env=c, capture_output=True, text=True, encoding="utf-8")
        self.assertIn("条件に合うログ 2 件（時刻は", run("1", "--kind", "said").stdout)
        self.assertIn("のうち、新しい方から 1 件", run("1", "--kind", "said").stdout)
        self.assertIn("のうち、古い方から 1 件", run("1", "--after", found[0]["key"]).stdout)
        self.assertNotEqual(run("--after", "cse_a:0").returncode, 0)
        self.assertIn("said は", run("--kind", "sai").stdout)  # 種類の名前を誤ったら、一覧を示す

    def on_pc(self, session, later, text, thread="cmsg_A"):
        """PC のスレッドが、クラウドの発言の later 秒後に受け取った発言。thread が None なら、どのスレッドの物か分からない。"""
        path = self.library / events.LOGS / f"pc-0123abcd-{session}--cse_a.db"
        with mock.patch.object(events.time, "time", return_value=events.time.time() + later):
            if thread:
                events.record(path, kind="prompt", summary=f'<wake reason="mention"> <project id="chan_1"> <thread ts="{thread}">', session=session)
            events.record(path, kind="said", summary=text, session=session)

    def listed(self, env):
        with mock.patch.dict(os.environ, env, clear=True):
            return [(r["name"], r["summary"]) for r in events.find(events.db_path(), kind="said")[0]]

    def test_a_message_that_also_reached_the_pc_is_listed_once(self):
        a = self.machine("cse_a")
        self.wake(a, ("true", "human", "principal", "1", "続けて"))
        self.on_pc("s1", 1, "続けて")
        self.on_pc("s2", 5 * 3600, "続けて")  # 数時間後に始めた PC の作業にも、同じ発言が渡される
        self.on_pc("s3", 6 * 3600, "続けて", thread=None)
        self.assertEqual(self.listed(a), [("cmsg_A", "続けて")])
        self.wake(a, ("true", "human", "principal", "2", "続けて"))  # 同じ会話で、もう一度書いた分は残す
        self.assertEqual(self.listed(a), [("cmsg_A", "続けて")] * 2)

    def test_a_message_of_the_project_chat_that_reached_the_pc_is_listed_once(self):
        a, c = self.machine("cse_a"), self.machine("cse_c")
        with mock.patch.dict(os.environ, c, clear=True):
            events.record_here(kind="prompt", summary='<wake reason="thread-activity"> <thread ts="cmsg_A">')
            events.record_here(kind="said", summary="画面を直して")
        self.on_pc("s1", 600, "画面を直して")
        self.assertEqual([text for _, text in self.listed(a)], ["画面を直して"])

    def test_a_message_only_the_pc_has_is_listed(self):
        a = self.machine("cse_a")
        self.on_pc("s1", 60, "PCだけの発言")
        self.on_pc("s2", 60, "お願い")
        with mock.patch.dict(os.environ, self.machine("cse_b"), clear=True):
            events.record_here(kind="said", summary="お願い", thread="cmsg_B")  # ほかのスレッドの、短い同じ文
        self.on_pc("s3", -600, "後で書いた文")
        self.wake(a, ("true", "human", "principal", "1", "後で書いた文"))  # PC より後の発言は、PC に渡された物ではない
        self.assertEqual(sorted(self.listed(a)), sorted([("cmsg_A（PC）", "PCだけの発言"), ("cmsg_A（PC）", "お願い"), ("cmsg_B", "お願い"), ("cmsg_A（PC）", "後で書いた文"), ("cmsg_A", "後で書いた文")]))

    def session_log(self, *entries):
        data = [{"created_at": at, "result": {"internal_anthropic_catchall": {"modelUsage": {m: dict(inputTokens=n, cacheReadInputTokens=n * 10, cacheCreationInputTokens=n * 2, outputTokens=n * 3) for m, n in used.items()}, "result": "秘密の会話"}}} for at, used in entries]
        return [{"type": "text", "text": '<other-session nonce="0">\nDATA:\n    ' + json.dumps({"ccr": {"data": data, "has_more": False}}, ensure_ascii=False) + "\n</other-session>"}]

    def test_tokens_of_an_ended_thread_are_kept(self):
        a, b, c = self.machine("cse_a"), self.machine("cse_b"), self.machine("cse_c")
        self.hook(a, hook_event_name="UserPromptSubmit", prompt='<wake reason="mention"> <project id="chan_1"> <thread ts="cmsg_A">')
        ask = lambda env, target, response: self.hook(env, hook_event_name="PostToolUse", tool_name="mcp__claude-code-remote__list_events", tool_input={"session_id": target}, tool_response=response)
        ask(b, "session_a", self.session_log(("2026-12-26T01:00:00Z", {"opus": 100}), ("2026-12-26T02:00:00Z", {"opus": 200, "haiku": 1})))
        ask(c, "session_a", self.session_log(("2026-12-26T01:30:00Z", {"opus": 150})))  # 後から、前のページを読んでも、古い累積に戻らない
        ask(b, "session_old", self.session_log(("2026-12-24T02:00:00Z", {"opus": 10})))  # 実行ログを残す前のスレッド
        ask(b, "session_a", "ログはありません")
        self.assertNotIn("秘密の会話".encode(), next(self.library.glob("*/cse_b.db")).read_bytes())
        with mock.patch.dict(os.environ, b, clear=True):
            found = events.find(events.db_path(), kind="usage")[0]
        columns = ("name", "model", "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "summary")
        newest = {(r["name"], r["model"]): tuple(r[c] for c in columns[2:6]) for r in sorted(found, key=lambda r: r["summary"])}  # summary は、累積の時刻
        self.assertEqual(newest, {("cmsg_A", "opus"): (200, 2000, 400, 600), ("cmsg_A", "haiku"): (1, 10, 2, 3), ("cse_old", "opus"): (10, 100, 20, 30)})

    def test_rows_have_a_version_and_old_files_are_kept(self):
        a = self.machine("cse_a")
        folder = self.library / events.LOGS
        folder.mkdir()
        con = sqlite3.connect(folder / "cse_a.db")
        con.executescript(events.SCHEMA.replace(",\n  version TEXT,\n  error TEXT", ""))
        con.execute("INSERT INTO events (ts, kind, tool, success) VALUES (1, 'tool', 'Bash', 0)")
        con.commit()
        con.close()
        with mock.patch.dict(os.environ, a, clear=True):
            self.assertEqual(events.find(events.db_path(), failed=True)[0][0]["error"], None)  # 列を足す前に読む
            self.tool(a, 1)
            found = events.find(events.db_path())[0]
        self.assertEqual([(r["version"], r["success"]) for r in found], [(None, 0), (events.version(), 1)])

    def test_a_tool_that_was_removed_is_told_while_the_old_server_is_down(self):
        a = self.machine("cse_a")
        failed = lambda tool, error: self.hook(a, hook_event_name="PostToolUseFailure", tool_name=f"mcp__plugin_agent-coordinator_agent-coordinator__{tool}", tool_input={}, error=error)
        self.assertIn(hook.GONE, failed("totals", "The plugin's server is not running on the tool container"))
        self.assertEqual(failed("totals", "ほかの失敗"), "")

    def test_unwritable_library_falls_back_to_the_machine(self):
        env = self.machine("cse_a")
        (self.library / events.LOGS).write_text("フォルダでない")
        self.tool(env, 1)
        (self.library / events.LOGS).unlink()
        self.tool(env, 2)
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(self.counts(), [("cse_a", 2)])

    def test_a_broken_file_is_reported_and_the_rest_is_counted(self):
        env = self.machine("cse_a")
        self.tool(env, 1)
        (self.library / events.LOGS / "cse_x.db").write_bytes(b"x" * 5000)
        with mock.patch.dict(os.environ, env, clear=True):
            found, size, unread = events.find(events.db_path())
        self.assertEqual((size, unread), (1, ["cse_x"]))

    def test_the_pc_keeps_its_own_file(self):
        for extra in ({"CLAUDE_CODE_REMOTE": ""}, {"CLAUDE_CODE_PROJECTS_SESSION": ""}, {"AGENT_COORDINATOR_LIBRARY": str(self.root / "none")}):
            with mock.patch.dict(os.environ, self.machine("cse_a", **extra), clear=True):
                self.assertEqual(events.db_path(), self.root / "cse_a" / "events.db")


class Concurrency(unittest.TestCase):
    def test_parallel_hook_processes_lose_no_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "AGENT_COORDINATOR_DATA": tmp}
            procs = [subprocess.Popen([sys.executable, str(HOOK)], stdin=subprocess.PIPE, env=env, text=True, encoding="utf-8", errors="replace") for _ in range(30)]
            for i, p in enumerate(procs):
                p.stdin.write(json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": f"c{i}"}, "cwd": tmp}))
                p.stdin.close()
            self.assertEqual({p.wait() for p in procs}, {0})
            self.assertEqual(len(events.find(pathlib.Path(tmp) / "events.db", 100)[0]), 30)

    def test_parallel_writers_lose_no_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = pathlib.Path(tmp) / "events.db"
            code = ("import sys, pathlib; sys.path.insert(0, %r); import events\n"
                    "for k in range(40): events.record(pathlib.Path(sys.argv[1]), kind='tool', summary=sys.argv[2] + str(k))\n") % str(PLUGIN / "scripts")
            procs = [subprocess.Popen([sys.executable, "-c", code, str(db), f"p{i}-"]) for i in range(6)]
            self.assertEqual({p.wait() for p in procs}, {0})
            self.assertEqual(len(events.find(db, 1000)[0]), 240)


class HooksJson(unittest.TestCase):
    def test_conversations_started_before_the_update_are_not_stopped(self):
        """更新の前に始まった会話は、前の hooks.json で、外した hook を呼ぶ。"""
        for name in ("check_pending", "check_reply_shape", "check_artifact_read", "check_agent_call"):
            r = subprocess.run([sys.executable, str(PLUGIN / f"hooks/{name}.py")], input="{}", capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), name)
            self.assertNotIn(name, (PLUGIN / "hooks/hooks.json").read_text(encoding="utf-8"))

    def test_no_more_hooks_and_tools_than_needed(self):
        """減らした数を、増やさない。増やすときは、責務に必要な理由を PR に書いて、この数を変える。"""
        spec = importlib.util.spec_from_file_location("coordinator_mcp", PLUGIN / "scripts/mcp.py")  # 公式の MCP SDK と、同じ名前
        mcp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mcp)
        groups = json.loads((PLUGIN / "hooks/hooks.json").read_text(encoding="utf-8"))["hooks"].values()
        self.assertEqual(sum(len(g["hooks"]) for event in groups for g in event), 21)
        self.assertEqual(len(mcp.TOOLS), 11)

    def test_recording_hooks_are_registered_and_exist(self):
        hooks = json.loads((PLUGIN / "hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
        for event in ("PostToolUse", "PostToolUseFailure", "UserPromptSubmit", "Stop", "SubagentStop", "PreCompact", "Notification"):
            cmds = [h["command"] for g in hooks[event] for h in g["hooks"]]
            self.assertTrue(any("record_event.py" in c for c in cmds), event)
        self.assertEqual(set(hook.KIND) - set(hooks), set())
        for g in hooks.values():
            for entry in g:
                for h in entry["hooks"]:
                    script = h["command"].split("${CLAUDE_PLUGIN_ROOT}/")[1].rstrip('"')
                    self.assertTrue((PLUGIN / script).exists(), script)


if __name__ == "__main__":
    unittest.main()
