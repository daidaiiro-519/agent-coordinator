import importlib.util
import io
import json
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator"
sys.path.insert(0, str(ROOT / "scripts"))
import events  # noqa: E402

spec = importlib.util.spec_from_file_location("check_notify", ROOT / "hooks/check_notify.py")
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

COORD = "agent-coordinator:coordinator"


class CheckNotify(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cwd = str(pathlib.Path(self.tmp.name).resolve())
        self.db = pathlib.Path(self.tmp.name) / "events.db"
        self.repo = events.repo_root(self.cwd)
        self.t = 1000.0

    def add(self, **fields):
        """記録を 1 行足す（時刻は、足した順に進める）。"""
        self.t += 1
        fields.setdefault("session", "s1")
        with mock.patch("time.time", return_value=self.t):
            events.record(self.db, repo=self.repo, **fields)

    def prompt(self, session="s1"):
        self.add(kind="prompt", session=session, summary="依頼")

    def start(self, name, kind="thread_start"):
        self.add(kind=kind, thread=name, session=None, summary="session=x")

    def send(self, name, success=1, session="s1"):
        self.add(kind="tool", tool="SendMessage", summary=f"to {name}", success=success, session=session)

    def decide(self, **over):
        data = {"hook_event_name": "Stop", "session_id": "s1", "cwd": self.cwd, "agent_type": COORD, "stop_hook_active": False}
        data.update(over)
        return hook.decide(json.dumps(data), self.db)

    def test_blocks_when_started_thread_has_no_message(self):
        self.prompt()
        self.start("fix-readme")
        result = self.decide()
        self.assertEqual(result["decision"], "block")
        self.assertIn("「fix-readme」", result["reason"])
        self.assertIn("notify_when_idle: true", result["reason"])

    def test_blocks_after_resume_too_and_lists_every_missing_thread(self):
        self.prompt()
        self.start("a-one")
        self.start("b-two", "thread_resume")
        self.send("a-one")
        self.assertIn("「b-two」", self.decide()["reason"])
        self.assertNotIn("a-one", self.decide()["reason"])

    def test_passes_when_message_was_sent_after_start(self):
        self.prompt()
        self.start("fix-readme")
        self.send("fix-readme")
        self.assertIsNone(self.decide())

    def test_message_sent_before_start_or_to_other_name_does_not_count(self):
        self.prompt()
        self.send("fix-readme")
        self.start("fix-readme")
        self.send("other-thread")
        self.assertEqual(self.decide()["decision"], "block")

    def test_failed_send_does_not_count(self):
        self.prompt()
        self.start("fix-readme")
        self.send("fix-readme", success=0)
        self.assertEqual(self.decide()["decision"], "block")

    def test_another_sessions_send_does_not_count(self):
        self.prompt()
        self.start("fix-readme")
        self.send("fix-readme", session="s2")
        self.assertEqual(self.decide()["decision"], "block")

    def test_passes_in_thread_role_and_without_role(self):
        self.prompt()
        self.start("fix-readme")
        self.assertIsNone(self.decide(agent_type="agent-coordinator:thread"))
        self.assertIsNone(self.decide(agent_type=None))
        with mock.patch.dict("os.environ", {"AGENT_COORDINATOR_ROLE": "thread"}):
            self.assertIsNone(self.decide(agent_type="agent-coordinator:thread"))
            self.assertEqual(self.decide()["decision"], "block")  # 環境変数が漏れていても、コーディネーターの入力なら判定する

    def test_passes_when_stop_hook_is_already_active(self):
        self.prompt()
        self.start("fix-readme")
        self.assertIsNone(self.decide(stop_hook_active=True))

    def test_ignores_threads_started_in_earlier_turns(self):
        self.prompt()
        self.start("old-thread")
        self.prompt()
        self.assertIsNone(self.decide())

    def test_passes_without_prompt_record_or_with_other_repo_or_session(self):
        self.start("fix-readme")
        self.assertIsNone(self.decide())
        self.prompt()
        self.assertIsNone(self.decide(session_id="s9"))
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.assertIsNone(self.decide(cwd=str(pathlib.Path(other.name).resolve())))

    def test_unreadable_input_or_database_passes(self):
        for raw in ["{not json", "", "[]", "null", '{"agent_type": "agent-coordinator:coordinator"}']:
            with self.subTest(raw=raw):
                self.assertIsNone(hook.decide(raw, self.db))
        self.prompt()
        self.start("fix-readme")
        bad = pathlib.Path(self.tmp.name) / "broken.db"
        bad.write_text("not a database")
        self.assertEqual(self.decide()["decision"], "block")  # 同じ入力で、読める記録なら止める
        self.assertIsNone(hook.decide(json.dumps({"agent_type": COORD, "session_id": "s1", "cwd": self.cwd}), bad))

    def test_main_prints_block_json_and_nothing_when_passing(self):
        self.prompt()
        self.start("fix-readme")
        raw = json.dumps({"session_id": "s1", "cwd": self.cwd, "agent_type": COORD})
        with mock.patch.object(events, "db_path", return_value=self.db), mock.patch("sys.stdin", io.StringIO(raw)):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(hook.main(), 0)
        self.assertEqual(json.loads(out.getvalue())["decision"], "block")
        self.send("fix-readme")
        with mock.patch.object(events, "db_path", return_value=self.db), mock.patch("sys.stdin", io.StringIO(raw)):
            out = io.StringIO()
            with redirect_stdout(out):
                hook.main()
        self.assertEqual(out.getvalue(), "")

    def test_hooks_json_runs_it_next_to_record_event_on_stop(self):
        stop = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]["Stop"][0]["hooks"]
        commands = [h["command"] for h in stop]
        self.assertTrue(any("record_event.py" in c for c in commands))
        self.assertTrue(any("check_notify.py" in c for c in commands))


if __name__ == "__main__":
    unittest.main()
