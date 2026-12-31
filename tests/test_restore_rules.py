import os
from unittest import mock
import importlib.util
import io
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

os.environ["AGENT_COORDINATOR_LIBRARY"] = ""  # 本物のライブラリに、試験の行を足さない

HOOK = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator/hooks/restore_rules.py"
spec = importlib.util.spec_from_file_location("restore_rules", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

PLUGIN = HOOK.parents[1]
THREAD = "agent-coordinator:thread-rules"
THREAD_BODY = hook.skill_body(PLUGIN, "thread-rules")[0]
THREAD_MARKER = hook.skill_body(PLUGIN, "thread-rules")[1]

PROJECTS_ENV = {"CLAUDE_CODE_PROJECTS_SESSION": "1"}
BOSS, WORKER = ({"AGENT_COORDINATOR_ROLE": r} for r in ("coordinator", "thread"))


_DATA = tempfile.TemporaryDirectory()


def setUpModule():
    """全部の試験で、記録の保存先を、空の一時のものにする。本物の events.db を読むと、記録の節が付いて、結果が変わる。"""
    os.environ["AGENT_COORDINATOR_DATA"] = _DATA.name


def tearDownModule():
    os.environ.pop("AGENT_COORDINATOR_DATA", None)
    _DATA.cleanup()


def run(env, raw_input, plugin=PLUGIN):
    out = io.StringIO()
    code = hook.inject(env, raw_input, out, plugin)
    return code, out.getvalue()


def prompt(**extra):
    return json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "検索の画面を直して", **extra})


def event(source, **extra):
    return json.dumps({"hook_event_name": "SessionStart", "source": source, **extra})


def invoke(skill=THREAD):
    block = {"type": "tool_use", "name": "Skill", "input": {"skill": skill}}
    return {"type": "assistant", "message": {"content": [block]}}


def text_line(text):
    return {"type": "user", "message": {"content": text}}


BOUNDARY = {"type": "system", "subtype": "compact_boundary"}


def transcript(test, entries):
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
    test.addCleanup(pathlib.Path(f.name).unlink)
    with f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return f.name


