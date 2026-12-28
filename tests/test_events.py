import contextlib
import datetime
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
import effects  # noqa: E402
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

    def test_record_and_recent_in_order(self):
        events.record(self.db, kind="tool", tool="Bash", summary="ls")
        events.record(self.db, kind="stop")
        self.assertEqual([r["kind"] for r in events.recent(self.db)], ["tool", "stop"])
        self.assertEqual([r["kind"] for r in events.recent(self.db, 1)], ["stop"])

    def test_recent_filters_by_repo(self):
        events.record(self.db, kind="a", repo="/r1")
        events.record(self.db, kind="b", repo="/r2")
        self.assertEqual([r["kind"] for r in events.recent(self.db, 30, "/r2")], ["b"])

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
        self.assertEqual(len(events.recent(self.db)[0]["summary"]), 200)

    def test_accept_text_is_kept_up_to_1000(self):
        events.record(self.db, kind="accept", summary="い" * 900)
        events.record(self.db, kind="accept", summary="い" * 1500)
        self.assertEqual([len(r["summary"]) for r in events.recent(self.db)], [900, 1000])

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
        return events.recent(self.data / "events.db")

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


class CostReport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = pathlib.Path(self.tmp.name) / "events.db"
        self.t0 = 1_000_000.0

    def rec(self, ts, **kw):
        import time
        with mock.patch.object(events.time, "time", return_value=self.t0 + ts):
            events.record(self.db, repo="/r", **kw)

    def stop(self, ts, session, thread, i, r, w, o, kind="stop", **kw):
        self.rec(ts, kind=kind, session=session, thread=thread, model="m", input_tokens=i, cache_read_tokens=r, cache_write_tokens=w, output_tokens=o, **kw)

    def test_empty_database(self):
        rep = events.cost_report(self.db, "/r")
        self.assertEqual((rep["threads"], rep["total_cost"], rep["reused"]), ([], 0.0, []))

    def transcript(self, session, first_write, project="p1"):
        d = pathlib.Path(self.tmp.name) / "projects" / project
        d.mkdir(parents=True, exist_ok=True)
        lines = [{"type": "user", "message": {"role": "user", "content": "x"}},
                 {"type": "assistant", "message": {"id": "m1", "role": "assistant", "usage": {"input_tokens": 2, "cache_creation_input_tokens": first_write, "cache_read_input_tokens": 0, "output_tokens": 5}}},
                 {"type": "assistant", "message": {"id": "m2", "role": "assistant", "usage": {"input_tokens": 1, "cache_creation_input_tokens": 999, "cache_read_input_tokens": 5, "output_tokens": 5}}}]
        (d / f"{session}.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")

    def report(self):
        return events.cost_report(self.db, "/r", projects=pathlib.Path(self.tmp.name) / "projects")

    def test_cost_uses_last_cumulative_stop_per_session_and_weights(self):
        self.rec(0, kind="thread_start", thread="a", summary="agent=x session=s1")
        self.stop(10, "s1", "a", 1, 100, 1000, 10)
        self.stop(20, "s1", "a", 3, 400, 1000, 30)
        self.transcript("s1", 400)
        rep = self.report()
        t = rep["threads"][0]
        self.assertEqual((t["name"], t["sessions"], t["tokens"]), ("a", 1, [3, 400, 1000, 30]))
        self.assertAlmostEqual(t["cost"], 3 + 40 + 2000 + 150)

    def test_first_write_comes_from_the_first_response_even_with_one_stop(self):
        """停止が 1 件しか無いスレッドでも、「初回」と「全体」を分ける。停止の累積を初回として数えない。"""
        self.rec(0, kind="thread_start", thread="a", summary="agent=x session=s1")
        self.stop(10, "s1", "a", 3, 400, 1000, 30)
        self.transcript("s1", 400)
        rep = self.report()
        t = rep["threads"][0]
        self.assertAlmostEqual(t["first_write"], (400 + 2) * 2)
        self.assertAlmostEqual(rep["first_write_cost"] / rep["first_base_cost"], 804 / 2193)
        self.assertEqual(rep["unknown"], 0)

    def test_session_without_a_readable_transcript_is_counted_as_unknown(self):
        self.rec(0, kind="thread_start", thread="a", summary="agent=x session=s1")
        self.stop(10, "s1", "a", 3, 400, 1000, 30)
        rep = self.report()
        self.assertIsNone(rep["threads"][0]["first_write"])
        self.assertEqual((rep["unknown"], rep["first_base_cost"]), (1, 0.0))

    def test_session_id_with_a_slash_is_not_looked_up(self):
        self.assertIsNone(events.first_turn_write("../x", pathlib.Path(self.tmp.name)))

    def timed_transcript(self, session, steps, project="p1"):
        """steps: [(秒, 書き込み)]。応答の時刻を、基準から秒でずらして書く。"""
        d = pathlib.Path(self.tmp.name) / "projects" / project
        d.mkdir(parents=True, exist_ok=True)
        base = datetime.datetime(2026, 12, 13, 0, 0, 0, tzinfo=datetime.timezone.utc)
        lines = []
        for n, (sec, w) in enumerate(steps):
            at = (base + datetime.timedelta(seconds=sec)).isoformat().replace("+00:00", "Z")
            lines.append({"type": "assistant", "timestamp": at, "message": {"id": f"m{n}", "role": "assistant", "usage": {"input_tokens": 1, "cache_creation_input_tokens": w, "cache_read_input_tokens": 0, "output_tokens": 1}}})
        (d / f"{session}.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")

    def test_expired_rewrites_count_only_gaps_over_the_cache_ttl(self):
        projects = pathlib.Path(self.tmp.name) / "projects"
        self.timed_transcript("s1", [(0, 9000), (60, 100), (60 + 3601, 8000), (60 + 3601 + 10, 50), (60 + 3601 + 10 + 3601, 7000)])
        self.assertEqual(events.expired_rewrites("s1", projects), (2, (8000 + 1) + (7000 + 1)))

    def test_exactly_one_hour_is_not_expired_and_unreadable_is_none(self):
        projects = pathlib.Path(self.tmp.name) / "projects"
        self.timed_transcript("s1", [(0, 9000), (3600, 100)])
        self.assertEqual(events.expired_rewrites("s1", projects), (0, 0))
        self.assertIsNone(events.expired_rewrites("nothing", projects))
        self.assertIsNone(events.expired_rewrites("../x", projects))

    def test_cost_report_adds_expired_rewrites_per_thread(self):
        self.rec(0, kind="thread_start", thread="a", summary="agent=x session=s1")
        self.stop(10, "s1", "a", 3, 400, 20000, 30)
        self.timed_transcript("s1", [(0, 9000), (7200, 8000)])
        rep = self.report()
        t = rep["threads"][0]
        self.assertEqual((t["expired"], rep["expired"]), (1, 1))
        self.assertAlmostEqual(t["expired_write"], (8000 + 1) * 2)

    def test_threads_without_name_are_joined_by_session_and_subagents_are_added(self):
        self.rec(0, kind="thread_start", thread="a", summary="agent=x session=s1")
        self.stop(10, "s1", None, 1, 0, 100, 1)
        self.stop(11, "s1", None, 1, 0, 50, 1, kind="subagent_stop", agent_id="g1")
        self.stop(12, "s1", None, 2, 0, 150, 2)
        t = events.cost_report(self.db, "/r")["threads"][0]
        self.assertEqual(t["tokens"], [3, 0, 200, 3])

    def test_prs_and_accepts_are_counted_and_other_repos_ignored(self):
        self.rec(0, kind="thread_start", thread="a", summary="session=s1")
        self.stop(5, "s1", "a", 1, 0, 10, 1)
        self.rec(6, kind="accept", thread="a", summary="x")
        self.rec(7, kind="thread_merge", thread="a")
        events.record(self.db, repo="/else", kind="thread_start", thread="zz", summary="session=s9")
        rep = events.cost_report(self.db, "/r")
        self.assertEqual([(t["name"], t["prs"], t["accepts"]) for t in rep["threads"]], [("a", 1, 1)])

    def test_new_thread_right_after_another_ended_is_reported(self):
        self.rec(0, kind="thread_start", thread="a")
        self.rec(100, kind="thread_merge", thread="a")
        self.rec(700, kind="thread_start", thread="b")
        self.rec(100 + 4000, kind="thread_start", thread="c")
        rep = events.cost_report(self.db, "/r")
        self.assertEqual(rep["reused"], [("b", "a", 600)])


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

    def test_ended_thread_is_still_counted_from_another_thread(self):
        a, b = self.machine("cse_a"), self.machine("cse_b")
        self.hook(a, hook_event_name="UserPromptSubmit", prompt='<wake reason="mention"> <project id="chan_1"> <thread ts="cmsg_A">')
        self.tool(a, 1)
        self.tool(a, 2, "PostToolUseFailure")
        self.tool(b, 1)
        self.assertFalse((self.root / "cse_a").exists())  # マシンの中には何も無い。消えても失わない
        with mock.patch.dict(os.environ, b, clear=True):
            rep = events.totals(events.db_path())
            self.assertEqual([(t["name"], t["count"], t["failed"], t["tool_ms"]) for t in rep["threads"]], [("cmsg_A", 3, 1, 120000), ("cse_b", 1, 0, 60000)])
            self.assertEqual(rep["unread"], [])
            self.assertEqual([r["summary"] for r in events.recent(events.db_path(), 2)], ["c2", "c1"])
        out = subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "totals"], cwd=self.root, env=b, capture_output=True, text=True, encoding="utf-8")
        self.assertIn("合計 2 スレッド、4 件、失敗 1 件、ツールの実行時間 3.0 分", out.stdout, out.stderr)

    def checklist(self, env, minutes=0, tool="mcp__hearthbot__update_progress_checklist", event="PostToolUse", text="✓ 変換"):
        """依頼から minutes 分が過ぎたことにして、ツールを使った後の hook の出力を返す。"""
        for file in self.library.rglob("*.db"):
            with contextlib.closing(sqlite3.connect(file)) as con, con:
                con.execute("DROP TRIGGER IF EXISTS events_no_update")  # ログは追記だけなので、テストの間だけ外す
                con.execute("UPDATE events SET ts = ts - ?", [minutes * 60])
        data = {"cwd": str(self.root), "session_id": "s-" + env["CLAUDE_CODE_REMOTE_SESSION_ID"], "hook_event_name": event, "tool_name": tool, "tool_input": {"text": text}}
        r = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(data), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout and json.loads(r.stdout)["hookSpecificOutput"]

    ASK = '<wake reason="mention"><message trigger="true" from="human" trust="principal" id="cmsg_1">移行して</message></wake>'

    def test_progress_is_asked_when_a_work_moves_on_without_a_word(self):
        a = self.machine("cse_a")
        self.assertEqual(self.checklist(a), "")  # 依頼がまだ無い
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.assertEqual(self.checklist(a, 10), "")
        out = self.checklist(a, 10)
        self.assertEqual((out["hookEventName"], "20 分" in out["additionalContext"], "post_message で、このスレッドに「途中経過：" in out["additionalContext"]), ("PostToolUse", True, True))
        self.assertIn("プロジェクトの要点の「長い作業の途中経過」の行（ユーザーの希望）に従う", out["additionalContext"])
        self.assertNotIn("permissionDecision", out)
        self.assertEqual(self.checklist(a), "")  # 案内した直後は、もう一度案内しない
        self.assertEqual(self.checklist(a, 20, tool="Bash"), "")
        self.assertEqual(self.checklist(a, event="PostToolUseFailure"), "")
        self.assertEqual(self.checklist({**a, "CLAUDE_CODE_REMOTE": ""}), "")  # クラウドのスレッドだけ
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)  # 次の依頼からは、数え直す
        self.assertEqual(self.checklist(a, 10), "")
        self.send(a, "post_message", "result")  # どの返信も、連絡に数える
        self.assertEqual(self.checklist(a, 10), "")
        self.send(a, "post_message", event="PostToolUseFailure")  # 届かなかった返信は、数えない
        self.assertIn("20 分", self.checklist(a, 10)["additionalContext"])

    def wait(self, env, minutes=0, **data):
        """依頼から minutes 分が過ぎた後に、連絡せずに応答を終える。hook が、1 回だけ止めて渡した案内を返す。"""
        self.assertEqual(self.checklist(env, minutes, tool="mcp__hearthbot__no_reply_needed"), "")  # 終えた後に足しても、次の知らせまで伝わらない
        data = {"cwd": str(self.root), "session_id": "s-" + env["CLAUDE_CODE_REMOTE_SESSION_ID"], "hook_event_name": "PreToolUse", "tool_name": "mcp__hearthbot__no_reply_needed", "tool_input": {}, **data}
        r = subprocess.run([sys.executable, str(HOOK.with_name("check_notices.py"))], input=json.dumps(data), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        if not r.stdout:
            return ""
        found = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual(found["permissionDecision"], "deny")
        self.assertIn("もう一度行う", found["permissionDecisionReason"])
        return found["permissionDecisionReason"]

    def test_progress_is_asked_before_a_silent_wait_with_unfinished_work(self):
        a = self.machine("cse_a")
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.tool(a, 1)
        self.assertEqual(self.wait(a, 10), "")  # チェックリストが無い
        self.checklist(a, text="検索\n\n✓ 実装\n✱ 検証\n○ PRの作成")
        self.send(a, "post_message", "result")
        self.hook(a, hook_event_name="PostToolUse", tool_name="mcp__claude-code-remote__send_later", tool_input={})  # 再開の予約は、作業に数えない
        self.assertEqual(self.wait(a, 10), "")  # 最後の連絡の後に、作業をしていない
        self.send(a, "post_message", "result")
        self.tool(a, 2)
        self.assertEqual(self.wait(a, 4), "")
        out = self.wait(a, 2)
        self.assertEqual(("6 分" in out, "待機に入る" in out, "待っている物がユーザーの答えだけのとき" in out), (True, True, True))
        self.assertEqual(self.wait(a), "")  # 送らないと判断して、もう一度終えるとき
        self.assertEqual(self.wait(a, 10), "")  # 何も進まずに、待機が続くとき
        self.tool(a, 3)
        self.assertEqual(self.wait(a, 6, agent_id="sub"), "")
        self.assertIn("16 分", self.wait(a))
        self.tool(a, 4)
        self.checklist(a, text="✓ 実装\n✓ 検証\n✓ PRの作成")
        self.assertEqual(self.wait(a, 10), "")  # 全部終わっている
        with mock.patch.dict(os.environ, a, clear=True):
            self.assertEqual([t["wait"] for t in effects.progress(events.db_path())[0]], [True, True])
            self.assertFalse([r for r in events.read(events.db_path()) if "検証" in str(r["summary"])])  # チェックリストの本文は保存しない

    def test_the_state_of_all_work_is_asked_for_in_the_chat_when_threads_moved_on(self):
        chat, b = self.machine("cse_chat"), self.machine("cse_b")
        self.hook(chat, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.hook(b, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.send(chat, "post_message", "result")
        self.hook(chat, hook_event_name="UserPromptSubmit", prompt='<wake reason="thread-activity"><thread ts="cmsg_B"></thread></wake>')
        self.assertEqual(self.wait(chat, 40), "")  # どの作業も進んでいない
        self.send(chat, "post_message", "result")
        self.checklist(b, text="✓ 実装\n✱ 検証")
        self.assertEqual(self.wait(chat, 20), "")  # 会話から 30 分以内
        out = self.wait(chat, 15)
        self.assertEqual([x in out for x in ("35 分", "「今の状況」", "「長い作業の途中経過」の行", "不在の間も", "このスレッドに")], [True, True, True, True, False])
        self.assertEqual(self.wait(chat, 10), "")  # 案内は、30 分に 1 回まで
        self.send(chat, "post_message", kind=None, text="**今の状況**\n検索画面：検証中")
        self.assertEqual(self.wait(chat, 40), "")  # 投稿の後に、進んでいない
        self.send(chat, "ask_decision", "needs_you")  # チャットのカードも、連絡に数える
        self.checklist(b, text="✓ 実装\n✓ 検証\n✱ PR")
        self.assertEqual(self.wait(chat, 20), "")
        with mock.patch.dict(os.environ, chat, clear=True):
            self.assertEqual([(t["chat"], t["result"], bool(t["shown"])) for t in effects.progress(events.db_path())[0] if t["chat"]], [(True, "sent", True)])
            self.assertIn("チャットへの状況の投稿、35 分", subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "effects", "progress"], cwd=self.root, env=chat, capture_output=True, text=True, encoding="utf-8").stdout)

    def test_progress_is_counted_from_the_first_notice_without_a_message_of_the_user(self):
        a = self.machine("cse_a")
        self.hook(a, hook_event_name="UserPromptSubmit", prompt="<coordinator-relay>移行して</coordinator-relay>")
        self.assertEqual(self.checklist(a, 10), "")
        self.hook(a, hook_event_name="UserPromptSubmit", prompt="<system-reminder>通知</system-reminder>")
        self.assertIn("20 分", self.checklist(a, 10)["additionalContext"])

    def test_progress_is_counted_only_from_the_messages_of_the_same_thread(self):
        a, b = self.machine("cse_a"), self.machine("cse_b")
        self.hook(b, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.checklist(b, 20)
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        self.send(a, "post_message")
        self.assertEqual(self.checklist(a, 10), "")
        self.assertIn("20 分", self.checklist(b, 10)["additionalContext"])  # 利用者が、ほかのスレッドで話した後

    def test_progress_is_counted_from_the_newest_work_the_thread_took_on(self):
        a, b = self.machine("cse_a"), self.machine("cse_b")
        take = lambda env: subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "claim", "検索画面", "改善"], cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8", check=True)
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=self.ASK)
        take(b)  # ほかのスレッドの担当では、数え直さない
        self.assertIn("90 分", self.checklist(a, 90)["additionalContext"])
        self.checklist(a, 90)
        take(a)  # 画面のボタンで届いた依頼は、発言が無いので、担当を保存した時刻から数える
        self.assertEqual(self.checklist(a, 10), "")
        self.assertIn("20 分", self.checklist(a, 10)["additionalContext"])

    def send(self, env, tool, kind="progress", event="PostToolUse", text="**途中経過**：秘密の本文が完了。次は検証"):
        self.hook(env, hook_event_name=event, tool_name=f"mcp__hearthbot__{tool}", tool_input={"text": text, "update_type": kind})

    def outcome(self, env):
        with mock.patch.dict(os.environ, env, clear=True):
            found, unread = effects.progress(events.db_path())
            self.assertEqual(unread, [])
            return [(t["name"], t["result"], bool(t["sent"]), bool(t["shown"])) for t in reversed(found)]

    def test_what_came_of_asking_for_progress_is_kept(self):
        thread = "cmsg_01SbLH1TdkQFjV8xnmnoFqvkJbf4UV3eY3RUwBxnx3upQm"
        a, b, c = self.machine("cse_a"), self.machine("cse_b"), self.machine("cse_c")
        ask = lambda ts: f'<wake reason="mention"> <project id="chan_1"> <thread ts="{ts}"><message trigger="true" from="human" trust="principal" id="1">移行して</message></thread></project></wake>'
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=ask(thread))
        self.hook(b, hook_event_name="UserPromptSubmit", prompt=ask("cmsg_B"))
        self.checklist(b, 10)  # 短い作業は、数えない
        self.assertEqual(self.outcome(c), [])
        self.send(b, "post_message")  # 促す前に、自分から表示した
        self.assertEqual(self.outcome(c), [("cmsg_B", "own", True, True)])
        self.checklist(a, 30)
        self.assertEqual(self.outcome(c)[1:], [(thread, "waiting", False, False)])
        self.send(a, "post_message", "needs_you")  # 進捗ではない
        self.checklist(a, 16)
        self.assertEqual(self.outcome(c)[1:], [(thread, "none", False, False), (thread, "waiting", False, False)])
        self.send(a, "post_message", event="PostToolUseFailure")
        self.assertEqual(self.outcome(c)[-1], (thread, "failed", False, False))
        self.send(a, "post_message", text="依頼を確認しました。途中経過も送ります")  # 依頼への返事も progress だが、途中経過ではない
        self.send(b, "post_message")  # ほかのスレッドの表示は、このスレッドを促した結果にしない
        self.assertEqual(self.outcome(c)[-2:], [(thread, "failed", False, False), ("cmsg_B", "own", True, True)])
        self.send(a, "post_message")
        self.assertEqual([t for t in self.outcome(c) if t[0] == thread], [(thread, "none", False, False), (thread, "sent", True, True)])
        self.checklist(a, 16)
        self.send(a, "message_coordinator")  # 0.63.0 より前の連絡は、表示に数えない
        self.assertEqual(self.outcome(c)[-1], (thread, "sent", True, False))
        run = lambda *args: subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "effects", *args], cwd=self.root, env=c, capture_output=True, text=True, encoding="utf-8")
        self.assertIn("進捗の連絡）\t3\t2\t0\t1\t0\t3\n", run().stdout)
        out = run("progress")
        self.assertIn("進捗の連絡を促した件と、自分から表示した件 5 件", out.stdout, out.stderr)
        self.assertEqual(out.stdout.count("スレッド cmsg_B\t促す前に表示した"), 2)
        self.assertEqual((out.stdout.count("連絡：なし"), out.stdout.count("作業中のスレッドかチャットへの表示：")), (1, 2))
        with mock.patch.dict(os.environ, c, clear=True):
            self.assertFalse([r for r in events.read(events.db_path()) if "秘密" in str(r["summary"])])  # 本文は保存しない
            self.assertEqual({t["name"]: t["count"] for t in events.totals(events.db_path())["threads"]}[thread], 9)  # 届いた依頼 1 件と、操作 8 件。促した行は、操作の件数に足さない

    def test_coordinator_told_about_a_thread_is_not_counted_as_that_thread(self):
        a, c = self.machine("cse_a"), self.machine("cse_c")
        told = '<wake reason="thread-activity" current-time="2026-12-26T08:11:14Z">\n  <project id="chan_1" type="project">\n    <thread ts="cmsg_A">'
        self.hook(a, hook_event_name="UserPromptSubmit", prompt=told.replace("thread-activity", "mention"))
        self.hook(c, hook_event_name="UserPromptSubmit", prompt=told)
        with mock.patch.dict(os.environ, c, clear=True):
            self.assertEqual([r["thread"] for r in events.recent(events.db_path(), 1)], [None])
            events.record_here(kind="prompt", thread="cmsg_A", summary=told)  # 0.45.0 が保存した行
            events.record_here(kind="prompt", thread="cmsg_A", summary=told.replace("thread-activity", "thread-message"))  # 0.45.1 が保存した行
            events.record_here(kind="prompt", thread="cmsg_A", summary=told.replace("thread-activity", "mention"))
            self.assertEqual([(t["name"], t["count"]) for t in events.totals(events.db_path())["threads"]], [("cmsg_A", 1), ("cse_c", 4)])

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

    def totals_of(self, env):
        with mock.patch.dict(os.environ, env, clear=True):
            return [(t["name"], t["count"]) for t in events.totals(events.db_path())["threads"]]

    def test_pc_thread_is_counted_after_collecting_and_never_twice(self):
        cloud = self.machine("cse_a")
        self.tool(cloud, 1)
        pc = self.pc(("s1", 50, "chan_1"))
        raw, told = self.fetch(pc, cloud)
        self.assertIn(events.PACK, raw)
        self.assertNotIn(events.PACK, told)  # ログの中身は、会話に渡さない
        self.assertIn("受け取った 50 件のうち、新しい分は 50 件", told)
        self.assertEqual(self.totals_of(cloud), [("cse_a", 1), ("cmsg_s1（PC）", 50)])
        self.assertIn("新しい分は 0 件", self.fetch(pc, cloud)[1])
        self.pc(("s1", 3, "chan_1"))
        self.assertIn("新しい分は 3 件", self.fetch(pc, cloud, after=50)[1])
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

    def test_two_threads_writing_at_once_lose_no_rows(self):
        code = "import sys; sys.path.insert(0, %r); import events\nfor k in range(50): events.record_here(kind='tool', summary=str(k))" % str(PLUGIN / "scripts")
        procs = [subprocess.Popen([sys.executable, "-c", code], env=self.machine(n)) for n in ("cse_a", "cse_b")]
        self.assertEqual([p.wait() for p in procs], [0, 0])
        with mock.patch.dict(os.environ, self.machine("cse_c"), clear=True):
            self.assertEqual([t["count"] for t in events.totals(events.db_path())["threads"]], [50, 50])

    def test_what_failed_can_be_read_from_another_thread(self):
        a, b = self.machine("cse_a"), self.machine("cse_b")
        long = "Exit code 1\n" + "x" * 3000 + "\nKeyError: 'id'"
        for error in ("git のリポジトリの中で\n実行してください", "git のリポジトリの中で\n実行してください", long):
            self.hook(a, hook_event_name="PostToolUseFailure", tool_name="Bash", tool_input={"command": "x"}, error=error)
        self.hook(a, hook_event_name="PostToolUse", tool_name="Bash", tool_input={"command": "x"}, tool_response="秘密の出力")
        self.assertNotIn("秘密の出力".encode(), next(self.library.glob("*/cse_a.db")).read_bytes())
        with mock.patch.dict(os.environ, b, clear=True):
            groups, unread = events.failures(events.db_path())
        self.assertEqual([(g["count"], g["threads"]) for g in groups], [(1, ["cse_a"]), (2, ["cse_a"])])
        self.assertTrue(groups[0]["error"].startswith("Exit code 1") and groups[0]["error"].endswith("KeyError: 'id'") and len(groups[0]["error"]) <= events.ERROR_MAX)
        out = subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "failures"], cwd=self.root, env=b, capture_output=True, text=True, encoding="utf-8")
        self.assertIn("失敗した操作 3 件、2 種類", out.stdout, out.stderr)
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
        out = subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "failures"], cwd=self.root, env=a, capture_output=True, text=True, encoding="utf-8")
        self.assertIn("失敗した操作 3 件、2 種類", out.stdout, out.stderr)  # 色だけが違うエラーは、1 種類
        self.assertIn("エラー：FAIL a.test.ts > 合計 [2 件]\n", out.stdout)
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
            found, unread = events.said(events.db_path())
            self.assertEqual([(s["name"], s["text"]) for s in found], [("cmsg_A", "長" * 999 + "…"), ("cmsg_A", "これ、 古い <UI> だよ？")])
            talk, tools = events.said_after(events.db_path(), found[1]["key"])
            self.assertEqual([(r["summary"], r["success"]) for r in tools], [("c1", 1), ("c2", 0)])
            self.assertEqual(events.said_after(events.db_path(), "cse_a:0"), (None, []))
            self.assertEqual({t["name"]: t["count"] for t in events.totals(events.db_path())["threads"]}["cmsg_A"], 8)  # 発言の本文は、操作の件数に足さない
        run = lambda *args: subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "said", *args], cwd=self.root, env=c, capture_output=True, text=True, encoding="utf-8")
        self.assertIn("利用者の発言 2 件（新しい順に 1 件）", run("1").stdout)
        self.assertIn("次の発言までの操作 2 件（古い順）", run("--after", found[1]["key"]).stdout)
        self.assertNotEqual(run("--after", "cse_a:0").returncode, 0)

    def on_pc(self, session, later, text, thread="cmsg_A"):
        """PC のスレッドが、クラウドの発言の later 秒後に受け取った発言。thread が None なら、どのスレッドの物か分からない。"""
        path = self.library / events.LOGS / f"pc-0123abcd-{session}--cse_a.db"
        with mock.patch.object(events.time, "time", return_value=events.time.time() + later):
            if thread:
                events.record(path, kind="prompt", summary=f'<wake reason="mention"> <project id="chan_1"> <thread ts="{thread}">', session=session)
            events.record(path, kind="said", summary=text, session=session)

    def listed(self, env):
        with mock.patch.dict(os.environ, env, clear=True):
            return [(s["name"], s["text"]) for s in reversed(events.said(events.db_path())[0])]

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
            rep = {t["name"]: (t["count"], t["tokens"]) for t in events.totals(events.db_path())["threads"]}
        self.assertEqual(rep, {"cmsg_A": (1, [201, 2010, 402, 603]), "cse_b": (3, None), "cse_c": (1, None), "cse_old": (0, [10, 100, 20, 30])})

    def test_rows_are_counted_per_version_and_old_files_are_kept(self):
        a = self.machine("cse_a")
        folder = self.library / events.LOGS
        folder.mkdir()
        con = sqlite3.connect(folder / "cse_a.db")
        con.executescript(events.SCHEMA.replace(",\n  version TEXT,\n  error TEXT", ""))
        con.execute("INSERT INTO events (ts, kind, tool, success) VALUES (1, 'tool', 'Bash', 0)")
        con.commit()
        con.close()
        with mock.patch.dict(os.environ, a, clear=True):
            self.assertEqual(events.failures(events.db_path())[0][0]["error"], None)  # 列を足す前に読む
            self.tool(a, 1)
            versions = events.totals(events.db_path())["versions"]
        self.assertEqual(versions, [dict(version=None, count=1, failed=1), dict(version=events.version(), count=1, failed=0)])

    def test_unwritable_library_falls_back_to_the_machine(self):
        env = self.machine("cse_a")
        (self.library / events.LOGS).write_text("フォルダでない")
        self.tool(env, 1)
        (self.library / events.LOGS).unlink()
        self.tool(env, 2)
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual([(t["name"], t["count"]) for t in events.totals(events.db_path())["threads"]], [("cse_a", 2)])

    def test_a_broken_file_is_reported_and_the_rest_is_counted(self):
        env = self.machine("cse_a")
        self.tool(env, 1)
        (self.library / events.LOGS / "cse_x.db").write_bytes(b"x" * 5000)
        with mock.patch.dict(os.environ, env, clear=True):
            rep = events.totals(events.db_path())
        self.assertEqual(([t["count"] for t in rep["threads"]], rep["unread"]), ([1], ["cse_x"]))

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
            self.assertEqual(len(events.recent(pathlib.Path(tmp) / "events.db", 100)), 30)

    def test_parallel_writers_lose_no_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = pathlib.Path(tmp) / "events.db"
            code = ("import sys, pathlib; sys.path.insert(0, %r); import events\n"
                    "for k in range(40): events.record(pathlib.Path(sys.argv[1]), kind='tool', summary=sys.argv[2] + str(k))\n") % str(PLUGIN / "scripts")
            procs = [subprocess.Popen([sys.executable, "-c", code, str(db), f"p{i}-"]) for i in range(6)]
            self.assertEqual({p.wait() for p in procs}, {0})
            self.assertEqual(len(events.recent(db, 1000)), 240)


class HooksJson(unittest.TestCase):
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
