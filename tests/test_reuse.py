"""会話の結果の保存と使い回し（reuse.py と talk.py）の単体テスト。モデルの代わりに、呼ばれた回数を数える小さなプログラムを動かす。"""
import contextlib
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import reuse  # noqa: E402
import talk  # noqa: E402
import verify  # noqa: E402

FAKE = """#!{python}
import json, os, pathlib, re, sqlite3, sys, time
text = sys.stdin.read()
with open({calls!r}, "a") as f:
    f.write("x")
if text == "壊れる":
    sys.exit(1)
pathlib.Path("page.html").open("a").write(text + "\\n")
name = os.environ["CLAUDE_CODE_REMOTE_SESSION_ID"]
sent = pathlib.Path("..", name.removeprefix("cse_") + ".sent")
sent.open("a").write(json.dumps({{"tool": "post_message", "text": text}}) + "\\n")
con = sqlite3.connect(pathlib.Path(os.environ["AGENT_COORDINATOR_LIBRARY"], name + ".db"))
con.execute("CREATE TABLE IF NOT EXISTS events (ts REAL)")
con.execute("INSERT INTO events VALUES (?)", [time.time()])
con.commit()
log = pathlib.Path({projects!r}, re.sub(r"[^A-Za-z0-9]", "-", os.getcwd()), "a.jsonl")
log.parent.mkdir(parents=True, exist_ok=True)
log.open("a").write(text + "\\n")
"""


