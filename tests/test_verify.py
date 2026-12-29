"""verify.py の一覧と、verify_state.py の判定の単体テスト。"""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import verify  # noqa: E402
import verify_state  # noqa: E402


class Items(unittest.TestCase):
    def test_every_smoke_test_is_on_the_list(self):
        self.assertEqual({p.name for p in (ROOT / "tests").glob("smoke_*")}, {script for _, script, _ in verify.ITEMS.values()})


class State(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.git("init", "-q", "-b", "main")
        self.commit("a", "1")
        self.git("switch", "-q", "-c", "work")

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()

    def commit(self, name, text):
        path = pathlib.Path(verify_state.PLUGIN if name == "a" else "docs", name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", text)
        return self.git("rev-parse", "HEAD")

    def state(self, *passed):
        return verify_state.state("main", self.git("rev-parse", "HEAD"), lambda c: self.git("rev-parse", f"{c}:{verify_state.PLUGIN}"), lambda c: c in passed)[0]

    def test_a_change_outside_the_plugin_needs_no_verification(self):
        self.commit("readme", "x")
        self.assertEqual(self.state(), "success")

    def test_a_changed_plugin_waits_until_that_content_has_passed(self):
        good = self.commit("a", "2")
        self.assertEqual(self.state(), "pending")
        self.commit("readme", "x")
        self.assertEqual(self.state(good), "success")
        self.commit("a", "3")
        self.assertEqual(self.state(good), "pending")


if __name__ == "__main__":
    unittest.main()
