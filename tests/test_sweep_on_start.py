import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/sweep_on_start.py"
os.environ.pop("AGENT_COORDINATOR_ROLE", None)  # スレッドの中で動かしても、同じ結果にする
spec = importlib.util.spec_from_file_location("sweep_on_start", SCRIPT)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def run_main(raw, run):
    with mock.patch.object(hook.subprocess, "run", run), mock.patch("sys.stdin") as stdin, mock.patch("sys.stdout") as out:
        stdin.read.return_value = raw
        code = hook.main()
    return code, "".join(c.args[0] for c in out.write.call_args_list)


class SweepOnStart(unittest.TestCase):
    def test_coordinator_start_runs_sweep_in_its_directory_and_prints_nothing(self):
        calls = []
        code, out = run_main(json.dumps({"agent_type": "agent-coordinator:coordinator", "cwd": "/repo"}),
                             lambda cmd, **kw: calls.append((cmd, kw)) or subprocess.CompletedProcess(cmd, 0, "片づける：x\n", ""))
        self.assertEqual((code, out), (0, ""))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0][1:], [str(hook.THREAD), "sweep"])
        self.assertEqual(calls[0][1]["cwd"], "/repo")

    def test_thread_other_roles_and_bad_input_do_not_run_sweep(self):
        calls = []
        for raw in (json.dumps({"agent_type": "agent-coordinator:thread", "cwd": "/repo"}), json.dumps({"cwd": "/repo"}), "not json", json.dumps({"agent_type": "agent-coordinator:coordinator"})):
            self.assertEqual(run_main(raw, lambda cmd, **kw: calls.append(cmd))[0], 0)
        self.assertEqual(calls, [])

    def test_a_failing_sweep_does_not_stop_the_session(self):
        def boom(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, 60)
        self.assertEqual(run_main(json.dumps({"agent_type": "agent-coordinator:coordinator", "cwd": "/repo"}), boom), (0, ""))

    def test_the_hook_is_registered_for_session_start(self):
        hooks = json.loads((SCRIPT.parents[1] / "hooks" / "hooks.json").read_text())["hooks"]["SessionStart"]
        self.assertTrue(any("sweep_on_start.py" in h["command"] for g in hooks for h in g["hooks"]))


if __name__ == "__main__":
    unittest.main()
