import copy
import json
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugins/agent-coordinator/skills/approval-screen"
SAMPLE = ROOT / "tests/fixtures/approval-sample-v2.html"

SECTIONS = ["利用者に見える変化", "振る舞いの変化", "構造の変化", "危うさ", "確かめた物と、確かめていない物", "証拠"]


def cli(*args):
    return subprocess.run(["uv", "run", "scripts/cli.py", *args], cwd=SKILL, capture_output=True, text=True, encoding="utf-8", errors="replace")


def run(command, data, tmp):
    """入力を一時ファイルに書き、Skill 自身の口（scripts/cli.py）で check か render を動かす。"""
    src = pathlib.Path(tmp, "in.json")
    src.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    extra = ["--out", str(pathlib.Path(tmp, "out.html"))] if command == "render" else []
    done = cli(command, "approval-screen", str(src), *extra)
    return json.loads(done.stdout), done.returncode


def check(data):
    with tempfile.TemporaryDirectory() as tmp:
        return run("check", data, tmp)[0]["violations"]


def render(data):
    with tempfile.TemporaryDirectory() as tmp:
        result, code = run("render", data, tmp)
        assert code == 0, result
        return pathlib.Path(tmp, "out.html").read_text(encoding="utf-8")


def pr53():
    return json.loads((SKILL / "example/pr53.json").read_text(encoding="utf-8"))


def headings(text):
    return re.findall(r"<h[123][^>]*>(.*?)</h[123]>|<th>(.*?)</th>", text)


class RefuseTest(unittest.TestCase):
    def test_example_is_valid(self):
        self.assertEqual(check(pr53()), [])

    def test_missing_required_field_is_refused(self):
        for path in (("pr", "url"), ("recommendation",), ("behavior", "rows"), ("risks", "ok_checked"),
                     ("verification", "unchecked"), ("evidence",), ("structure", "unchanged")):
            data = pr53()
            node = data
            for key in path[:-1]:
                node = node[key]
            del node[path[-1]]
            violations = check(data)
            self.assertTrue(violations, path)

    def test_bad_value_is_refused(self):
        data = pr53()
        data["behavior"]["rows"][0]["certainty"] = 6
        data["pr"]["review"] = "たぶん良い"
        data["foo"] = 1
        self.assertEqual(len(check(data)), 3)

    def test_empty_diagram_claim_is_refused(self):
        for claim in ("", "  \n"):
            data = pr53()
            data["visible_change"]["diagrams"][0]["claim"] = claim
            self.assertTrue(any("claim" in str(v["location"]) for v in check(data)), claim)

    def test_diagram_needs_all_three_parts(self):
        for key in ("claim", "svg", "alt"):
            data = pr53()
            del data["structure"]["diagrams"][0][key]
            self.assertTrue(any(key in str(v) for v in check(data)), key)

    def test_unsafe_svg_is_refused(self):
        for svg in ('<svg viewBox="0 0 1 1"><script>x()</script></svg>', '<svg viewBox="0 0 1 1" onload="x()"></svg>', "<svg><rect/></svg>"):
            data = pr53()
            data["risks"]["diagrams"][0]["svg"] = svg
            self.assertTrue(check(data), svg)

    def test_diagram_is_optional_in_every_section(self):
        data = pr53()
        for name in ("visible_change", "behavior", "structure", "risks"):
            del data[name]["diagrams"]
        self.assertEqual(check(data), [])
        out = render(data)
        self.assertNotIn("<svg", out)
        self.assertEqual(re.findall(r"<h2>(.*?)</h2>", out), SECTIONS)

    def test_a_section_takes_several_diagrams(self):
        data = pr53()
        data["structure"]["diagrams"].append(copy.deepcopy(data["structure"]["diagrams"][0]))
        self.assertEqual(check(data), [])
        self.assertEqual(render(data).count("<svg"), render(pr53()).count("<svg") + 1)

    def test_render_refuses_without_writing(self):
        with tempfile.TemporaryDirectory() as d:
            data = pr53()
            del data["pr"]["title"]
            result, code = run("render", data, d)
            self.assertEqual(code, 1)
            self.assertFalse(result["ok"])
            self.assertFalse(pathlib.Path(d, "out.html").exists())


class RenderTest(unittest.TestCase):
    def test_sections_appear_in_order(self):
        out = render(pr53())
        self.assertEqual(re.findall(r"<h2>(.*?)</h2>", out), SECTIONS)
        self.assertEqual(re.findall(r'<section aria-label="(.*?)"', out), SECTIONS)
        self.assertLess(out.index('class="reco"'), out.index(f"<h2>{SECTIONS[0]}</h2>"))

    def test_pr53_has_same_structure_as_sample(self):
        out = render(pr53())
        sample = SAMPLE.read_text(encoding="utf-8")
        self.assertEqual(headings(out), headings(sample))
        self.assertEqual(len(re.findall(r"<svg", out)), len(re.findall(r"<svg", sample)))
        self.assertEqual(len(re.findall(r"<tr>", out)), len(re.findall(r"<tr>", sample)))
        self.assertEqual(len(re.findall(r'class="pill', out)), len(re.findall(r'class="pill', sample)))

    def test_text_is_escaped_and_code_is_marked(self):
        data = pr53()
        data["recommendation"]["verdict"] = "<b>x</b> `a<b`"
        out = render(data)
        self.assertNotIn("<b>x</b>", out)
        self.assertIn('<span class="mono">a&lt;b</span>', out)

    def test_page_has_dark_theme_and_state_colors(self):
        out = render(pr53())
        for token in ("prefers-color-scheme:dark", '[data-theme="dark"]', "--ok:", "--warn:", "--bad:"):
            self.assertIn(token, out)

    def test_cli_runs_with_the_skills_own_interface(self):
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d, "o.html")
            done = cli("render", "approval-screen", str(SKILL / "example/pr53.json"), "--out", str(out))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue(out.read_text(encoding="utf-8").lstrip().startswith("<title>"))


if __name__ == "__main__":
    unittest.main()
