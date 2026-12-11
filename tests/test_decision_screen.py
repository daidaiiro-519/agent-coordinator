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
        for title in ("何が変わったか", "信じてよいか", "人が決める場面か", "振る舞いの前後", "使うたびの量", "構成の前後",
                      "確かめていない場面", "動いた証拠", "影響範囲", "要求の層", "取り消せない操作", "戻し方", "見ないでよい物"):
            self.assertIn(title, page)
        self.assertEqual(page.count("<dt>"), 5)
        self.assertEqual(page.count("<svg "), 4)
        self.assertEqual(page.count('class="ba"'), 2)  # 振る舞いと構成の、後の図に 1 つずつ（focus で選んだ物）
        self.assertEqual(page.count('<tspan class="mu"> ・ 変わった</tspan>'), 1)  # focus でない変わった段
        self.assertEqual(page.count('<text class="mu" x="16" y="88">変わった</text>'), 1)  # focus でない変わった箱
        self.assertEqual(page.count('<span class="bar">'), 4)
        self.assertIn("✓ 合格 ・ 回数 2", page)
        self.assertIn('<span class="st">行を示した</span>', page)
        self.assertIn('<details class="code"><summary>', page)
        self.assertNotIn('class="remaining"', page)
        self.assertIn('<code id="line">D1-A</code>', page)
        self.assertIn(REVIEW["review"]["behavior"]["sample"], page)

    def test_requirement_untouched_is_one_line(self):
        doc = copy.deepcopy(REVIEW)
        doc["review"]["decide"]["requirement"] = {"state": "触れない"}
        run, page = self.render(doc)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("<dt>要求の層</dt><dd>触れない</dd>", page)

    def test_box_name_fits_the_box_or_is_refused(self):
        def name(text):
            def apply(d):
                d.clear()
                d.update(copy.deepcopy(REVIEW))
                d["review"]["structure"]["after"]["boxes"]["1-1"]["name"] = text
            return apply
        found = self.violations(name("決める画面のテンプレートとトークンの組"))
        self.assertTrue(any(v["location"] == "/review/structure/after/boxes/1-1/name" for v in found), found)
        doc = copy.deepcopy(REVIEW)
        doc["review"]["structure"]["after"]["boxes"]["1-1"]["name"] = "決める画面の部品の組"
        run, page = self.render(doc)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn('lengthAdjust="spacingAndGlyphs">決める画面の部品の組<', page)

    def test_review_violations_are_caught(self):
        def review(change):
            def apply(d):
                d.clear()
                d.update(copy.deepcopy(REVIEW))
                change(d)
            return apply
        after = lambda d: d["review"]["structure"]["after"]["boxes"]
        cases = {
            "観点の答えが無い": (lambda d: d["review"]["answers"].pop("trust"), "/review/answers", "'trust' is a required property"),
            "答えの状態の語": (lambda d: d["review"]["answers"]["decide"].update(state="危ない"), "/review/answers/decide/state", "is not one of"),
            "意図に出所が無い": (lambda d: d["review"]["intent"].update(sources=[]), "/review/intent/sources", "should be non-empty"),
            "振る舞いの段が 5 つ": (lambda d: d["review"]["behavior"]["after"]["steps"].extend([d["review"]["behavior"]["after"]["steps"][0]] * 2), "/review/behavior/after/steps", "too long"),
            "強調する段が変わっていない": (lambda d: d["review"]["behavior"].update(focus=0), "/review/behavior/after/steps/0/state", "'変わった' was expected"),
            "強調する段が無い": (lambda d: d["review"]["behavior"].update(focus=3), "/review/behavior/after/steps", "too short"),
            "量が無い": (lambda d: d["review"]["behavior"].pop("amounts"), "/review/behavior", "'amounts' is a required property"),
            "見本の URL が https でない": (lambda d: d["review"]["behavior"].update(sample="file:///tmp/a.html"), "/review/behavior/sample", "does not match"),
            "強調する箱が変わっていない": (lambda d: d["review"]["structure"].update(focus="1-1"), "/review/structure/after/boxes/1-1/state", "'変わった' was expected"),
            "箱の位置が図の外": (lambda d: after(d).update({"0-3": after(d)["0-0"]}), "/review/structure/after/boxes", "is not one of"),
            "つながりの先に箱が無い": (lambda d: after(d)["0-0"].update(to=["0-2"]), "/review/structure/after", "位置 0-0 の箱が、箱の無い位置 0-2 につながっている"),
            "間の箱を横切るつながり": (lambda d: after(d).update({"0-1": {"name": "x", "state": "変わらない"}, "0-2": {"name": "y", "state": "変わらない"}}) or after(d)["0-0"].update(to=["0-2"]), "/review/structure/after", "間の 0-1 の箱を横切る"),
            "自分へのつながり": (lambda d: after(d)["0-0"].update(to=["0-0"]), "/review/structure/after/boxes/0-0/to/0", "自分の箱へのつながりは描けない"),
            "動いた証拠の合否の語": (lambda d: d["review"]["trust"]["runs"][0].update(result="OK"), "/review/trust/runs/0/result", "is not one of"),
            "確かめていない場面が無い": (lambda d: d["review"]["trust"].pop("unchecked"), "/review/trust", "'unchecked' is a required property"),
            "確かさの段の語": (lambda d: d["review"]["trust"]["reach"][0].update(level="たぶん"), "/review/trust/reach/0/level", "is not one of"),
            "要求の層が無い": (lambda d: d["review"]["decide"].pop("requirement"), "/review/decide", "'requirement' is a required property"),
            "触れるのに決定が無い": (lambda d: d["review"]["decide"]["requirement"].pop("decision"), "/review/decide/requirement", "'decision' is a required property"),
            "触れないのに前と後": (lambda d: d["review"]["decide"]["requirement"].update(state="触れない"), "/review/decide/requirement", "要求の層に触れないときは"),
            "戻し方が無い": (lambda d: d["review"]["decide"]["merge"].pop("undo"), "/review/decide/merge", "'undo' is a required property"),
            "差分の記号": (lambda d: d["review"]["code"][0]["lines"][0].update(sign="*"), "/review/code/0/lines/0/sign", "is not one of"),
            "承認の画面に残っていること": (lambda d: d.update(remaining=["a"]), "", "remaining を消す"),
            "承認の選択肢の順": (lambda d: d["items"][0]["options"].reverse() or [o.update(key=k) for o, k in zip(d["items"][0]["options"], "AB")], "/items/0/options/0/label", "'承認する' was expected"),
            "承認の選択肢が 3 つ": (lambda d: d["items"][0]["options"].append({"key": "C", "label": "待つ", "visible": "v", "cost": "c"}), "/items/0/options", "too long"),
        }
        for name, (change, location, reason) in cases.items():
            with self.subTest(name):
                found = self.violations(review(change))
                self.assertTrue(any(v["location"] == (location or "/") and reason in v["reason"] for v in found), found)
                self.assertTrue(all("もう一度実行する" in v["next_action"] for v in found), found)

    def test_diagonal_link_runs_in_the_gap_between_columns(self):
        doc = copy.deepcopy(REVIEW)
        boxes = doc["review"]["structure"]["after"]["boxes"]
        boxes["0-1"] = {"name": "x", "state": "変わらない"}
        boxes["0-0"]["to"] = ["1-1"]
        run, page = self.render(doc)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('d="M166,51 H178 V165 H187"', page)  # 0-1 の箱（x 6〜166）に入らない

    def test_broken_diagram_is_returned_as_violation_not_template_error(self):
        doc = copy.deepcopy(REVIEW)
        doc["review"]["structure"]["after"]["boxes"]["0-0"]["to"] = ["0-2"]
        run, page = self.render(doc)
        self.assertEqual(run.returncode, 1)
        self.assertIsNone(page)
        self.assertNotIn("search paths", run.stdout + run.stderr)
        self.assertIn("箱の無い位置 0-2", run.stdout + run.stderr)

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
        self.assertIn("ユーザーが `D1-A` を返したら `gh pr merge <URL> --squash --delete-branch --match-head-commit <控えたコミット>` でマージし（先頭が動いていたら描き直す）、`D1-B` なら直す点を端末でユーザーに聞き、そのままスレッドに頼みます", text)
        self.assertIn("`gh pr view <URL> --json headRefOid` で控えます", text)
        self.assertIn("決める画面は一度に 1 枚だけ開き、その 1 行を受けてから次を描きます", text)
        self.assertIn("（説明の「人の承認が要るか」が「要る」なら、「決める画面」のマージ）", text)

    def test_skill_runs_the_command_without_moving(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`uv run --directory <この Skill のフォルダ> scripts/cli.py render decision <JSON> --out <HTML>`", text)
        self.assertIn("このプラグインは MCP のサーバーを登録していないので、描くのは CLI だけで行う", text)


if __name__ == "__main__":
    unittest.main()
