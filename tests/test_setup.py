"""setup.py（コーディネーターを使う準備）の単体テスト。"""
import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/scripts/setup.py"
sys.path.insert(0, str(SCRIPT.parent))
import pulls  # noqa: E402

FILE = ".claude/settings.local.json"


@unittest.skipIf(os.name == "nt", "代わりのコマンドを、シェルのスクリプトで作るため")
class Setup(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = pathlib.Path(folder.name)
        self.root, self.bin = self.home / "shop", self.home / "bin"
        self.root.mkdir()
        self.bin.mkdir()
        os.symlink(shutil.which("git"), self.bin / "git")
        for name in ("uv", "gh"):
            self.command(name)
        self.git("init", "-q")

    def command(self, name, code=0):
        (self.bin / name).write_text(f"#!/bin/sh\nexit {code}\n", encoding="utf-8")
        (self.bin / name).chmod(0o755)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, env=self.env(), capture_output=True, text=True, encoding="utf-8").stdout

    def env(self, **more):
        return {"PATH": str(self.bin), "HOME": str(self.home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, **more}

    def run_it(self, cwd=None, **more):
        r = subprocess.run([sys.executable, str(SCRIPT)], cwd=cwd or self.root, env=self.env(**more), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout

    def settings(self):
        return json.loads((self.root / FILE).read_text(encoding="utf-8"))

    def test_saves_settings_out_of_git(self):
        said = self.run_it()
        self.assertEqual(self.settings(), {"env": {"AGENT_COORDINATOR_ROLE": "coordinator", "CLAUDE_CODE_TASK_LIST_ID": "shop", "CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"}})
        self.assertEqual(self.git("status", "--porcelain", "-uall").split(), ["??", ".gitignore"])
        self.assertIn("準備ができました", said)
        self.assertNotIn("✗", said)

    def test_works_from_a_subfolder(self):
        (self.root / "src").mkdir()
        self.run_it(cwd=self.root / "src")
        self.assertTrue(self.settings())

    def test_twice_keeps_other_settings(self):
        (self.root / ".claude").mkdir()
        (self.root / FILE).write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}, "env": {"NAME": "値", "CLAUDE_CODE_TASK_LIST_ID": "mine"}}), encoding="utf-8")
        (self.root / ".gitignore").write_text("*.log", encoding="utf-8")
        self.run_it()
        once = [(self.root / f).read_text(encoding="utf-8") for f in (FILE, ".gitignore")]
        self.assertIn("準備ができました", self.run_it())
        self.assertEqual([(self.root / f).read_text(encoding="utf-8") for f in (FILE, ".gitignore")], once)
        self.assertEqual(once[1], f"*.log\n{FILE}\n")
        self.assertEqual(self.settings(), {"permissions": {"allow": ["Bash(ls)"]}, "env": {"NAME": "値", "CLAUDE_CODE_TASK_LIST_ID": "mine", "AGENT_COORDINATOR_ROLE": "coordinator", "CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"}})

    def test_turned_off_role_is_kept_and_told(self):
        (self.root / ".claude").mkdir()
        text = json.dumps({"env": {"AGENT_COORDINATOR_ROLE": ""}})
        (self.root / FILE).write_text(text, encoding="utf-8")
        self.assertIn("コーディネーターを使わない値", self.run_it())
        self.assertEqual((self.root / FILE).read_text(encoding="utf-8"), text)

    def test_already_ignored_does_not_touch_gitignore(self):
        (self.root / ".gitignore").write_text(".claude/\n", encoding="utf-8")
        self.run_it()
        self.assertEqual((self.root / ".gitignore").read_text(encoding="utf-8"), ".claude/\n")

    def test_names_what_is_missing_and_how_to_get_it(self):
        for name in ("uv", "gh"):
            (self.bin / name).unlink()
        said = self.run_it()
        for word in ("uv がありません。入れ方：", "GitHub CLI（gh） がありません。入れ方：", "https://cli.github.com/", "もう一度"):
            self.assertIn(word, said)
        self.assertNotIn("準備ができました", said)

    def test_tells_to_sign_in(self):
        self.command("gh", 1)
        self.assertIn("`gh auth login`", self.run_it())

    def test_unreadable_settings_are_not_changed(self):
        (self.root / ".claude").mkdir()
        for text in ("{ // 説明\n}", "[]", '{"env": []}'):
            (self.root / FILE).write_text(text, encoding="utf-8")
            self.assertIn("読めない", self.run_it())
            self.assertEqual((self.root / FILE).read_text(encoding="utf-8"), text)

    def test_committed_settings_are_reported(self):
        self.run_it()
        self.git("add", "-f", FILE)
        self.assertIn("git rm --cached", self.run_it())

    def test_outside_a_repository_nothing_is_written(self):
        self.assertIn("Git のリポジトリではない", self.run_it(cwd=self.home))
        self.assertFalse((self.home / ".claude").exists())

    def test_without_git_nothing_is_written(self):
        (self.bin / "git").unlink()
        said = self.run_it()
        self.assertIn("Git がありません", said)
        self.assertIn("もう一度", said)
        self.assertFalse((self.root / ".claude").exists())

    def test_claude_projects_needs_nothing(self):
        self.assertIn("準備は要りません", self.run_it(CLAUDE_CODE_PROJECTS_SESSION="1"))
        self.assertFalse((self.root / ".claude").exists())


class MissingGh(unittest.TestCase):
    def test_the_reason_is_told_in_japanese(self):
        with tempfile.TemporaryDirectory() as empty, mock.patch.dict(os.environ, {"PATH": empty, "CLAUDE_CODE_REMOTE": ""}):
            self.assertIn("/agent-coordinator:setup", pulls.run("pr", "list").stderr)
            with contextlib.redirect_stderr(io.StringIO()) as said:
                self.assertIsNone(pulls.find("x"))
            self.assertIn("/agent-coordinator:setup", said.getvalue())


if __name__ == "__main__":
    unittest.main()
