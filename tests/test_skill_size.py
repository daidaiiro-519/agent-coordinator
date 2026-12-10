import json
import pathlib
import re
import unittest

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator"

# 日本語1文字を約1.5トークンと数え、compact 後に付け直される上限 5,000 トークンより十分小さくするため、9000 バイト以下にする。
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
        self.assertEqual({p.parent.name for p in PLUGIN.glob("skills/*/SKILL.md")}, set(SKILLS) | {"review-setup", "repo-setup"})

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
            self.assertEqual(len(text.splitlines()), 1, path)
            self.assertTrue(any(f"Skill「agent-coordinator:{n}」" in text for n in names), path)

    def test_coordinator_agent_calls_rules_and_local(self):
        text = body(PLUGIN / "agents/coordinator.md")
        self.assertIn("Skill「agent-coordinator:coordinator-rules」", text)
        self.assertIn("Skill「agent-coordinator:coordinator-local」", text)
        self.assertNotIn("coordinator-projects", text)


    def test_local_thread_starts_in_its_worktree_and_resumes_without_flags(self):
        text = body(PLUGIN / "skills/coordinator-local/SKILL.md")
        commands = re.findall(r"`(claude --bg [^`]*)`", text)
        starts = [c for c in commands if "--resume" not in c]
        resumes = [c for c in commands if "--resume" in c]
        self.assertEqual(len(starts), 1)
        self.assertEqual(resumes, ['claude --bg --resume <sessionId> "<続きの依頼>"'])
        start = starts[0]
        self.assertIn("-n <名前> --worktree <名前> ", start)
        settings = json.loads(re.search(r"--settings '([^']*)'", start).group(1))
        self.assertEqual(settings, {"env": {"CLAUDE_CODE_TASK_LIST_ID": "", "AGENT_COORDINATOR_ROLE": "thread"}})
        self.assertNotIn("bgIsolation", text)

    def test_local_coordinator_merges_reviewed_pull_requests_and_cleans_up(self):
        text = body(PLUGIN / "skills/coordinator-local/SKILL.md")
        for command in ("gh pr merge <URL> --squash --delete-branch", "git pull --ff-only", "claude stop <sessionId>", "claude rm <sessionId>"):
            self.assertIn(f"`{command}`", text)

    def test_result_handoff_lives_only_in_thread_rules(self):
        self.assertIn("## 結果の渡し方", body(PLUGIN / "skills/thread-rules/SKILL.md"))
        for name in ("coordinator-rules", "coordinator-local", "coordinator-projects"):
            self.assertNotIn("git merge origin/main", body(PLUGIN / "skills" / name / "SKILL.md"), name)
    def test_coordinator_and_thread_use_the_same_marker(self):
        marker = re.compile(r"\[agent-coordinator\] <[^>]*スレッドの名前> のコーディネーター")
        for name in ("coordinator-local", "thread-rules"):
            self.assertRegex(body(PLUGIN / "skills" / name / "SKILL.md"), marker, name)

if __name__ == "__main__":
    unittest.main()
