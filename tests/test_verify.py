"""verify.py の一覧と、検証が必要な項目の判定の単体テスト。"""
import json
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


    def test_names_are_unique(self):  # 合格したかを、名前で調べるため
        self.assertEqual(len({v[0] for v in verify.ITEMS.values()}), len(verify.ITEMS))

    def test_every_word_and_scene_exists(self):
        source = "".join((ROOT / "tests" / n).read_text(encoding="utf-8") for n in ("smoke_rules.py", "smoke_choices.py"))
        for k in (*verify.RULES, *verify.CHOICES):
            self.assertIn(f"    def {verify.ITEMS[k][2][-1]}(self", source)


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
        self.commit("skills/thread-rules/skill.json", "x")
        self.assertEqual(self.need(), ["local"])
        self.commit("hooks/utf8.py", "x")
        self.assertEqual(self.need(), list(verify.ITEMS))

    def test_a_registration_needs_the_checks_of_its_hook(self):
        def register(**hooks):
            return self.commit("hooks/hooks.json", json.dumps({"hooks": {"PreToolUse": [{"matcher": m, "hooks": [{"type": "command", "command": f'python3 "${{CLAUDE_PLUGIN_ROOT}}/hooks/{h}.py"'}]} for h, m in hooks.items()]}}))
        self.git("switch", "-q", "main")
        register(check_git_write="Bash", check_pending="Agent", check_notices="Read")
        self.git("switch", "-q", "work")
        self.git("merge", "-q", "main")
        register(check_git_write="Bash", check_notices="Read")  # 外した hook のファイルは、何もしない
        self.assertEqual(self.need(), [])
        register(check_git_write="Bash", check_notices="Write")
        self.assertEqual(self.need(), ["notices"])

    def test_an_item_that_passed_is_needed_again_only_when_its_files_change(self):
        self.commit("hooks/check_notices.py", "1")
        first = self.commit("hooks/check_git_write.py", "1")
        ok = [(first, verify.ITEMS[k][0]) for k in ("notices", "local")]
        self.assertEqual(self.need(ok[0]), ["local"])
        self.commit("hooks/check_git_write.py", "2")
        self.assertEqual(self.need(*ok), ["local"])
        self.assertEqual(self.need(*ok, (self.git("rev-parse", "HEAD"), ok[1][1])), [])

    def rules(self, **rows):
        """版の番号と、2 つの判断がある、スレッドのルール"""
        rows = {"検証するとき": "a", "作業の始めと終わり": "a", **rows}
        return self.commit("skills/thread-rules/SKILL.md", f"# ルール（版 {len(str(rows))}）\n\n" + "| 判断する場面 | 行うこと |\n|---|---|\n" + "".join(f"| {k} | {v}<br>**理由**：c |\n" for k, v in rows.items() if v))

    def test_only_the_checks_of_the_changed_rows_are_needed(self):
        self.git("switch", "-q", "main")
        self.rules()
        self.git("switch", "-q", "work")
        self.git("merge", "-q", "main")
        first = self.rules(作業の始めと終わり="b")
        self.assertEqual(self.need(), ["finish"])
        self.rules(作業の始めと終わり="b", 検証するとき="b")
        self.assertEqual(self.need((first, verify.ITEMS["finish"][0])), ["verify"])
        self.rules(検証するとき="")  # 行を消したときも、その行の検証を動かす
        self.assertEqual(self.need(), ["verify"])
        self.rules()
        self.assertEqual(self.need(), [])

    def test_a_change_of_only_the_version_or_the_layout_needs_no_check(self):
        name = "skills/coordinator-local/SKILL.md"
        self.git("switch", "-q", "main")
        self.commit(name, "# 手順（版 0.1.0）\n\n| 手順 | すること |\n|---|---|\n| 1 探す | `a` を見る |\n\n| 判断 | 良い例 | 悪い例 | 理由 |\n|---|---|---|---|\n| 迷うとき | 見る。聞く | ― | 早いため |\n")
        self.git("switch", "-q", "work")
        self.git("merge", "-q", "main")
        text = "# 手順（版 0.2.0）\n\n1. 探す：`a` を見る\n\n| 判断する場面 | 行うこと |\n|---|---|\n| 迷うとき | ・見る<br>・聞く<br>**理由**：早いため |\n"
        self.commit(name, text)
        self.assertEqual(self.need(), [])
        for old, new in (("早い", "安い"), ("`a`", "`b`"), ("迷う", "困る")):
            self.commit(name, text.replace(old, new))
            self.assertEqual(self.need(), ["approve", "fixes"])

    def test_a_row_without_a_check_needs_every_check_of_the_document(self):
        self.git("switch", "-q", "main")
        self.rules()
        self.git("switch", "-q", "work")
        self.git("merge", "-q", "main")
        self.rules(新しい行="a")
        self.assertEqual(self.need(), [k for k in verify.ITEMS if verify.THREAD in verify.ROWS.get(k, {})])


if __name__ == "__main__":
    unittest.main()