class InjectRules(unittest.TestCase):
    def setUp(self):
        # 記録は、利用者の events.db ではなく、試験用の場所を見る
        self._data = tempfile.TemporaryDirectory()
        self.addCleanup(self._data.cleanup)
        patcher = mock.patch.dict(os.environ, {"AGENT_COORDINATOR_DATA": self._data.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_env_unset_prints_nothing(self):
        self.assertEqual(run({}, event("startup")), (0, ""))

    def test_env_zero_prints_nothing(self):
        self.assertEqual(run({"CLAUDE_CODE_PROJECTS_SESSION": "0"}, event("startup")), (0, ""))

    def test_startup_names_both_skills(self):
        code, out = run(PROJECTS_ENV, event("startup"))
        self.assertEqual(code, 0)
        output = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "SessionStart")
        self.assertIn("agent-coordinator:coordinator-rules", output["additionalContext"])
        self.assertIn("agent-coordinator:coordinator-projects", output["additionalContext"])
        self.assertNotIn("coordinator-local", output["additionalContext"])
        self.assertIn("agent-coordinator:thread-rules", output["additionalContext"])
        self.assertEqual(output["additionalContext"], hook.START_MESSAGE)

    def test_compact_without_invocation_uses_compact_text(self):
        code, out = run(PROJECTS_ENV, event("compact"))
        self.assertEqual(code, 0)
        output = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(output["additionalContext"], hook.COMPACT_MESSAGE)

    def test_never_invoked_prints_nothing(self):
        path = transcript(self, [text_line("こんにちは")])
        for env in ({}, {"CLAUDE_CODE_PROJECTS_SESSION": "0"}):
            self.assertEqual(run(env, event("resume", transcript_path=path)), (0, ""))

    def test_never_invoked_projects_startup_gives_start_message(self):
        path = transcript(self, [text_line("こんにちは")])
        code, out = run(PROJECTS_ENV, event("startup", transcript_path=path))
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["additionalContext"], hook.START_MESSAGE)

    def test_body_present_without_boundary_prints_nothing(self):
        path = transcript(self, [invoke(), text_line(THREAD_BODY)])
        self.assertEqual(run({}, event("resume", transcript_path=path)), (0, ""))

    def test_links_to_details_are_absolute_paths_of_existing_files(self):
        for name in hook.SKILLS:
            links = re.findall(r"\]\(([^)]*details/[^)]*)\)", hook.skill_body(PLUGIN, name)[0])
            self.assertEqual(len(links), len(list((PLUGIN / "skills" / name).glob("details/*.md"))))
            for link in links:
                self.assertTrue(pathlib.Path(link).is_absolute() and pathlib.Path(link).is_file(), link)

    def test_body_missing_after_boundary_inserts_current_body(self):
        path = transcript(self, [invoke(), text_line(THREAD_BODY), BOUNDARY, text_line("要約")])
        code, out = run({}, event("compact", transcript_path=path))
        self.assertEqual(code, 0)
        output = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "SessionStart")
        self.assertIn(hook.LEAD, output["additionalContext"])
        self.assertIn(THREAD_BODY, output["additionalContext"])
        self.assertNotIn("coordinator-rules", output["additionalContext"])

    def test_inserted_body_stops_next_insertion(self):
        path = transcript(self, [invoke(), BOUNDARY, text_line(THREAD_MARKER)])
        self.assertEqual(run({}, event("resume", transcript_path=path)), (0, ""))

    def test_old_version_is_inserted(self):
        path = transcript(self, [invoke(), BOUNDARY, text_line("# スレッドのルール（版 0.4.0）")])
        code, out = run({}, event("resume", transcript_path=path))
        self.assertIn(THREAD_BODY, json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_all_four_skills_are_inserted(self):
        names = ("coordinator-rules", "coordinator-local", "coordinator-projects", "thread-rules")
        self.assertEqual(hook.SKILLS, names)
        for name in names:
            with self.subTest(name=name):
                path = transcript(self, [invoke(f"agent-coordinator:{name}"), BOUNDARY])
                code, out = run({}, event("resume", transcript_path=path))
                text = json.loads(out)["hookSpecificOutput"]["additionalContext"]
                self.assertIn(hook.skill_body(PLUGIN, name)[0], text)
                for other in names:
                    if other != name:
                        self.assertNotIn(f"skill「agent-coordinator:{other}」", text)

    def test_rules_and_projects_are_inserted_together(self):
        path = transcript(self, [invoke("agent-coordinator:coordinator-rules"), invoke("coordinator-projects"), BOUNDARY])
        code, out = run({}, event("compact", transcript_path=path))
        text = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(hook.skill_body(PLUGIN, "coordinator-rules")[0], text)
        self.assertIn(hook.skill_body(PLUGIN, "coordinator-projects")[0], text)
        self.assertNotIn(THREAD_BODY, text)

    def test_bare_skill_name_is_accepted(self):
        path = transcript(self, [invoke("thread-rules"), BOUNDARY])
        code, out = run({}, event("resume", transcript_path=path))
        self.assertIn(THREAD_BODY, json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_agent_id_prints_nothing(self):
        path = transcript(self, [invoke(), BOUNDARY])
        self.assertEqual(run(PROJECTS_ENV, event("resume", transcript_path=path, agent_id="a1")), (0, ""))

    def test_user_prompt_submit_name_is_echoed(self):
        path = transcript(self, [invoke(), BOUNDARY])
        raw = json.dumps({"hook_event_name": "UserPromptSubmit", "transcript_path": path})
        code, out = run({}, raw)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")

    def test_unreadable_lines_are_skipped(self):
        path = transcript(self, [invoke(), BOUNDARY])
        with open(path, "a", encoding="utf-8") as f:
            f.write("not json\n")
        code, out = run({}, event("resume", transcript_path=path))
        self.assertIn(THREAD_BODY, json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def state_env(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return {"TMPDIR": d.name}

    def test_second_call_in_same_session_prints_nothing(self):
        env = self.state_env()
        path = transcript(self, [invoke(), BOUNDARY])
        first = run(env, event("resume", transcript_path=path, session_id="s1"))
        self.assertIn(THREAD_BODY, json.loads(first[1])["hookSpecificOutput"]["additionalContext"])
        raw = json.dumps({"hook_event_name": "UserPromptSubmit", "transcript_path": path, "session_id": "s1"})
        self.assertEqual(run(env, raw), (0, ""))

    def test_new_boundary_inserts_again(self):
        env = self.state_env()
        path = transcript(self, [invoke(), BOUNDARY])
        run(env, event("resume", transcript_path=path, session_id="s1"))
        path2 = transcript(self, [invoke(), BOUNDARY, text_line("x"), BOUNDARY])
        code, out = run(env, event("compact", transcript_path=path2, session_id="s1"))
        self.assertIn(THREAD_BODY, json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_different_marker_inserts_again(self):
        env = self.state_env()
        path = transcript(self, [invoke(), BOUNDARY])
        old = pathlib.Path(env["TMPDIR"]) / "agent-coordinator" / "s1.json"
        old.parent.mkdir()
        old.write_text(json.dumps({"thread-rules": {"marker": "# スレッドのルール（版 0.4.0）", "boundary": 1}}))
        code, out = run(env, event("resume", transcript_path=path, session_id="s1"))
        self.assertIn(THREAD_BODY, json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_broken_state_is_ignored(self):
        env = self.state_env()
        path = transcript(self, [invoke(), BOUNDARY])
        f = pathlib.Path(env["TMPDIR"]) / "agent-coordinator" / "s1.json"
        f.parent.mkdir()
        f.write_text("broken")
        code, out = run(env, event("resume", transcript_path=path, session_id="s1"))
        self.assertIn(THREAD_BODY, json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_missing_transcript_prints_nothing(self):
        self.assertEqual(run({}, event("resume", transcript_path="/nonexistent/x.jsonl")), (0, ""))

    def test_long_bodies_fall_back_to_skill_call(self):
        # 本物の skill の長さに頼らず、coordinator-rules の本文だけを上限より長くして確かめる
        old = hook.MAX_CHARS
        original = hook.skill_body

        def padded(plugin, name):
            body, *rest = original(plugin, name)
            return (body + "あ" * 4000, *rest) if name == "coordinator-rules" else (body, *rest)
        thread_head = "\n\n--- skill「agent-coordinator:thread-rules」 ---\n"
        limit = len(hook.LEAD) + len(thread_head) + len(THREAD_BODY) + 200
        hook.MAX_CHARS = limit
        self.addCleanup(setattr, hook, "MAX_CHARS", old)
        path = transcript(self, [invoke("coordinator-rules"), invoke(), BOUNDARY])
        with mock.patch.object(hook, "skill_body", padded):
            code, out = run({}, event("resume", transcript_path=path))
        text = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(THREAD_BODY, text)
        self.assertIn("Skill「agent-coordinator:coordinator-rules」を呼んで", text)

    def prompt_event(self, **extra):
        return json.dumps({"hook_event_name": "UserPromptSubmit", **extra})

    def test_projects_prompt_without_rules_skill_emits_start(self):
        path = transcript(self, [text_line("こんにちは")])
        code, out = run(PROJECTS_ENV, self.prompt_event(transcript_path=path))
        output = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "UserPromptSubmit")
        self.assertEqual(output["additionalContext"], hook.START_MESSAGE)

    def test_projects_prompt_with_current_rules_prints_nothing(self):
        marker = hook.skill_body(PLUGIN, "coordinator-rules")[1]
        path = transcript(self, [invoke("agent-coordinator:coordinator-rules"), text_line(marker)])
        self.assertEqual(run(PROJECTS_ENV, self.prompt_event(transcript_path=path)), (0, ""))

    def test_prompt_without_projects_env_prints_nothing(self):
        path = transcript(self, [])
        self.assertEqual(run({}, self.prompt_event(transcript_path=path)), (0, ""))

    def test_projects_prompt_without_transcript_path_emits_start(self):
        code, out = run(PROJECTS_ENV, self.prompt_event())
        output = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "UserPromptSubmit")
        self.assertEqual(output["additionalContext"], hook.START_MESSAGE)

    def test_bad_input_prints_nothing(self):
        for raw in ["", "not json", "[1]"]:
            self.assertEqual(run(PROJECTS_ENV, raw), (0, ""))

    def test_coordinator_never_invoked_gets_both_bodies(self):
        path = transcript(self, [text_line("このリポジトリの README を直して")])
        raw = event("resume", transcript_path=path)
        code, out = run(BOSS, raw)
        self.assertEqual(code, 0)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(context.startswith(hook.MOVED_MESSAGE + "\n\n" + hook.LEAD_ROLE["coordinator"]))
        self.assertLessEqual(len(context), hook.MAX_CHARS)
        for name in ("coordinator-rules", "coordinator-local"):
            self.assertIn(hook.skill_body(PLUGIN, name)[0], context)
        self.assertNotIn(THREAD_BODY, context)

    def test_coordinator_prompt_without_transcript_gets_bodies(self):
        raw = json.dumps({"hook_event_name": "UserPromptSubmit"})
        code, out = run(BOSS, raw)
        output = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "UserPromptSubmit")
        self.assertIn(hook.skill_body(PLUGIN, "coordinator-rules")[0], output["additionalContext"])

    def test_coordinator_with_current_bodies_prints_nothing(self):
        markers = [hook.skill_body(PLUGIN, n)[1] for n in ("coordinator-rules", "coordinator-local")]
        path = transcript(self, [text_line(m) for m in markers])
        raw = event("startup", transcript_path=path)
        self.assertEqual(run(BOSS, raw), (0, ""))

    def test_coordinator_body_missing_after_boundary_is_inserted_again(self):
        marker = hook.skill_body(PLUGIN, "coordinator-rules")[1]
        path = transcript(self, [text_line(marker), BOUNDARY])
        raw = event("compact", transcript_path=path)
        code, out = run(BOSS, raw)
        self.assertIn(hook.skill_body(PLUGIN, "coordinator-rules")[0], json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_thread_gets_thread_body(self):
        path = transcript(self, [])
        raw = event("startup", transcript_path=path)
        context = json.loads(run(WORKER, raw)[1])["hookSpecificOutput"]["additionalContext"]
        self.assertIn(THREAD_BODY, context)
        self.assertNotIn(hook.skill_body(PLUGIN, "coordinator-rules")[0], context)

    def test_other_agent_with_thread_role_env_gets_thread_body(self):
        path = transcript(self, [])
        raw = event("startup", agent_type="readme-drafter", transcript_path=path)
        context = json.loads(run(WORKER, raw)[1])["hookSpecificOutput"]["additionalContext"]
        self.assertIn(THREAD_BODY, context)

    def test_other_agent_without_role_prints_nothing(self):
        path = transcript(self, [])
        raw = event("startup", agent_type="readme-drafter", transcript_path=path)
        self.assertEqual(run({}, raw), (0, ""))

    def test_coordinator_gets_the_rules_once_at_the_first_prompt(self):
        """会話の始めは、Claude Projects から PC で動かす会話かが、まだ分からない。"""
        with tempfile.TemporaryDirectory() as tmp:
            env = {**BOSS, "TMPDIR": tmp}
            for source in ("startup", "clear"):
                path = transcript(self, [])
                self.assertEqual(run(env, event(source, session_id=source, transcript_path=path)), (0, ""))
                self.assertIn(hook.skill_body(PLUGIN, "coordinator-rules")[0], json.loads(run(env, prompt(session_id=source, transcript_path=path))[1])["hookSpecificOutput"]["additionalContext"])
                self.assertEqual(run(env, prompt(session_id=source, transcript_path=path)), (0, ""))

    def test_thread_gets_the_rules_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            env, path = {**WORKER, "TMPDIR": tmp}, transcript(self, [])
            self.assertIn(THREAD_BODY, json.loads(run(env, event("startup", session_id="t", transcript_path=path))[1])["hookSpecificOutput"]["additionalContext"])
            self.assertEqual(run(env, prompt(session_id="t", transcript_path=path)), (0, ""))

    def test_a_project_session_on_the_pc_gets_no_rules(self):
        self.assertEqual(run(BOSS, prompt(prompt='<relay from="coordinator">検索の画面を直して</relay>')), (0, ""))

    def test_projects_session_ignores_the_coordinator_setting(self):
        path = transcript(self, [])
        raw = event("startup", transcript_path=path)
        code, out = run({**PROJECTS_ENV, **BOSS}, raw)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["additionalContext"], hook.START_MESSAGE)

    def test_role_bodies_fit_in_one_context(self):
        path = transcript(self, [])
        raw = prompt(transcript_path=path)
        context = json.loads(run(BOSS, raw)[1])["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(context), hook.MAX_CHARS)
        self.assertNotIn("を呼んで、そのルールに従ってください", context)

    def test_coordinator_moved_with_current_bodies_gets_moved_message_only(self):
        markers = [hook.skill_body(PLUGIN, n)[1] for n in ("coordinator-rules", "coordinator-local")]
        path = transcript(self, [text_line(m) for m in markers])
        for source in ("fork", "resume"):
            raw = event(source, transcript_path=path)
            context = json.loads(run(BOSS, raw)[1])["hookSpecificOutput"]["additionalContext"]
            self.assertEqual(context, hook.MOVED_MESSAGE, source)
            self.assertIn("返信先の更新：このメッセージの from を返信先にしてください", context)

    def test_inserted_body_has_plugin_path_in_place_of_variable(self):
        body = hook.skill_body(PLUGIN, "coordinator-local")[0]
        self.assertNotIn("${CLAUDE_PLUGIN_ROOT}", body)
        self.assertIn(f"`python3 {PLUGIN}/scripts/thread.py`", body)

    def test_coordinator_startup_and_compact_get_no_moved_message(self):
        markers = [hook.skill_body(PLUGIN, n)[1] for n in ("coordinator-rules", "coordinator-local")]
        path = transcript(self, [text_line(m) for m in markers])
        for source in ("startup", "clear"):
            raw = event(source, transcript_path=path)
            self.assertEqual(run(BOSS, raw), (0, ""), source)
        raw = event("compact", transcript_path=path)
        text = json.loads(run(BOSS, raw)[1])["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn(hook.MOVED_MESSAGE, text)

    def test_coordinator_prompt_gets_no_moved_message(self):
        markers = [hook.skill_body(PLUGIN, n)[1] for n in ("coordinator-rules", "coordinator-local")]
        path = transcript(self, [text_line(m) for m in markers])
        raw = json.dumps({"hook_event_name": "UserPromptSubmit", "source": "fork", "transcript_path": path})
        self.assertEqual(run(BOSS, raw), (0, ""))

    def test_thread_and_projects_fork_get_no_moved_message(self):
        path = transcript(self, [text_line(THREAD_MARKER)])
        raw = event("fork", transcript_path=path)
        self.assertEqual(run(WORKER, raw), (0, ""))
        raw = event("fork", transcript_path=path)
        out = run({**PROJECTS_ENV, **BOSS}, raw)[1]
        self.assertNotIn(hook.MOVED_MESSAGE, out)

    def test_script_runs_with_env(self):
        result = subprocess.run(
            [sys.executable, str(HOOK)],
            input=event("startup"),
            capture_output=True,
            text=True, encoding="utf-8", errors="replace",
            env={"CLAUDE_CODE_PROJECTS_SESSION": "1", "AGENT_COORDINATOR_LOCAL": self._data.name},  # 本物のデータに、試験の行を足さない
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("SessionStart", result.stdout)


class EventsContext(unittest.TestCase):
    def setUp(self):
        self._data = tempfile.TemporaryDirectory()
        self.addCleanup(self._data.cleanup)
        patcher = mock.patch.dict(os.environ, {"AGENT_COORDINATOR_DATA": self._data.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = pathlib.Path(self._data.name) / "repo"
        self.repo.mkdir()
        import subprocess
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        sys.path.insert(0, str(PLUGIN / "scripts"))
        import events
        self.events = events
        self.key = events.repo_root(self.repo)

    def log(self, kind, thread, summary=""):
        self.events.record(self.events.db_path(), repo=self.key, kind=kind, thread=thread, summary=summary)

    def start_event(self, **extra):
        return prompt(cwd=str(self.repo), **extra)

    def context(self, raw, env=BOSS):
        code, out = run(env, raw)
        self.assertEqual(code, 0)
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    def test_open_threads_and_recent_operations_are_injected_for_coordinator(self):
        self.log("thread_start", "csv-reader", "agent=x")
        self.log("accept", "csv-reader", "矢印が届く")
        self.log("thread_start", "done-one")
        self.log("thread_merge", "done-one")
        text = self.context(self.start_event())
        self.assertIn("未完のスレッド", text)
        self.assertIn("csv-reader（最後の操作", text)
        self.assertIn("受け入れの未確認 1 件", text)
        self.assertNotIn("- done-one（", text)
        self.assertIn("最近の操作", text)

    def test_not_injected_for_thread_or_without_records(self):
        self.log("thread_start", "csv-reader")
        self.assertNotIn("未完のスレッド", self.context(event("startup", cwd=str(self.repo)), WORKER))
        self.assertEqual(self.context(self.start_event(), {}), "")

    def test_other_repository_rows_are_not_mixed(self):
        self.events.record(self.events.db_path(), repo="/else", kind="thread_start", thread="other-repo-thread")
        self.assertNotIn("other-repo-thread", self.context(self.start_event()))

    def test_broken_database_does_not_stop_startup(self):
        (pathlib.Path(self._data.name) / "events.db").write_text("not a database")
        text = self.context(self.start_event())
        self.assertNotIn("未完のスレッド", text)

    def test_injected_text_stays_short(self):
        for i in range(60):
            self.log("thread_start", f"t{i}", "あ" * 300)
        text = self.events.context_text(self.events.db_path(), self.key)
        self.assertLess(len(text), 3500)
        self.assertIn("ほか 50 件", text)
        injected = self.context(self.start_event())
        self.assertIn("ほか 50 件", injected)
        self.assertLessEqual(len(injected), hook.HOOK_LIMIT - hook.HOOK_MARGIN)

    def test_acceptance_numbers_and_done(self):
        self.log("thread_start", "a")
        self.log("accept", "a", "一つ目")
        self.log("accept", "a", "二つ目")
        self.log("accept_done", "a", "1")
        self.assertEqual(self.events.acceptance(self.events.db_path(), self.key, "a"), [(1, "一つ目", True), (2, "二つ目", False)])

    def test_acceptance_resets_at_a_new_thread_with_the_same_name(self):
        self.log("thread_start", "a")
        self.log("accept", "a", "古い")
        self.log("thread_end", "a")
        self.log("thread_start", "a")
        self.assertEqual(self.events.acceptance(self.events.db_path(), self.key, "a"), [])

    def test_env_override_wins_over_plugin_data(self):
        with mock.patch.dict(os.environ, {"CLAUDE_PLUGIN_DATA": "/x/y"}):
            self.assertEqual(str(self.events.db_path()), str(pathlib.Path(self._data.name) / "events.db"))


class HookLimit(unittest.TestCase):
    """hook が返す追加の文脈は、10,000 文字を超えると規則が切られる。実物の規則と、最悪の長さの記録で確かめる。"""

    def setUp(self):
        self._data = tempfile.TemporaryDirectory()
        self.addCleanup(self._data.cleanup)
        patcher = mock.patch.dict(os.environ, {"AGENT_COORDINATOR_DATA": self._data.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = pathlib.Path(self._data.name) / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        sys.path.insert(0, str(PLUGIN / "scripts"))
        import events
        self.events = events
        self.key = events.repo_root(self.repo)

    def context(self):
        raw = event("compact", cwd=str(self.repo))
        code, out = run(BOSS, raw)
        self.assertEqual(code, 0)
        return json.loads(out)["hookSpecificOutput"]["additionalContext"]

    def test_real_rules_leave_room_for_records(self):
        """記録が無いときの長さ。記録の節に、1,500 文字は残す。"""
        for i in range(3):
            self.events.record(self.events.db_path(), repo="/else", kind="thread_start", thread=f"t{i}")
        self.assertLessEqual(len(self.context()), hook.HOOK_LIMIT - 1500)

    def test_worst_case_records_stay_within_the_hook_limit_with_margin(self):
        db = self.events.db_path()
        for i in range(40):
            name = ("long-thread-name-" * 4 + str(i))
            self.events.record(db, repo=self.key, kind="thread_start", thread=name, summary="agent=x")
            self.events.record(db, repo=self.key, kind="accept", thread=name, summary="あ" * 300)
        for i in range(60):
            self.events.record(db, repo=self.key, kind="tool", thread="long-thread-name-" * 4 + "0", summary="あ" * 300)
        text = self.context()
        self.assertLessEqual(len(text), hook.HOOK_LIMIT - hook.HOOK_MARGIN)
        self.assertIn("未完のスレッド", text)

    def test_fit_events_cuts_at_line_boundaries_and_notes_it(self):
        lines = "\n".join(f"- 行 {i} " + "あ" * 50 for i in range(100))
        out = hook.fit_events(lines, hook.HOOK_LIMIT - hook.HOOK_MARGIN - 1000)
        self.assertLessEqual(len(out), 1000)
        self.assertIn("省略", out)
        self.assertTrue(all(l.startswith("- 行") or "省略" in l for l in out.splitlines()))

    def test_fit_events_returns_empty_when_there_is_no_room(self):
        self.assertEqual(hook.fit_events("- 行\n" * 50, hook.HOOK_LIMIT), "")

    def test_fit_events_keeps_short_text(self):
        self.assertEqual(hook.fit_events("- 行", 100), "- 行")


class CompactBoundaryNotYetWritten(unittest.TestCase):
    """実機では、SessionStart の compact の時点で、会話の記録に新しい compact_boundary の行が、まだ無い。"""

    def setUp(self):
        self.markers = [hook.skill_body(PLUGIN, n)[1] for n in ("coordinator-rules", "coordinator-local")]
        self.state_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.state_dir.cleanup)
        self.env = {**BOSS, "TMPDIR": self.state_dir.name}

    def raw(self, source, path, session="s1"):
        return event(source, transcript_path=path, session_id=session)

    def context(self, source, path):
        code, out = run(self.env, self.raw(source, path))
        self.assertEqual(code, 0)
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    def test_compact_reinjects_rules_although_the_old_body_is_still_in_the_transcript(self):
        path = transcript(self, [text_line(m) for m in self.markers])
        text = self.context("compact", path)
        self.assertIn(hook.skill_body(PLUGIN, "coordinator-rules")[0], text)
        self.assertIn(hook.skill_body(PLUGIN, "coordinator-local")[0], text)

    def test_next_prompt_after_the_boundary_and_injection_does_not_inject_again(self):
        path = transcript(self, [text_line(m) for m in self.markers])
        self.context("compact", path)
        after = transcript(self, [text_line(m) for m in self.markers] + [BOUNDARY, text_line("要約")] + [text_line(m) for m in self.markers])
        prompt = json.dumps({"hook_event_name": "UserPromptSubmit", "transcript_path": after, "session_id": "s1"})
        self.assertEqual(run(self.env, prompt), (0, ""))

    def test_second_compact_reinjects_again_even_when_the_boundary_position_differs_from_the_recorded_one(self):
        """実機では、1 回目に記録した位置（62）と、実際の境目の位置（63）が、ずれた。位置が違っても、2 回目で入れる。"""
        first = transcript(self, [text_line(m) for m in self.markers])
        self.context("compact", first)
        for offset in (0, 1, 5):
            with self.subTest(offset=offset):
                second = transcript(self, [text_line(m) for m in self.markers] + [text_line("途中")] * offset + [BOUNDARY, text_line("要約")] + [text_line(m) for m in self.markers])
                spath = hook.state_path(self.env, "s1")
                saved = json.loads(spath.read_text(encoding="utf-8"))
                text = self.context("compact", second)
                self.assertIn(hook.skill_body(PLUGIN, "coordinator-rules")[0], text)
                spath.write_text(json.dumps(saved), encoding="utf-8")

    def test_three_compacts_in_a_row_each_reinject(self):
        entries = [text_line(m) for m in self.markers]
        for n in range(3):
            path = transcript(self, entries)
            text = self.context("compact", path)
            self.assertIn(hook.skill_body(PLUGIN, "coordinator-rules")[0], text, n)
            entries = entries + [BOUNDARY, text_line("要約")] + [text_line(m) for m in self.markers]

    def test_compact_without_injection_still_counts_the_compact(self):
        """境目が先に書かれ、本文が境目の後にあって入れないときも、回数を数える。次の compact で、入れ損なわない。"""
        written = transcript(self, [text_line(m) for m in self.markers] + [BOUNDARY] + [text_line(m) for m in self.markers])
        self.assertEqual(self.context("compact", written), "")
        later = transcript(self, [text_line(m) for m in self.markers] + [BOUNDARY] + [text_line(m) for m in self.markers] + [BOUNDARY, text_line("要約")])
        self.assertIn(hook.skill_body(PLUGIN, "coordinator-rules")[0], self.context("compact", later))

    def test_resume_without_a_new_boundary_still_does_not_inject(self):
        path = transcript(self, [text_line(m) for m in self.markers])
        text = self.context("resume", path)
        self.assertNotIn(hook.skill_body(PLUGIN, "coordinator-rules")[0], text)


class ProjectsLog(unittest.TestCase):
    """Claude Projects のクラウド。transcript が無く、ルールを呼んだかをログで判断する。"""

    plugin = PLUGIN

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (pathlib.Path(tmp.name) / "library").mkdir()
        self.env = {**PROJECTS_ENV, "CLAUDE_CODE_REMOTE": "true", "CLAUDE_CODE_REMOTE_SESSION_ID": "cse_a", "AGENT_COORDINATOR_LIBRARY": f"{tmp.name}/library",
                    "AGENT_COORDINATOR_LOCAL": f"{tmp.name}/local", "TMPDIR": tmp.name, "HOME": tmp.name, "PATH": os.environ["PATH"]}
        patcher = mock.patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def read(self, name="thread-rules", **more):
        import events
        events.record_here(**{**dict(session="s", kind="tool", tool="Skill", summary=f"agent-coordinator:{name}", success=1), **more})

    def told(self, name="UserPromptSubmit", **more):
        out = run(self.env, json.dumps({"hook_event_name": name, "session_id": "s", "cwd": self.env["HOME"], **more}), self.plugin)[1]
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else None

    def test_the_message_ends_when_the_rules_were_read(self):
        self.assertEqual(self.told(), hook.START_MESSAGE)
        self.read(success=0)
        self.read(agent_id="sub")
        self.read("reviewer")
        self.assertEqual(self.told(), hook.START_MESSAGE)  # 失敗、サブエージェント、ルールでない skill
        self.read()
        self.assertIsNone(self.told())
        self.assertIsNone(self.told(session_id="再開した会話"))
        self.assertIsNone(self.told("SessionStart", source="resume"))
        self.assertEqual(self.told("SessionStart", source="clear"), hook.START_MESSAGE)

    def test_every_compact_brings_the_present_rules(self):
        self.assertEqual(self.told("SessionStart", source="compact"), hook.COMPACT_MESSAGE)
        self.read(version="0.1.0")
        for _ in range(2):
            text = self.told("SessionStart", source="compact")
            self.assertIn(THREAD_BODY, text)
            self.assertNotIn("coordinator-rules", text)
            self.assertIsNone(self.told())

    def test_the_coordinator_gets_both_rules(self):
        self.read("coordinator-rules")
        self.read("coordinator-projects")
        text = self.told("SessionStart", source="compact")
        for name in ("coordinator-rules", "coordinator-projects"):
            self.assertIn(hook.skill_body(PLUGIN, name)[0], text)
        self.assertLess(len(text), hook.HOOK_LIMIT)

    def update(self, *changes, version="9.9.9"):
        """プラグインを更新した後のフォルダ。changes は、本文に 1 行を足すルールの名前。"""
        root = pathlib.Path(tempfile.mkdtemp(dir=self.env["HOME"])) / "plugin"
        shutil.copytree(PLUGIN, root)
        for path in root.glob("skills/*/SKILL.md"):
            text = re.sub(r"（版 [\d.]+）", f"（版 {version}）", path.read_text(encoding="utf-8"))
            path.write_text(text + (f"\n新しい行 {version}\n" if path.parent.name in changes else ""), encoding="utf-8")
        self.plugin = root

    def test_a_running_thread_gets_changed_rules_once_at_the_next_message(self):
        self.told("SessionStart", source="startup")
        self.read()
        self.assertIsNone(self.told())
        for version in ("9.0.1", "9.0.2"):
            self.update("thread-rules", version=version)
            text = self.told()
            self.assertTrue(text.startswith(hook.LEAD))
            self.assertEqual((text.count(f"新しい行 {version}"), hook.skill_body(self.plugin, "thread-rules")[0] in text), (1, True))
            self.assertEqual([self.told() for _ in range(3)], [None] * 3)
        self.assertIn("新しい行 9.0.2", self.told("SessionStart", source="compact"))
        self.assertIsNone(self.told())

    def test_a_resumed_conversation_gets_the_change_only_with_the_message(self):  # 再開のとき、2 つの hook が同時に動く
        self.told("SessionStart", source="startup")
        self.read()
        self.update("thread-rules")
        self.assertIsNone(self.told("SessionStart", source="resume"))
        self.assertIn("新しい行", self.told())
        self.assertIsNone(self.told())

    def test_a_new_version_with_the_same_rules_brings_nothing(self):
        self.told("SessionStart", source="startup")
        self.read()
        self.update()
        self.assertEqual([self.told() for _ in range(3)], [None] * 3)
        self.update("coordinator-rules")  # 自分が読んでいないルールの変更
        self.assertIsNone(self.told())

    def test_an_update_before_the_rules_were_read_is_not_missed(self):
        self.told("SessionStart", source="startup")
        self.update("thread-rules")
        self.assertEqual(self.told(), hook.START_MESSAGE)
        self.read()  # 更新の後でも、Skill は会話の始めの本文を返すことがある
        self.assertIn("新しい行", self.told())
        self.assertIsNone(self.told())

    def test_a_thread_older_than_this_mechanism_gets_the_rules_once(self):
        self.read(version="0.72.0")
        self.assertIn(THREAD_BODY, self.told())
        self.assertIsNone(self.told())

    def test_the_coordinator_gets_both_changed_rules_within_the_limit(self):
        self.told("SessionStart", source="startup")
        for name in ("coordinator-rules", "coordinator-projects"):
            self.read(name)
        self.update("coordinator-rules", "coordinator-projects")
        text = self.told()
        self.assertEqual((text.count("新しい行"), len(text) < hook.HOOK_LIMIT), (2, True))

    def test_nothing_is_repeated_when_the_log_cannot_be_written_or_read(self):
        self.told("SessionStart", source="startup")
        self.read()
        self.update("thread-rules")
        import events
        with mock.patch.object(events, "record_here", side_effect=OSError):
            self.assertEqual([self.told() for _ in range(3)], [None] * 3)
        self.assertIn("新しい行", self.told())

    def test_a_readable_transcript_is_compared_only_once(self):
        path = transcript(self, [invoke(), text_line(THREAD_BODY)])
        self.read()
        self.update("thread-rules")
        self.assertIn("新しい行", self.told(transcript_path=path))
        self.assertIsNone(self.told(transcript_path=path))

    def test_a_log_of_another_thread_does_not_count(self):
        self.read()
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_REMOTE_SESSION_ID": "cse_b"}):
            self.assertEqual(self.told(), hook.START_MESSAGE)


if __name__ == "__main__":
    unittest.main()