class Reuse(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = pathlib.Path(folder.name).resolve()
        self.calls, self.projects = self.base / "calls", self.base / "projects"
        fake = self.base / "claude"
        fake.write_text(FAKE.format(python=sys.executable, calls=str(self.calls), projects=str(self.projects)), encoding="utf-8")
        fake.chmod(0o755)
        self.plugin = self.base / "plugin"
        (self.plugin / "skills").mkdir(parents=True)
        (self.plugin / "skills/SKILL.md").write_text("ルール 1", encoding="utf-8")
        for patch in (mock.patch.object(reuse, "PROJECTS", self.projects), mock.patch.object(pathlib.Path, "home", lambda: self.base), mock.patch.object(talk, "alone", lambda: "{}"), mock.patch.object(reuse, "version", lambda: "1.0"),
                      mock.patch.object(talk.shutil, "which", lambda name: str(fake)), mock.patch.dict(os.environ, {"SMOKE_STORE": str(self.base / "store"), "SMOKE_REPORT": str(self.base / "report")})):
            patch.start()
            self.addCleanup(patch.stop)

    def ran(self):
        """モデルを動かした回数"""
        return len(self.calls.read_text()) if self.calls.exists() else 0

    def why(self):
        return [json.loads(x).get("why", "再利用") for x in (self.base / "report").read_text(encoding="utf-8").splitlines()]

    def run_talk(self, *texts, page="元の内容\n", more="", name="one", between=None):
        """検証を 1 回動かす。毎回、新しいフォルダから始める。"""
        root = reuse.room("test")
        (root / "library").mkdir()
        t = talk.Talk(root, name, "スレッド", "sonnet", {"page.html": page})
        t.plugin, t.more = self.plugin, more
        for i, text in enumerate(texts):
            if i and between:
                between(t)
            t.say(text, more=bool(i))
        return t

    def test_the_same_conditions_run_no_model_and_give_the_same_result(self):
        first = self.run_talk("一", "二")
        want = first.files(), first.posts()
        again = self.run_talk("一", "二")
        self.assertEqual(self.ran(), 2)
        self.assertEqual((again.files(), again.posts()), want)
        self.assertEqual(want[0]["page.html"], "元の内容\n一\n二\n")
        self.assertEqual((self.projects / reuse.slug(again.dir) / "a.jsonl").read_text(encoding="utf-8"), "一\n二\n")
        self.assertEqual(self.why(), ["保存した結果が無い"] * 2 + ["再利用"] * 2)

    def test_any_changed_condition_runs_the_model_again(self):
        self.run_talk("一")
        (self.plugin / "skills/SKILL.md").write_text("ルール 2", encoding="utf-8")
        self.run_talk("一")
        self.assertEqual((self.ran(), self.why()[-1]), (2, "変わった物：プラグイン（plugin/skills/SKILL.md）"))
        self.run_talk("一", page="別の内容\n")
        self.assertEqual((self.ran(), self.why()[-1]), (3, "変わった物：ファイル（one/page.html）"))
        self.run_talk("二")
        self.run_talk("一", more="追加の指示")
        self.assertEqual((self.ran(), self.why()[-2:]), (5, ["変わった物：依頼文、ファイル（one/page.html）", "変わった物：依頼文、起動の引数"]))
        with mock.patch.object(talk, "tools", lambda: "別のツール"):
            self.run_talk("一")
        self.assertEqual(self.ran(), 6)
        with mock.patch.object(reuse, "version", lambda: "1.1"):
            self.run_talk("一")
        self.assertEqual((self.ran(), self.why()[-1]), (7, "変わった物：Claude Code の版、代わりのツール"))

    def test_only_the_newest_results_stay(self):
        for text in "一二三四":
            self.run_talk(text)
        self.assertEqual(len(list((self.base / "store").rglob("*.tar.gz"))), reuse.KEEP)
        self.run_talk("四")
        self.assertEqual(self.ran(), 4)
        self.run_talk("一")
        self.assertEqual(self.ran(), 5)

    def test_a_changed_first_request_also_runs_the_next_one(self):
        self.run_talk("一", "二")
        self.run_talk("別", "二")
        self.assertEqual((self.ran(), self.why()[-1]), (4, "変わった物：前の依頼"))

    def test_a_restored_talk_can_go_on_with_a_new_request(self):
        self.run_talk("一", "二")
        t = self.run_talk("一", "三")
        self.assertEqual((self.ran(), t.files()["page.html"]), (3, "元の内容\n一\n三\n"))

    def test_preparation_between_the_requests_is_a_condition(self):
        self.run_talk("一", "二")
        self.run_talk("一", "二", between=lambda t: t.kept.step("ログの時刻をずらす"))
        self.assertEqual((self.ran(), self.why()[-1]), (3, "変わった物：準備"))
        self.run_talk("一", "二", between=lambda t: (t.dir / "料金.ok").touch())
        self.assertEqual((self.ran(), self.why()[-1]), (4, "変わった物：ファイル（one/料金.ok）、準備"))

    def test_the_preparation_of_another_talk_is_a_condition(self):
        def ready(target):
            other = reuse.Kept("other")
            other.step("claim", target)
            return lambda t: t.kept.after(other)
        self.run_talk("一", "二", between=ready("検索画面"))
        self.run_talk("一", "二", between=ready("検索画面"))
        self.assertEqual(self.ran(), 2)
        self.run_talk("一", "二", between=ready("一覧画面"))
        self.assertEqual((self.ran(), self.why()[-1]), (3, "変わった物：準備"))

    def test_a_failed_talk_is_not_kept(self):
        for _ in range(2):
            with contextlib.redirect_stdout(None):
                self.run_talk("壊れる")
        self.assertEqual(self.ran(), 2)

    def test_the_time_is_not_a_condition_and_the_log_moves_to_now(self):
        self.assertRegex(reuse.fill("<<now-30>> <<now>>"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.run_talk("今は <<now>>")
        with mock.patch.object(time, "time", lambda now=time.time() + 7200: now):
            t = self.run_talk("今は <<now>>")
            with contextlib.closing(sqlite3.connect(t.root / "library/cse_one.db")) as con:
                self.assertLess(abs(con.execute("SELECT ts FROM events").fetchone()[0] - time.time()), 60)
            self.assertLess(t.kept.at, time.time() - 7000)  # 予定の時刻は、会話を動かしたときから数える
        self.assertEqual(self.ran(), 1)

    def test_without_the_store_every_talk_runs_the_model(self):
        del os.environ["SMOKE_STORE"]
        self.run_talk("一")
        self.run_talk("一")
        self.assertEqual(self.ran(), 2)


class Report(unittest.TestCase):
    def test_the_comment_has_the_usage_the_reused_talks_and_the_reasons(self):
        new = {"name": "a", "turn": 1, "reused": False, "why": "変わった物：依頼文"}
        ok = {"title": "担当", "ok": True, "ng": [], "guess": 16, "tokens": [1, 100_000, 50_000, 9_999], "talks": [new, {"name": "b", "turn": 1, "reused": True}]}
        text = verify.report([ok, {**ok, "title": "準備", "ok": False, "ng": ["NG 条件"], "tokens": [0, 400_000, 0, 0], "talks": [new]}])
        for x in ("使用量：約 56 万トークン（見込み 約 32 万）。新しく動かした会話 2 件、保存した結果を使った会話 1 件", "**担当：合格**", "**準備：不合格**\n- NG 条件", "- 動かした理由：変わった物：依頼文：a"):
            self.assertIn(x, text)
        self.assertEqual(text.count("見込みを大きく超えた"), 1)
        self.assertIn("見込みを大きく超えた", text.partition("準備")[2])
        self.assertEqual(verify.report([]), "")


if __name__ == "__main__":
    unittest.main()
