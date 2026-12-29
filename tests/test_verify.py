"""verify.py の一覧と、検証が必要な項目の判定の単体テスト。"""
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import verify  # noqa: E402


class Items(unittest.TestCase):
    def test_every_smoke_test_is_on_the_list(self):
        self.assertEqual({p.name for p in (ROOT / "tests").glob("smoke_*")}, {v[1] for v in verify.ITEMS.values()})

    def test_every_plugin_file_is_related_to_an_item_or_marked_as_unused(self):
        files = verify.out("git", "-C", str(ROOT), "ls-files", verify.PLUGIN).splitlines()
        self.assertGreater(len(files), 50)
        self.assertEqual([f for f in files if not verify.related([f]) and not f.removeprefix(verify.PLUGIN).startswith(verify.UNUSED)], [])


class Need(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.git("init", "-q", "-b", "main")
        self.commit("LICENSE", "1")
        self.git("switch", "-q", "-c", "work")

    def git(self, *args):
        return verify.out("git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args)

    def commit(self, name, text, folder=verify.PLUGIN):
        path = pathlib.Path(folder, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", text)
        return self.git("rev-parse", "HEAD")

    def need(self, *passed):
        return verify.need("main", self.git("rev-parse", "HEAD"), lambda c, title: (c, title) in passed)

    def test_only_the_items_related_to_the_changed_files_are_needed(self):
        self.commit("readme.md", "x", "docs")
        self.commit(".claude-plugin/plugin.json", "x")
        self.assertEqual(self.need(), [])
        self.commit("hooks/check_git_write.py", "x")
        self.assertEqual(self.need(), ["local"])
        self.commit("skills/thread-rules/SKILL.md", "x")
        self.assertEqual(self.need(), ["rules", "local"])
        self.commit("hooks/hooks.json", "x")
        self.assertEqual(self.need(), list(verify.ITEMS))

    def test_an_item_that_passed_is_needed_again_only_when_its_files_change(self):
        self.commit("hooks/check_notices.py", "1")
        first = self.commit("hooks/check_git_write.py", "1")
        ok = [(first, verify.ITEMS[k][0]) for k in ("notices", "local")]
        self.assertEqual(self.need(ok[0]), ["local"])
        self.commit("hooks/check_git_write.py", "2")
        self.assertEqual(self.need(*ok), ["local"])
        self.assertEqual(self.need(*ok, (self.git("rev-parse", "HEAD"), ok[1][1])), [])


if __name__ == "__main__":
    unittest.main()
