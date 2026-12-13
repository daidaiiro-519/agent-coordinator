import importlib.util
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator"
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
        old = {k: os.environ.pop(k, None) for k in ("CLAUDE_PLUGIN_DATA", "HOME")}
        os.environ["HOME"] = str(home)
        try:
            self.assertTrue(str(events.db_path()).endswith("data/agent-coordinator-agent-coordinator/events.db"))
            for n, age in (("agent-coordinator-inline", 0), ("agent-coordinator-synced", 100)):
                d = home / ".claude/plugins/data" / n; d.mkdir(parents=True); f = d / "events.db"; f.write_text("")
                os.utime(f, (1000 + age, 1000 + age))
            self.assertTrue(str(events.db_path()).endswith("agent-coordinator-synced/events.db"))
            os.environ["CLAUDE_PLUGIN_DATA"] = "/x/y"
            self.assertEqual(str(events.db_path()), "/x/y/events.db")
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
    return subprocess.run([sys.executable, str(HOOK)], input=raw if raw is not None else json.dumps(payload), env=env, capture_output=True, text=True)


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

    def test_other_events_record_nothing(self):
        run_hook({"hook_event_name": "SessionStart", "cwd": str(self.repo)}, self.data)
        self.assertFalse((self.data / "events.db").exists())


class Concurrency(unittest.TestCase):
    def test_parallel_hook_processes_lose_no_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "AGENT_COORDINATOR_DATA": tmp}
            procs = [subprocess.Popen([sys.executable, str(HOOK)], stdin=subprocess.PIPE, env=env, text=True) for _ in range(30)]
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
