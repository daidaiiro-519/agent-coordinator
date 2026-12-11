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


if __name__ == "__main__":
    unittest.main()
