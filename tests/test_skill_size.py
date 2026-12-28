import json
import pathlib
import re
import unittest

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator"

# compact 後に Skill が付け直される上限は 1 つにつき 5,000 トークン（先頭を残して切られる）。実測では、日本語の本文は 1 バイトあたり約 0.35 トークン
# （8,700 バイトで約 3,100 トークン）なので、9000 バイト以下なら、1.5 倍以上の余裕がある。hook が返す文脈の上限（10,000 文字）は、test_restore_rules の HookLimit が見る。
MAX_BYTES = 9000
SKILLS = ("coordinator-rules", "coordinator-local", "coordinator-projects", "thread-rules")


def body(path):
    parts = path.read_text(encoding="utf-8").split("---\n", 2)
    return parts[2].strip()


class SkillSizeTest(unittest.TestCase):
    def test_skills_are_small(self):
        skills = list(PLUGIN.glob("skills/*/SKILL.md"))
        self.assertTrue(skills)
        for path in skills:
            self.assertLessEqual(len(path.read_bytes()), MAX_BYTES, path)

    def test_only_the_rule_skills_exist(self):
        self.assertEqual({p.parent.name for p in PLUGIN.glob("skills/*/SKILL.md")}, set(SKILLS))

    def test_heading_version_equals_plugin_version(self):
        version = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
        for name in SKILLS:
            path = PLUGIN / "skills" / name / "SKILL.md"
            heading = next(l for l in body(path).splitlines() if l.startswith("# "))
            self.assertRegex(heading, rf"（版 {re.escape(version)}）$", path)

    def test_reference_explains_every_hook_skill_and_agent(self):
        text = (PLUGIN.parents[1] / "docs/REFERENCE.md").read_text(encoding="utf-8")
        hooks = set(re.findall(r"hooks/(\w+\.py)", (PLUGIN / "hooks/hooks.json").read_text(encoding="utf-8")))
        names = {("hook", n) for n in hooks} | {("Skill", p.parent.name) for p in PLUGIN.glob("skills/*/SKILL.md")} | {("Agent", p.stem) for p in PLUGIN.glob("agents/*.md")}
        self.assertEqual(set(re.findall(r"^\| (hook|Skill|Agent) `([^`]+)` \| \S", text, re.M)), names)

    def test_agent_body_calls_existing_skill(self):
        names = {p.parent.name for p in PLUGIN.glob("skills/*/SKILL.md")}
        agents = list(PLUGIN.glob("agents/*.md"))
        self.assertTrue(agents)
        for path in agents:
            text = body(path)
            self.assertIn("## 起動時にすること", text, path)
            start = text.split("## 起動時にすること", 1)[1].split("\n## ", 1)[0]
            self.assertEqual(len([l for l in start.splitlines() if l.strip()]), 1, path)
            self.assertTrue(any(f"Skill「agent-coordinator:{n}」" in start for n in names), path)

    def test_coordinator_agent_calls_rules_and_local(self):
        text = body(PLUGIN / "agents/coordinator.md")
        self.assertIn("Skill「agent-coordinator:coordinator-rules」", text)
        self.assertIn("Skill「agent-coordinator:coordinator-local」", text)
        self.assertNotIn("coordinator-projects", text)


    def test_local_threads_are_handled_by_the_thread_command(self):
        text = body(PLUGIN / "skills/coordinator-local/SKILL.md")
        self.assertIn("`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/thread.py`", text)
        self.assertIn("`thread.py help`", text)
        self.assertNotIn("claude --bg", text)
        self.assertNotIn("bgIsolation", text)

    def test_plugin_has_no_top_level_bin(self):
        # claude.ai は最上位に bin/ のあるプラグインを受け付けない。
        self.assertFalse((PLUGIN / "bin").exists())

    def test_local_coordinator_merges_with_the_thread_command(self):
        text = body(PLUGIN / "skills/coordinator-local/SKILL.md")
        self.assertIn("ツール `merge` を呼ぶ", text)
        self.assertNotIn("gh pr merge", text)

    def test_pr_body_template_has_the_sections_merge_checks(self):
        text = (PLUGIN / "skills/thread-rules/details/pr-body.md").read_text(encoding="utf-8")
        for head in ("作業", "検証の結果", "人の承認が要るか", "要点の変更"):
            self.assertIn(f"## {head}\n", text)
        self.assertEqual(text.count("\n## "), 4)
        self.assertIn("details/pr-body.md", body(PLUGIN / "skills/thread-rules/SKILL.md"))

    def test_thread_writes_results_in_pull_request(self):
        text = body(PLUGIN / "skills/thread-rules/SKILL.md")
        self.assertNotIn("report.md", text)
        self.assertIn("## 共通の言葉", text)
        self.assertIn("「完了：<プルリクエストの URL>」", text)

    def test_result_handoff_lives_only_in_thread_rules(self):
        self.assertIn("`git merge origin/main`", body(PLUGIN / "skills/thread-rules/SKILL.md"))
        for name in ("coordinator-rules", "coordinator-local", "coordinator-projects"):
            self.assertNotIn("git merge origin/main", body(PLUGIN / "skills" / name / "SKILL.md"), name)

if __name__ == "__main__":
    unittest.main()
