"""プロジェクトの指示の「守ること」を、動作中の会話に渡す hook の単体テスト。"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator"
HOOK = PLUGIN / "hooks/record_event.py"
os.environ["AGENT_COORDINATOR_LIBRARY"] = ""  # 本物のライブラリに、試験の行を足さない
sys.path.insert(0, str(PLUGIN / "scripts"))
import events  # noqa: E402


class Standards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.library = self.root / "library"
        self.library.mkdir()

    def machine(self, name, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("AGENT_COORDINATOR_DATA", "AGENT_COORDINATOR_THREAD")}
        return {**env, "CLAUDE_CODE_PROJECTS_SESSION": "1", "CLAUDE_CODE_REMOTE": "true", "AGENT_COORDINATOR_LIBRARY": str(self.library),
                "CLAUDE_PLUGIN_DATA": str(self.root / name), "CLAUDE_CODE_REMOTE_SESSION_ID": name, **extra}

    def hook(self, env, **data):
        r = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"cwd": str(self.root), "session_id": "s-" + env["CLAUDE_CODE_REMOTE_SESSION_ID"], **data}), env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout

    def tool(self, env, n, event="PostToolUse"):
        self.hook(env, hook_event_name=event, tool_name="Bash", tool_input={"command": f"c{n}"}, duration_ms=60000)

    RULES = HOOK.with_name("restore_rules.py")
    TEXT = "## プロジェクトの要点\n\n- ゴール：X\n\n### 守ること\n\n#### 文章\n\n- %s\n\n### 次の節\n\n- 別の内容\n"

    def save(self, env, text, tool="mcp__hearthbot__update_project_settings", event="PostToolUse"):
        self.hook(env, hook_event_name=event, tool_name=tool, tool_input={"instructions": text})

    def told(self, env, event="UserPromptSubmit", **data):
        """発言か要約のときに、hook が会話に足した文。"""
        data = {"cwd": str(self.root), "session_id": "s", "hook_event_name": event, "prompt": "続けて", **data}
        r = subprocess.run([sys.executable, str(self.RULES)], input=json.dumps(data), env={**env, "CLAUDE_PLUGIN_ROOT": str(PLUGIN), "TMPDIR": str(self.root)}, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout else ""

    def compact(self, env):
        return self.told(env, "SessionStart", source="compact")

    def begin(self, env):
        self.hook(env, hook_event_name="UserPromptSubmit", prompt="始めて")

    def kept(self):
        with mock.patch.dict(os.environ, self.machine("cse_z"), clear=True):
            return [json.loads(r["summary"]) for r in events.read(events.db_path(), "WHERE kind = 'standards'")]

    def test_only_the_section_is_kept_and_only_when_it_changed(self):
        boss = self.machine("cse_boss")
        for text in (self.TEXT % "短く書く", self.TEXT % "短く書く", (self.TEXT % "短く書く").replace("X", "Y"), "要点", "要点", 3):
            self.save(boss, text)
        self.save(boss, self.TEXT % "失敗した更新", event="PostToolUseFailure")
        self.save(boss, self.TEXT % "別のツール", tool="Write")
        self.assertEqual(self.kept(), [["#### 文章", "- 短く書く"], []])
        self.assertEqual(events.standards_in("## 守ることの例\n- x\n"), [])
        self.assertEqual(events.standards_in("# 守ること\n- x\n## 小さい見出し\n- y"), ["- x", "## 小さい見出し", "- y"])

    def test_a_running_thread_gets_a_change_once_and_again_after_each_compaction(self):
        boss, a, b = (self.machine(f"cse_{n}") for n in ("boss", "a", "b"))
        for env in (boss, a, b):
            self.begin(env)
        self.assertNotIn("短く書く", self.told(a))
        self.save(boss, self.TEXT % "短く書く")
        for env in (a, b):
            first = self.told(env)
            self.assertEqual((first.count("- 短く書く"), "別の内容" in first), (1, False))
            self.assertEqual([self.told(env).count("短く書く") for _ in range(5)], [0] * 5)
            self.assertEqual([self.compact(env).count("- 短く書く") for _ in range(5)], [1] * 5)
            self.assertNotIn("短く書く", self.told(env))
        self.save(boss, self.TEXT % "図で伝える")
        after = self.told(a)
        self.assertEqual(("図で伝える" in after, "短く書く" in after), (True, False))
        self.save(boss, "要点だけ")
        self.assertNotIn("無くなりました", self.told(a, "SessionStart", source="resume"))  # 再開のときは、同時に動く発言の hook だけが渡す
        self.assertIn("無くなりました", self.told(a))
        self.assertNotIn("図で伝える", self.compact(a))

    def test_a_thread_started_after_the_change_already_has_it(self):
        boss, new = self.machine("cse_boss"), self.machine("cse_new")
        self.save(boss, self.TEXT % "短く書く")
        self.assertNotIn("短く書く", self.told(new))  # 最初の発言。まだログが無い
        self.begin(new)
        self.assertEqual([("短く書く" in self.told(new)), ("短く書く" in self.compact(new))], [False, False])

    def test_the_chat_that_wrote_the_change_gets_it_only_after_a_compaction(self):
        boss = self.machine("cse_boss")
        self.begin(boss)
        self.save(boss, self.TEXT % "短く書く")
        self.assertNotIn("短く書く", self.told(boss))
        self.assertIn("短く書く", self.compact(boss))

    def test_the_rules_and_the_standards_fit_in_one_answer_of_a_hook(self):
        boss, a = self.machine("cse_boss"), self.machine("cse_a")
        self.begin(boss), self.begin(a)
        self.save(boss, "### 守ること\n" + "\n".join(f"- {n}{'あ' * 59}" for n in range(10)))
        for skill in ("coordinator-rules", "coordinator-projects", "thread-rules"):
            self.hook(a, hook_event_name="PostToolUse", tool_name="Skill", tool_input={"skill": f"agent-coordinator:{skill}"})
        out = self.compact(a)
        self.assertEqual((out.count("あ" * 59), len(out) <= 10000), (10, True), len(out))

    def test_other_places_and_subagents_are_left_alone(self):
        boss, a = self.machine("cse_boss"), self.machine("cse_a")
        self.begin(a)
        self.save(boss, self.TEXT % "短く書く")
        self.assertNotIn("短く書く", self.told(a, agent_id="sub"))
        self.assertNotIn("短く書く", self.told({**a, "CLAUDE_CODE_PROJECTS_SESSION": "", "CLAUDE_CODE_REMOTE": ""}))
        self.assertIn("短く書く", self.told(a))


if __name__ == "__main__":
    unittest.main()
