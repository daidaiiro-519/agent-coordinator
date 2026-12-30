import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/check_write.py"
spec = importlib.util.spec_from_file_location("check_write", SCRIPT)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

MEM = "/home/u/.claude/projects/-home-u-repo/memory/MEMORY.md"


def call(path, role="thread", tool="Write", key="file_path"):
    return hook.decide(json.dumps({"tool_name": tool, "tool_input": {key: path}}), {"AGENT_COORDINATOR_ROLE": role} if role else {})


class CheckMemoryWrite(unittest.TestCase):
    def test_thread_writing_memory_is_denied(self):
        out = call(MEM)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("要点の変更", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_edit_and_other_files_in_memory_dir_are_denied(self):
        self.assertIsNotNone(call(MEM, tool="Edit"))
        self.assertIsNotNone(call("/home/u/.claude/projects/-p/memory/notes.md"))

    def test_notebook_path_is_checked(self):
        self.assertIsNotNone(call("/home/u/.claude/projects/-p/memory/n.ipynb", key="notebook_path"))

    def test_path_tricks_are_normalized(self):
        self.assertIsNotNone(call("/home/u/.claude/projects/-p/x/../memory/MEMORY.md"))

    def test_coordinator_and_other_sessions_may_write_memory(self):
        self.assertIsNone(call(MEM, role="coordinator"))
        self.assertIsNone(call(MEM, role=None))

    def test_thread_may_write_ordinary_files(self):
        self.assertIsNone(call("/home/u/repo/src/a.py"))
        self.assertIsNone(call("/home/u/repo/docs/memory/notes.md"))
        self.assertIsNone(call("/home/u/.claude/projects/-p/transcripts/a.jsonl"))

    def test_broken_input_is_allowed(self):
        for raw in ("", "x", "[1]", json.dumps({"tool_input": "s"})):
            self.assertIsNone(hook.decide(raw, {}))

    def test_registered_in_hooks_json(self):
        hooks = json.loads((SCRIPT.parent / "hooks.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        entry = [h for h in hooks if any("check_write.py" in x["command"] for x in h["hooks"])]
        self.assertEqual(len(entry), 1)
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            self.assertIn(tool, entry[0]["matcher"].split("|"))

    def test_runs_as_a_process(self):
        payload = json.dumps({"tool_input": {"file_path": MEM}})
        r = subprocess.run([sys.executable, str(SCRIPT)], input=payload, capture_output=True, text=True, encoding="utf-8", errors="replace", env={**os.environ, "AGENT_COORDINATOR_ROLE": "thread", "AGENT_COORDINATOR_DATA": tempfile.gettempdir(), "AGENT_COORDINATOR_LOCAL": tempfile.gettempdir()})
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

class CheckCoordinatorWrite(unittest.TestCase):
    C = "coordinator"

    def test_coordinator_may_write_memory_and_tmp(self):
        self.assertIsNone(call(MEM, role=self.C))
        self.assertIsNone(call("/tmp/approval-1.html", role=self.C))
        self.assertIsNotNone(call("/tmpfiles/a.html", role=self.C))
        with mock.patch.object(hook.tempfile, "gettempdir", return_value="C:\\Users\\u\\Temp"):
            self.assertIsNone(call("C:\\Users\\u\\Temp\\a.html", role=self.C))
            self.assertIsNotNone(call("C:\\Users\\u\\repo\\a.py", role=self.C))
        self.assertIsNone(call("/tmp/claude-1000/s/1/scratchpad/approval.json", role=self.C, tool="Edit"))

    def test_coordinator_other_files_are_denied(self):
        out = call("/home/u/repo/README.md", role=self.C)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("スレッドに渡して", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNotNone(call("/tmp/../home/u/repo/a.py", role=self.C, tool="Edit"))
        self.assertIsNotNone(call("/home/u/repo/n.ipynb", role=self.C, tool="NotebookEdit", key="notebook_path"))

    def test_other_sessions_are_not_limited(self):
        self.assertIsNone(call("/home/u/repo/README.md", role=None))
        self.assertIsNone(call("/home/u/repo/README.md"))


if __name__ == "__main__":
    unittest.main()
