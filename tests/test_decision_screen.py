import copy
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugins/agent-coordinator/skills/decision-screen"
SAMPLE = json.loads((ROOT / "tests/decision/sample.json").read_text(encoding="utf-8"))
REVIEW = json.loads((ROOT / "tests/decision/review-sample.json").read_text(encoding="utf-8"))
UV = shutil.which("uv")


def cli(*args, python=None):
    command = [python, "-S", "scripts/cli.py", *args] if python else [UV, "run", "--quiet", "scripts/cli.py", *args]
    return subprocess.run(command, cwd=SKILL, capture_output=True, text=True)


def write(tmp, doc, name="doc.json"):
    path = pathlib.Path(tmp) / name
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


@unittest.skipUnless(UV, "uv が無いので、描く試験を飛ばす（uv を入れると動く）")
class DecisionScreen(unittest.TestCase):
    def render(self, doc):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "page.html"
            run = cli("render", "decision", str(write(tmp, doc)), "--out", str(out))
            page = out.read_text(encoding="utf-8") if out.exists() else None
            return run, page

    def violations(self, change):
        doc = copy.deepcopy(SAMPLE)
        change(doc)
        with tempfile.TemporaryDirectory() as tmp:
            run = cli("shape", "decision", str(write(tmp, doc)))
        self.assertEqual(run.returncode, 1, run.stdout)
        return json.loads(run.stdout)["violations"]

    def test_sample_is_rendered_with_recommended_picks(self):
        run, page = self.render(SAMPLE)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('<code id="line">D1-A D2-A D3-A</code>', page)
        self.assertEqual(page.count('<section class="item"'), 3)
        self.assertEqual(page.count(" checked>"), 3)
        self.assertEqual(page.count('class="rec">推奨<'), 3)
        for title in ("変える前の要求", "変えた後の要求", "動いた出力", "理由", "出所", "確かさ"):
            self.assertIn(title, page)
        self.assertNotIn("{{", page)

    def test_text_is_escaped(self):
        doc = copy.deepcopy(SAMPLE)
        doc["items"][0]["reason"] = "<script>alert(1)</script>"
        run, page = self.render(doc)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("<script>alert(1)", page)
        self.assertIn("&lt;script&gt;", page)

    def test_without_basis_there_is_no_recommendation(self):
        def no_basis(d):
            d["items"][0].update(confidence="根拠なし", sources=[])
        found = self.violations(no_basis)
        self.assertTrue(any(v["location"] == "/items/0" and "pick を消す" in v["reason"] for v in found), found)

        doc = copy.deepcopy(SAMPLE)
        no_basis(doc)
        del doc["items"][0]["pick"]
        run, page = self.render(doc)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('<code id="line">D1-? D2-A D3-A</code>', page)
        self.assertEqual(page.count(" checked>"), 2)

    def test_recommendation_needs_a_source(self):
        found = self.violations(lambda d: d["items"][0].update(sources=[]))
        self.assertEqual([v["location"] for v in found], ["/items/0/sources"])

    def test_each_violation_is_caught_with_location_and_next_action(self):
        cases = {
            "欄が無い": (lambda d: d["items"][0].pop("reason"), "/items/0", "'reason' is a required property"),
            "選択肢が 1 個": (lambda d: d["items"][0].update(options=d["items"][0]["options"][:1]), "/items/0/options", "too short"),
            "選択肢が 5 個": (lambda d: d["items"][2]["options"].append(dict(d["items"][2]["options"][0], key="E")), "/items/2/options", "too long"),
            "確かさの語": (lambda d: d["items"][0].update(confidence="たぶん"), "/items/0/confidence", "is not one of"),
            "出所の種類": (lambda d: d["items"][0]["sources"][0].update(kind="記憶"), "/items/0/sources/0/kind", "is not one of"),
            "残っていることが 4 行": (lambda d: d.update(remaining=["a", "b", "c", "d"]), "/remaining", "too long"),
            "知らない欄": (lambda d: d["items"][0].update(note="x"), "/items/0", "'note' was unexpected"),
            "前だけの差分": (lambda d: d["items"][1]["evidence"].pop("after"), "/items/1/evidence", "'after' is a dependency of 'before'"),
            "id を書く": (lambda d: d["items"][0].update(id="1"), "/items/0", "'id' was unexpected"),
            "id を重ねて書く": (lambda d: [i.update(id="D1") for i in d["items"][:2]], "/items/1", "'id' was unexpected"),
            "key の順": (lambda d: d["items"][1]["options"][1].update(key="C"), "/items/1/options/1/key", "'B' was expected"),
            "無い選択肢の推奨": (lambda d: d["items"][0].update(pick="D"), "/items/0/options", "too short"),
        }
        self.assertEqual(len(cases), 12)
        for name, (change, location, reason) in cases.items():
            with self.subTest(name):
                found = self.violations(change)
                self.assertTrue(any(v["location"] == location and reason in v["reason"] for v in found), found)
                self.assertTrue(all("もう一度実行する" in v["next_action"] for v in found), found)

    def test_review_sample_is_rendered_as_approval_page(self):
        run, page = self.render(REVIEW)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("<h1>PR #33 の変更</h1>", page)
        for title in ("何が変わったか", "信じてよいか", "人が決める場面か", "振る舞いの前後", "構成の前後", "見ないでよい物"):
            self.assertIn(title, page)
        self.assertEqual(page.count("<dt>"), 3)
        self.assertEqual(page.count('<span class="st">'), 4)
        self.assertEqual(page.count("<svg "), 4)
        self.assertEqual(page.count('class="ba"'), 2)  # 振る舞いと構成の、後の図に 1 つずつ
        self.assertIn('<details class="code"><summary>', page)
        self.assertIn('<span class="del"><b>-</b><s>', page)
        self.assertNotIn('class="remaining"', page)
        self.assertIn('<code id="line">D1-A</code>', page)
        self.assertIn(REVIEW["review"]["behavior"]["sample"], page)

    def test_broken_diagram_is_not_drawn(self):
        def unknown_end(d):
            d["review"]["structure"]["after"]["links"][0]["to"] = "render-tool"
        def same_id(d):
            d["review"]["structure"]["after"]["boxes"][1]["id"] = "builder"
        def same_place(d):
            d["review"]["structure"]["after"]["boxes"][1].update(col=1, row=1)
        for name, change, reason in (("つながりの先が無い", unknown_end, "つながりの元か先の箱が無い"), ("id の重なり", same_id, "図の箱の id が重なっている"), ("位置の重なり", same_place, "図の箱の位置が重なっている")):
            with self.subTest(name):
                doc = copy.deepcopy(REVIEW)
                change(doc)
                run, page = self.render(doc)
                self.assertEqual(run.returncode, 1)
                self.assertIsNone(page)
                self.assertIn(reason, run.stderr)

    def test_long_box_text_is_fitted_to_the_box(self):
        doc = copy.deepcopy(REVIEW)
        doc["review"]["structure"]["after"]["boxes"][0]["name"] = "決める画面のテンプレートとトークンの組"
        run, page = self.render(doc)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('textLength="148" lengthAdjust="spacingAndGlyphs">決める画面のテンプレートとトークンの組<', page)
        self.assertNotIn('textLength="148" lengthAdjust="spacingAndGlyphs">Agents Skills Builder<', page)

    def test_review_without_scenes_says_none(self):
        doc = copy.deepcopy(REVIEW)
        doc["review"]["scenes"] = []
        run, page = self.render(doc)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('<p class="none">該当なし</p>', page)

    def test_review_violations_are_caught(self):
        def review(change):
            def apply(d):
                d.clear()
                d.update(copy.deepcopy(REVIEW))
                change(d)
            return apply
        cases = {
            "観点の答えが無い": (lambda d: d["review"]["answers"].pop("trust"), "/review/answers", "'trust' is a required property"),
            "答えの状態の語": (lambda d: d["review"]["answers"]["decide"].update(state="危ない"), "/review/answers/decide/state", "is not one of"),
            "意図に出所が無い": (lambda d: d["review"]["intent"].update(sources=[]), "/review/intent/sources", "should be non-empty"),
            "振る舞いで変わった段が 2 つ": (lambda d: d["review"]["behavior"]["after"]["steps"][0].update(state="変わった"), "/review/behavior/after/steps", "Too many items match"),
            "振る舞いの段が 5 つ": (lambda d: d["review"]["behavior"]["after"]["steps"].extend([d["review"]["behavior"]["after"]["steps"][0]] * 2), "/review/behavior/after/steps", "too long"),
            "見本の URL が https でない": (lambda d: d["review"]["behavior"].update(sample="file:///tmp/a.html"), "/review/behavior/sample", "does not match"),
            "構成で変わった箱が 2 つ": (lambda d: d["review"]["structure"]["after"]["boxes"][0].update(state="変わった"), "/review/structure/after/boxes", "Too many items match"),
            "箱の位置が図の外": (lambda d: d["review"]["structure"]["after"]["boxes"][0].update(row=3), "/review/structure/after/boxes/0/row", "greater than the maximum"),
            "信じてよいかの欄が足りない": (lambda d: d["review"]["trust"].pop("rollback"), "/review/trust", "'rollback' is a required property"),
            "人が決める場面の種類": (lambda d: d["review"]["scenes"][0].update(kind="大事"), "/review/scenes/0/kind", "is not one of"),
            "差分の記号": (lambda d: d["review"]["code"][0]["lines"][0].update(sign="*"), "/review/code/0/lines/0/sign", "is not one of"),
            "承認の画面に残っていること": (lambda d: d.update(remaining=["a"]), "", "remaining を消す"),
            "承認の選択肢の順": (lambda d: d["items"][0]["options"].reverse() or [o.update(key=k) for o, k in zip(d["items"][0]["options"], "AB")], "/items/0/options/0/label", "'承認する' was expected"),
            "承認の選択肢が 3 つ": (lambda d: d["items"][0]["options"].append({"key": "C", "label": "待つ", "visible": "v", "cost": "c"}), "/items/0/options", "too long"),
        }
        for name, (change, location, reason) in cases.items():
            with self.subTest(name):
                found = self.violations(review(change))
                self.assertTrue(any(v["location"] == (location or "/") and reason in v["reason"] for v in found), found)

    def test_render_writes_no_html_when_invalid(self):
        bad = copy.deepcopy(SAMPLE)
        del bad["remaining"]
        run, page = self.render(bad)
        self.assertEqual(run.returncode, 1)
        self.assertIsNone(page)
        self.assertFalse(json.loads(run.stdout)["ok"])


