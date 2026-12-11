import copy
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/agent-coordinator/scripts/decision.py"
SAMPLE = json.loads((ROOT / "tests/decision/sample.json").read_text(encoding="utf-8"))
spec = importlib.util.spec_from_file_location("decision", SCRIPT)
decision = importlib.util.module_from_spec(spec)
spec.loader.exec_module(decision)


def broken(change):
    doc = copy.deepcopy(SAMPLE)
    change(doc)
    return decision.validate(doc)


class DecisionScreen(unittest.TestCase):
    def test_sample_is_valid_and_rendered_with_recommended_picks(self):
        self.assertEqual(decision.validate(SAMPLE), [])
        page = decision.render(SAMPLE)
        self.assertIn('<code id="line">D1-A D2-A D3-A</code>', page)
        self.assertEqual(page.count('<section class="item"'), 3)
        self.assertEqual(page.count(" checked>"), 3)
        self.assertEqual(page.count('class="rec">推奨<'), 3)
        self.assertIn("変える前の要求", page)
        self.assertIn("動いた出力", page)
        self.assertNotIn("$", page.replace("$ wc", ""))

    def test_text_is_escaped(self):
        doc = copy.deepcopy(SAMPLE)
        doc["items"][0]["reason"] = "<script>alert(1)</script>"
        page = decision.render(doc)
        self.assertNotIn("<script>alert(1)", page)
        self.assertIn("&lt;script&gt;", page)

    def test_without_basis_there_is_no_recommendation(self):
        def no_basis(d):
            item = d["items"][0]
            item["confidence"] = "根拠なし"
            item["sources"] = []
        self.assertTrue(any("pick を消してください" in m for m in broken(no_basis)))

        def fixed(d):
            no_basis(d)
            del d["items"][0]["pick"]
        self.assertEqual(broken(fixed), [])
        doc = copy.deepcopy(SAMPLE)
        fixed(doc)
        page = decision.render(doc)
        self.assertIn('<code id="line">D1-? D2-A D3-A</code>', page)
        self.assertEqual(page.count(" checked>"), 2)

    def test_recommendation_needs_a_source(self):
        found = broken(lambda d: d["items"][0].update(sources=[]))
        self.assertEqual(found, ["items[0].sources（理由の出所）：0 個です。1 個以上書いてください"])

    def test_each_violation_says_what_to_do_next(self):
        cases = {
            "欄が無い": (lambda d: d["items"][0].pop("reason"), "reason（推奨の理由。出所から言えることだけを書く）を書いてください"),
            "選択肢が 1 個": (lambda d: d["items"][0].update(options=d["items"][0]["options"][:1]), "2 個以上書いてください"),
            "選択肢が 5 個": (lambda d: d["items"][2]["options"].append(dict(d["items"][2]["options"][0], key="E")), "4 個以内に絞ってください"),
            "確かさの語": (lambda d: d["items"][0].update(confidence="たぶん"), "実測 ・ 原典 ・ 推定 ・ 根拠なし のどれかを書いてください"),
            "出所の種類": (lambda d: d["items"][0]["sources"][0].update(kind="記憶"), "利用者の言葉 ・ 承認済みの決定 ・ 実測 ・ 原典 のどれかを書いてください"),
            "残っていることが 4 行": (lambda d: d.update(remaining=["a", "b", "c", "d"]), "3 個以内に絞ってください"),
            "知らない欄": (lambda d: d["items"][0].update(note="x"), "note という欄はありません"),
            "前だけの差分": (lambda d: d["items"][1]["evidence"].pop("after"), "after（変えた後の要求）も書いてください"),
            "id の形": (lambda d: d["items"][0].update(id="1"), "^D[1-9][0-9]*$ の形で書いてください"),
            "id の重なり": (lambda d: d["items"][1].update(id="D1"), "別の番号を振ってください"),
            "key の順": (lambda d: d["items"][1]["options"][1].update(key="C"), "A から順に A ・ B と振ってください"),
            "無い選択肢の推奨": (lambda d: d["items"][0].update(pick="D"), "A ・ B ・ C のどれかを書いてください"),
        }
        for name, (change, expected) in cases.items():
            with self.subTest(name):
                found = broken(change)
                self.assertTrue(any(expected in m for m in found), found)

    def test_command_writes_no_html_when_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "page.html"
            bad = copy.deepcopy(SAMPLE)
            del bad["remaining"]
            run = subprocess.run([sys.executable, str(SCRIPT), "-", str(out)], input=json.dumps(bad),
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 1)
            self.assertIn("remaining がありません", run.stderr)
            self.assertIn("JSON を直して、もう一度実行してください", run.stderr)
            self.assertFalse(out.exists())

            run = subprocess.run([sys.executable, str(SCRIPT), "-", str(out)], input="{", capture_output=True, text=True)
            self.assertEqual(run.returncode, 1)
            self.assertIn("その箇所を直して", run.stderr)

            run = subprocess.run([sys.executable, str(SCRIPT), "-", str(out)], input=json.dumps(SAMPLE),
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("Artifact ツールで", run.stdout)
            self.assertTrue(out.read_text(encoding="utf-8").startswith("<!doctype html>"))

    def test_local_coordinator_tells_when_and_how_to_open_the_screen(self):
        text = (ROOT / "plugins/agent-coordinator/skills/coordinator-local/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## 決める画面", text)
        self.assertIn("`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/decision.py - <HTML のパス>`", text)
        self.assertIn("Artifact ツール", text)


if __name__ == "__main__":
    unittest.main()
