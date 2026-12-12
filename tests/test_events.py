import importlib.util
import json
import pathlib
import sqlite3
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


if __name__ == "__main__":
    unittest.main()
