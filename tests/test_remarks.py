import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

os.environ["AGENT_COORDINATOR_LIBRARY"] = ""  # 本物のライブラリに、試験の行を足さない

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugins/agent-coordinator"
THREAD = PLUGIN / "scripts/thread.py"
sys.path.insert(0, str(PLUGIN / "scripts"))
import events  # noqa: E402



class Remarks(unittest.TestCase):
    """Claude Projects のクラウド。スレッドごとにマシンが分かれ、ライブラリだけを共有する。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        (self.root / "library").mkdir()
        self.a, self.b, self.c = (self.machine(n) for n in ("cse_a", "cse_b", "cse_c"))

    def machine(self, name, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("AGENT_COORDINATOR_DATA", "AGENT_COORDINATOR_THREAD", "AGENT_COORDINATOR_ROLE", "CLAUDE_CODE_SESSION_ID")}
        return {**env, "CLAUDE_CODE_PROJECTS_SESSION": "1", "CLAUDE_CODE_REMOTE": "true", "AGENT_COORDINATOR_LIBRARY": str(self.root / "library"),
                "CLAUDE_PLUGIN_DATA": str(self.root / name), "CLAUDE_CODE_REMOTE_SESSION_ID": name, **extra}

    def cli(self, env, *args, code=0, cwd=None):
        r = subprocess.run([sys.executable, str(THREAD), *args], env=env, cwd=cwd or self.root, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, code, r.stderr)
        return r.stdout + r.stderr

    def claim(self, env, target="検索画面", **more):
        return self.cli(env, "claim", target, "変更", **more)

    def test_a_remark_of_another_thread_is_given_when_the_work_starts(self):
        self.assertNotIn("過去の指摘", self.claim(self.a))
        self.cli(self.a, "remark", "すべての文章", "「決まり」ではなく「ルール」", "2026-01-31T18:00+09:00")
        text = self.claim(self.b)
        self.assertIn("担当を保存した", text)
        self.assertIn("過去の指摘 1 件", text)
        self.assertIn("適用範囲「すべての文章」：「決まり」ではなく「ルール」", text)
        self.assertIn("過去の指摘 1 件", self.claim(self.c))  # 別の会話にも渡す
        self.assertNotIn("過去の指摘", self.claim(self.a, "一覧画面"))  # この会話で受けて保存した指摘は、会話にある

    def test_only_new_remarks_are_given_until_the_conversation_is_compacted(self):
        self.cli(self.b, "remark", "文章", "指摘1")
        self.assertIn("指摘1", self.claim(self.a))
        self.assertNotIn("指摘1", self.claim(self.a, "一覧画面"))
        self.cli(self.b, "remark", "文章", "指摘2", "2026-01-31T18:00+09:00")  # 前の日時の指摘を、後から保存する
        text = self.claim(self.a, "設定画面")
        self.assertIn("過去の指摘 1 件", text)
        self.assertIn("指摘2", text)
        self.cli(self.a, "remark", "文章", "この会話の指摘")
        with mock.patch.dict(os.environ, self.a, clear=True):
            events.record_here(session="前と違うプロセス", kind="compact")
        text = self.claim(self.a)  # 担当中の対象でも渡す
        for word in ("担当中の対象", "過去の指摘 3 件", "指摘1", "指摘2", "この会話の指摘"):
            self.assertIn(word, text)
        self.assertNotIn("過去の指摘", self.claim(self.a))

    def test_a_cancelled_remark_is_neither_listed_nor_shown(self):
        when = "2026-01-31T18:00+09:00"
        self.cli(self.a, "remark", "文章", "残す指摘", when)
        self.cli(self.a, "remark", "文章", "消す指摘", when)
        text = self.cli(self.b, "remarks")
        self.assertIn("利用者の指摘 2 件", text)
        self.assertIn("2026-01-31", text)
        block = next(b for b in text.split("\n\n") if "消す指摘" in b)
        key = block.split("番号 ")[1].split("\n")[0]
        self.assertIn("取り消した", self.cli(self.b, "remark", "--cancel", key))  # 別のスレッドからも取り消せる
        self.assertIn("無い", self.cli(self.b, "remark", "--cancel", key, code=1))
        text = self.cli(self.a, "remarks")
        self.assertIn("利用者の指摘 1 件", text)
        self.assertNotIn("消す指摘", text)
        why = self.claim(self.b)
        self.assertIn("残す指摘", why)
        self.assertNotIn("消す指摘", why)
        self.assertIn("保存した", self.cli(self.a, "remark", "文章", "消す指摘"))  # 取り消した後に、もう一度保存できる

    def test_the_same_remark_is_saved_once_and_input_is_checked(self):
        self.assertIn("保存した", self.cli(self.a, "remark", "文章", "指摘"))
        self.assertIn("保存済み", self.cli(self.b, "remark", "文章", "指摘"))
        self.assertIn("時差", self.cli(self.a, "remark", "文章", "別の指摘", "2026-01-31T18:00", code=1))
        self.cli(self.a, "remark", "文章", " ", code=1)
        self.assertIn("1 件", self.cli(self.a, "remarks"))

    def test_a_remark_saved_by_two_threads_at_once_is_one_with_both_scopes(self):
        for env, scope, text in ((self.a, "一覧画面", "ボタンが多い。\n見にくい"), (self.b, "すべての画面", "ボタンが多い。見にくい ")):
            with mock.patch.dict(os.environ, env, clear=True):  # 同時に保存したときは、互いの行がまだ見えない
                events.record_here(repo="", session=env["CLAUDE_CODE_REMOTE_SESSION_ID"], kind="remark", tool=scope, summary=text)
        for text in (self.cli(self.c, "remarks"), self.claim(self.c)):
            self.assertEqual(text.count("見にくい"), 1)
            self.assertIn("一覧画面", text)
            self.assertIn("すべての画面", text)
        self.assertIn("保存済み", self.cli(self.c, "remark", "一覧画面", "ボタンが多い。見にくい"))
        with mock.patch.dict(os.environ, self.c, clear=True):
            keys = events.remarks(events.db_path())[0][0]["keys"]
        self.assertEqual(len(keys), 2)
        self.cli(self.c, "remark", "--cancel", keys[1])  # まとめたどの番号でも、全部を取り消す
        self.assertNotIn("見にくい", self.cli(self.a, "remarks"))

    def test_remarks_are_not_counted_as_operations(self):
        self.cli(self.b, "remark", "文章", "指摘")
        self.claim(self.a)
        with mock.patch.dict(os.environ, self.a, clear=True):
            self.assertEqual(events.totals(events.db_path())["threads"], [])

    def test_a_long_list_fits_and_keeps_the_newest(self):
        with mock.patch.dict(os.environ, self.b, clear=True):
            for n in range(20):
                events.save_remark(None, "文章", f"指摘{n:02}" + "あ" * 900, 1_700_000_000 + n)
        why = self.claim(self.a)
        self.assertLess(len(why), 9500)
        self.assertIn("指摘19", why)
        self.assertNotIn("指摘00", why)
        self.assertRegex(why, r"ほか \d+ 件は、ツール remarks で読む\n$")

    def test_on_one_machine_each_repository_has_its_own(self):
        env = {k: v for k, v in self.a.items() if not k.startswith("CLAUDE_CODE")}
        one, two = self.root / "one", self.root / "two"
        for d in (one, two):
            d.mkdir()
            subprocess.run(["git", "init", "-q", str(d)], check=True)
        self.cli(env, "remark", "文章", "指摘", cwd=one)
        self.assertIn("0 件", self.cli(env, "remarks", cwd=two))
        self.assertNotIn("過去の指摘", self.claim(env, cwd=two))
        self.assertIn("過去の指摘 1 件", self.cli({**env, "CLAUDE_CODE_SESSION_ID": "t"}, "claim", "検索画面", "変更", cwd=one))


if __name__ == "__main__":
    unittest.main()
