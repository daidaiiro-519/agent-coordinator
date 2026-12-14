import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/agent-coordinator"
GLOSSARY = json.loads((ROOT / "tests/glossary.json").read_text(encoding="utf-8"))
PENDING = set(GLOSSARY["pending"]["skills"])


def targets():
    """検査の対象：すべての SKILL.md と Agent の定義。まだ直していない Skill は、pending にある間だけ外す。"""
    for path in sorted(PLUGIN.glob("skills/*/SKILL.md")):
        if path.parent.name not in PENDING:
            yield path
    yield from sorted(PLUGIN.glob("agents/*.md"))


def found(text):
    for allowed in GLOSSARY["allow"]:
        text = text.replace(allowed, "")
    for entry in GLOSSARY["terms"]:
        for word in entry["avoid"]:
            for number, line in enumerate(text.splitlines(), 1):
                if word in line:
                    yield entry["term"], word, number


class GlossaryTest(unittest.TestCase):
    def test_glossary_entries_are_well_formed(self):
        for entry in GLOSSARY["terms"]:
            self.assertTrue(entry["term"] and entry["meaning"] and entry["reason"], entry)
            self.assertIsInstance(entry["avoid"], list, entry)
            self.assertNotIn(entry["term"], entry["avoid"], entry)

    def test_pending_skills_exist(self):
        names = {p.parent.name for p in PLUGIN.glob("skills/*/SKILL.md")}
        self.assertLessEqual(PENDING, names)

    def test_targets_cover_small_skills_and_agents(self):
        names = {p.parent.name if p.name == "SKILL.md" else p.name for p in targets()}
        for name in ("repo-setup", "review-setup", "approval-screen", "coordinator-projects", "coordinator.md", "thread.md"):
            self.assertIn(name, names)
        for name in PENDING:
            self.assertNotIn(name, names)

    def test_no_avoided_word_in_skills_and_agents(self):
        for path in targets():
            text = path.read_text(encoding="utf-8")
            for term, word, number in found(text):
                self.fail(f"{path.relative_to(ROOT)}:{number} に「{word}」がある。用語集では「{term}」を使う")

    def test_check_fails_on_an_avoided_word(self):
        # 検査が空振りしていないことを見る：避ける言い方を含む文は、必ず見つかる。
        self.assertTrue(list(found("ユーザーに答える")))
        self.assertTrue(list(found("結果を確認する")))
        self.assertEqual(list(found("確認済みの物を利用者に答える")), [])


if __name__ == "__main__":
    unittest.main()
