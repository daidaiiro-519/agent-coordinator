import importlib.util
import io
import json
import pathlib
import subprocess
import sys
import unittest

HOOK = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/inject_rules.py"
spec = importlib.util.spec_from_file_location("inject_rules", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

PROJECTS_ENV = {"CLAUDE_CODE_PROJECTS_SESSION": "1"}


def run(env, raw_input):
    out = io.StringIO()
    code = hook.inject(env, raw_input, out)
    return code, out.getvalue()


def event(source):
    return json.dumps({"hook_event_name": "SessionStart", "source": source})


class InjectRules(unittest.TestCase):
    def test_env_unset_prints_nothing(self):
        self.assertEqual(run({}, event("startup")), (0, ""))

    def test_env_zero_prints_nothing(self):
        self.assertEqual(run({"CLAUDE_CODE_PROJECTS_SESSION": "0"}, event("startup")), (0, ""))

    def test_startup_names_both_skills(self):
        code, out = run(PROJECTS_ENV, event("startup"))
        self.assertEqual(code, 0)
        output = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "SessionStart")
        self.assertIn("agent-coordinator:coordinator-rules", output["additionalContext"])
        self.assertIn("agent-coordinator:thread-rules", output["additionalContext"])
        self.assertEqual(output["additionalContext"], hook.START_MESSAGE)

    def test_compact_uses_compact_text(self):
        code, out = run(PROJECTS_ENV, event("compact"))
        self.assertEqual(code, 0)
        output = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(output["additionalContext"], hook.COMPACT_MESSAGE)
        self.assertNotEqual(hook.COMPACT_MESSAGE, hook.START_MESSAGE)

    def test_bad_input_prints_nothing(self):
        for raw in ["", "not json", "[1]"]:
            self.assertEqual(run(PROJECTS_ENV, raw), (0, ""))

    def test_script_runs_with_env(self):
        result = subprocess.run(
            [sys.executable, str(HOOK)],
            input=event("startup"),
            capture_output=True,
            text=True,
            env={"CLAUDE_CODE_PROJECTS_SESSION": "1"},
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("SessionStart", result.stdout)


if __name__ == "__main__":
    unittest.main()
