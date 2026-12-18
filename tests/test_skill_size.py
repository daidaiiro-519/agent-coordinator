import json
import pathlib
import re
import unittest

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator"

# compact 後に Skill が付け直される上限は 1 つにつき 5,000 トークン（先頭を残して切られる）。実測では、日本語の本文は 1 バイトあたり約 0.35 トークン
# （8,700 バイトで約 3,100 トークン）なので、9000 バイト以下なら、1.5 倍以上の余裕がある。hook が返す文脈の上限（10,000 文字）は、test_inject_context の HookLimit が見る。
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

    def test_rule_skills_review_setup_and_repo_setup_exist(self):
        self.assertEqual({p.parent.name for p in PLUGIN.glob("skills/*/SKILL.md")}, set(SKILLS) | {"review-setup", "repo-setup", "approval-screen"})

    def test_review_setup_workflow_equals_repository_workflow(self):
        bundled = PLUGIN / "skills/review-setup/claude-review.yml"
        own = PLUGIN.parents[1] / ".github/workflows/claude-review.yml"
        self.assertEqual(bundled.read_bytes(), own.read_bytes())

    def test_heading_version_equals_plugin_version(self):
        version = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
        for name in SKILLS:
            path = PLUGIN / "skills" / name / "SKILL.md"
            heading = next(l for l in body(path).splitlines() if l.startswith("# "))
            self.assertRegex(heading, rf"（版 {re.escape(version)}）$", path)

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
        for command in ("start <名前> <Agent> <モデル>", "resume <名前>", "wait <名前>", "list", "end <名前>"):
            self.assertIn(f"`{command}", text)
        self.assertNotIn("claude --bg", text)
        self.assertNotIn("bgIsolation", text)

    def test_plugin_has_no_top_level_bin(self):
        # claude.ai は最上位に bin/ のあるプラグインを受け付けない。
        self.assertFalse((PLUGIN / "bin").exists())

    def test_local_coordinator_merges_reviewed_pull_requests_and_cleans_up(self):
        text = body(PLUGIN / "skills/coordinator-local/SKILL.md")
        for command in ("merge <名前> [--approved]", "sweep", "accept <名前> \"<指摘>\"", "end <名前>"):
            self.assertIn(f"`{command}`", text)
        self.assertIn("`git pull --ff-only`", text)
        self.assertNotIn("gh pr merge", text)

    def test_thread_writes_report_file_and_results_in_pull_request(self):
        text = body(PLUGIN / "skills/thread-rules/SKILL.md")
        self.assertIn("`$CLAUDE_JOB_DIR/tmp/report.md`", text)
        self.assertIn("## 共通の言葉", text)
        self.assertIn("結果：承認の証拠", text)
        self.assertIn("「完了：<プルリクエストの URL>」", text)

    def test_result_handoff_lives_only_in_thread_rules(self):
        self.assertIn("`git merge origin/main`", body(PLUGIN / "skills/thread-rules/SKILL.md"))
        for name in ("coordinator-rules", "coordinator-local", "coordinator-projects"):
            self.assertNotIn("git merge origin/main", body(PLUGIN / "skills" / name / "SKILL.md"), name)

if __name__ == "__main__":
    unittest.main()