class DecisionScreenWithoutDependencies(unittest.TestCase):
    def test_missing_library_says_how_to_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "page.html"
            run = cli("render", "decision", str(write(tmp, SAMPLE)), "--out", str(out), python=sys.executable)
            self.assertEqual(run.returncode, 1)
            self.assertIn("uv run scripts/cli.py", run.stderr)
            self.assertIn("pip install", run.stderr)
            self.assertFalse(out.exists())

    def test_skill_tells_what_to_do_without_uv(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("uv: command not found", text)
        self.assertIn("https://docs.astral.sh/uv/getting-started/installation/", text)


class CopiedParts(unittest.TestCase):
    def test_copied_parts_match_the_builder_record(self):
        record = json.loads((SKILL / "scripts/skill_outputs.installed.json").read_text(encoding="utf-8"))["files"]
        self.assertTrue(record)
        for path, digest in record.items():
            with self.subTest(path):
                self.assertEqual(hashlib.sha256((SKILL / path).read_bytes()).hexdigest(), digest)

    def test_local_coordinator_calls_the_skill(self):
        text = (ROOT / "plugins/agent-coordinator/skills/coordinator-local/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## 決める画面", text)
        self.assertIn("Skill「agent-coordinator:decision-screen」", text)
        self.assertIn("ユーザーが `D1-A` を返したらマージし、`D1-B` なら直す点を端末でユーザーに聞き、その言葉のままスレッドに頼みます", text)
        self.assertIn("（説明の「人の承認が要るか」が「要る」なら、さらに「決める画面」でユーザーが承認してから）", text)

    def test_skill_runs_the_command_without_moving(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`uv run <この Skill のフォルダ>/scripts/cli.py render decision <JSON> --out <HTML>`", text)
        self.assertIn("作業のフォルダは移らない", text)


if __name__ == "__main__":
    unittest.main()
