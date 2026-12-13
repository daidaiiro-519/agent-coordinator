import copy
import importlib.util
import io
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugins/agent-coordinator/skills/approval-screen"
SAMPLE = ROOT / "tests/fixtures/approval-sample-v2.html"
spec = importlib.util.spec_from_file_location("approval_render", SKILL / "render.py")
render = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render)

SECTIONS = ["利用者に見える変化", "振る舞いの変化", "構造の変化", "危うさ", "確かめた物と、確かめていない物", "証拠"]


def pr53():
    return json.loads((SKILL / "example/pr53.json").read_text(encoding="utf-8"))


def headings(text):
    return re.findall(r"<h[123][^>]*>(.*?)</h[123]>|<th>(.*?)</th>", text)


class RefuseTest(unittest.TestCase):
    def test_example_is_valid(self):
        self.assertEqual(render.check(pr53()), [])

    def test_missing_required_field_is_refused(self):
        for path in (("pr", "url"), ("recommendation",), ("behavior", "rows"), ("risks", "ok_checked"),
                     ("verification", "unchecked"), ("evidence",), ("structure", "unchanged")):
            data = pr53()
            node = data
            for key in path[:-1]:
                node = node[key]
            del node[path[-1]]
            errors = render.check(data)
            self.assertTrue(errors and any("必須" in e for e in errors), path)

    def test_bad_value_is_refused(self):
        data = pr53()
        data["behavior"]["rows"][0]["certainty"] = 6
        data["pr"]["review"] = "たぶん良い"
        data["foo"] = 1
        self.assertEqual(len(render.check(data)), 3)

    def test_empty_diagram_claim_is_refused(self):
        for claim in ("", "  \n"):
            data = pr53()
            data["visible_change"]["diagram"]["claim"] = claim
            errors = render.check(data)
            self.assertTrue(any("visible_change.diagram.claim" in e for e in errors), claim)

    def test_diagram_needs_all_three_parts(self):
        for key in ("claim", "svg", "alt"):
            data = pr53()
            del data["structure"]["diagram"][key]
            self.assertTrue(any(key in e for e in render.check(data)), key)

    def test_unsafe_or_duplicate_svg_is_refused(self):
        data = pr53()
        data["risks"]["diagram"]["svg"] = '<svg viewBox="0 0 1 1"><script>x()</script></svg>'
        self.assertTrue(render.check(data))
        data = pr53()
        data["risks"]["diagram"]["svg"] = data["visible_change"]["diagram"]["svg"]
        self.assertTrue(any("重なる" in e for e in render.check(data)))

    def test_diagram_is_optional_in_every_section(self):
        data = pr53()
        for name in ("visible_change", "behavior", "structure", "risks"):
            del data[name]["diagram"]
        self.assertEqual(render.check(data), [])
        out = render.render(data)
        self.assertNotIn("<svg", out)
        self.assertEqual(re.findall(r"<h2>(.*?)</h2>", out), SECTIONS)

    def test_cli_refuses_without_writing(self):
        with tempfile.TemporaryDirectory() as d:
            data = pr53()
            del data["pr"]["title"]
            src, out = pathlib.Path(d, "in.json"), pathlib.Path(d, "out.html")
            src.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(render.main([str(src), "-o", str(out)]), 2)
            self.assertIn("pr.title", err.getvalue())
            self.assertFalse(out.exists())


class RenderTest(unittest.TestCase):
    def test_sections_appear_in_order(self):
        out = render.render(pr53())
        self.assertEqual(re.findall(r"<h2>(.*?)</h2>", out), SECTIONS)
        self.assertEqual(re.findall(r'<section aria-label="(.*?)"', out), SECTIONS)
        self.assertLess(out.index('class="reco"'), out.index(f"<h2>{SECTIONS[0]}</h2>"))

    def test_pr53_has_same_structure_as_sample(self):
        out = render.render(pr53())
        sample = SAMPLE.read_text(encoding="utf-8")
        self.assertEqual(headings(out), headings(sample))
        self.assertEqual(len(re.findall(r"<svg", out)), len(re.findall(r"<svg", sample)))
        self.assertEqual(len(re.findall(r"<tr>", out)), len(re.findall(r"<tr>", sample)))
        self.assertEqual(len(re.findall(r'class="pill', out)), len(re.findall(r'class="pill', sample)))
        css = lambda t: re.sub(r"/\*.*?\*/|\.sample\{[^\n]*", "", re.search(r"<style>(.*?)</style>", t, re.S).group(1)).strip()
        self.assertEqual(re.sub(r"\s+", "", css(out)), re.sub(r"\s+", "", css(sample)))

    def test_text_is_escaped_and_code_is_marked(self):
        data = pr53()
        data["recommendation"]["verdict"] = "<b>x</b> `a<b`"
        out = render.render(data)
        self.assertNotIn("<b>x</b>", out)
        self.assertIn('<span class="mono">a&lt;b</span>', out)

    def test_tokens_have_dark_theme_and_state_colors(self):
        css = (SKILL / "tokens.css").read_text(encoding="utf-8")
        for token in ("prefers-color-scheme:dark", '[data-theme="dark"]', "--ok:", "--warn:", "--bad:"):
            self.assertIn(token, css)

    def test_cli_runs_with_plain_python(self):
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d, "o.html")
            done = subprocess.run([sys.executable, "-I", str(SKILL / "render.py"), str(SKILL / "example/pr53.json"), "-o", str(out)],
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue(out.read_text(encoding="utf-8").startswith("<title>"))


if __name__ == "__main__":
    unittest.main()
