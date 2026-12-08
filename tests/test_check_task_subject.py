import importlib.util
import io
import json
import pathlib
import unittest

HOOK = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/check_task_subject.py"
spec = importlib.util.spec_from_file_location("check_task_subject", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

LIST_ENV = {"CLAUDE_CODE_TASK_LIST_ID": "work"}


def run(subject, env=LIST_ENV):
    err = io.StringIO()
    code = hook.check(env, json.dumps({"hook_event_name": "TaskCreated", "task_id": "1", "task_subject": subject}), err)
    return code, err.getvalue()


class CheckTaskSubject(unittest.TestCase):
    def test_valid_subject_passes(self):
        self.assertEqual(run("fix-warning: ビルドの警告が無害か調べる"), (0, ""))
        self.assertEqual(run("a1: x")[0], 0)

    def test_invalid_subjects_are_blocked_with_message(self):
        for subject in [
            "fix-warning ビルドの警告",
            "Fix-Warning: 目的",
            "fix-warning: ",
            "fix warning: 目的",
            "fix--warning: 目的",
            "-fix: 目的",
            "fix-warning:目的",
            "",
        ]:
            with self.subTest(subject=subject):
                code, err = run(subject)
                self.assertEqual(code, 2)
                self.assertIn("子の名前: 目的", err)
                self.assertIn("fix-warning: ビルドの警告が無害か調べる", err)

    def test_unset_or_empty_list_id_passes_anything(self):
        self.assertEqual(run("何でもよい", {}), (0, ""))
        self.assertEqual(run("何でもよい", {"CLAUDE_CODE_TASK_LIST_ID": ""}), (0, ""))

    def test_unreadable_input_does_not_block(self):
        for raw in ["{not json", "", "[]", "null", '{"task_id": "1"}', '{"task_subject": 5}']:
            with self.subTest(raw=raw):
                err = io.StringIO()
                self.assertEqual(hook.check(LIST_ENV, raw, err), 0)
                self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
