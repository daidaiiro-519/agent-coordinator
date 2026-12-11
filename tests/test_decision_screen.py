import copy
import hashlib
import json
import pathlib
import re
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
        self.assertIn("<h1>PR #33 決める画面</h1>", page)
        self.assertIn('<p class="lead">判断と PR の承認を、端末の文から推奨つきの画面へ移す。</p>', page)
        for title in ("意図", "振る舞いの前後", "構成の前後", "信じてよいか", "影響", "その他の変更", "決めること"):
            self.assertIn(f"{title}</", page)
        self.assertEqual(page.count("<svg "), 4)
        self.assertEqual(page.count('class="tm"'), 1)  # 前の端末の文
        self.assertEqual(page.count('class="hi"'), 2)  # 強調は 1 つの図に 1 か所（最初の「変わった」）
        self.assertEqual(page.count('class="dash"'), 2)  # 前に無い decision-screen と uv
        self.assertEqual(page.count('data-from="structure-after-'), 3)  # つながりは、強調せず、元と先の箱を結ぶ矢印で描く
        self.assertNotIn('class="lnh"', page)
        self.assertNotIn('<button', page.split('class="pair"')[1].split('<div class="card stack-gap">')[0])  # 縮めた決める画面は、ボタンの無い見本の絵
        self.assertIn('<span class="kind warn">負担</span>', page)
        # 変わった所ごとに、説明の直下にその差分と、範囲ごとの理由
        b1 = page.index('<span class="cid">B1</span>')
        self.assertLess(b1, page.index("コーディネーターが書くファイルに決める画面を足さないと"))
        self.assertLess(page.index("コーディネーターが書くファイルに決める画面を足さないと"), page.index('<span class="cid">B2</span>'))
        self.assertIn('<div class="l add" data-rb="', page)  # 1 列の統一差分。足した行は ＋ と地で示し、押すと範囲の理由が開く
        self.assertIn('<div class="b del" data-rb="', page)  # Markdown は描いた姿で、消した行は − と地
        self.assertIn('<tr class="add" data-rb="', page)  # 表の行のまま見せる
        self.assertIn("<ins>", page)  # 対になった行の、変わった語に下線
        self.assertNotIn("shadowrootmode", page)  # ページの中に別の画面を添えない
        self.assertNotIn('class="hunk', page)
        self.assertIn('<div class="tr-for">対象：B2</div>', page)
        self.assertLess(page.index("<h2>構成の前後</h2>"), page.index("<h2>信じてよいか</h2>"))
        self.assertLess(page.index("<h2>信じてよいか</h2>"), page.index("<h2>影響</h2>"))
        self.assertIn("plugin.json（1 か所", page)  # どの変更にも結びつかない差分
        self.assertEqual(page.count("<h3>変わった所</h3>"), 2)
        self.assertEqual(page.count('<p class="basis">根拠：'), 4)
        self.assertIn('<p><span class="sen">コーディネーターは、決めることと推奨を端末に表で書き', page)  # 長い説明は 1 文ずつの行
        self.assertIn('<h3 class="q">利用者に見える流れは、どう変わるか</h3>', page)
        self.assertIn('<h3 class="q">何が増え、何につながったか</h3>', page)
        self.assertNotIn("amber", page.split("</style>")[1])  # 色の名前を読み手に書かない
        self.assertIn(">D1 PR #33 を通すか</text>", page)  # 後の段に、このページの事項を縮めて描く
        self.assertIn(">（decision-screen）</text>", page)
        self.assertIn('<span class="d">', page)
        self.assertNotIn('class="remaining"', page)
        self.assertIn('<code id="line">D1-A</code>', page)

    def test_sections_without_change_are_not_drawn(self):
        doc = copy.deepcopy(REVIEW)
        del doc["review"]["behavior"], doc["review"]["structure"]
        run, page = self.render(doc)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("振る舞いの前後", page)
        self.assertNotIn("<svg ", page)

    def test_before_and_after_boxes_have_the_same_height(self):
        run, page = self.render(REVIEW)
        import re
        heights = re.findall(r'<rect id="behavior-(?:before|after)-s0" class="(?:tm|hi)" x="0" y="0" width="340" height="(\d+)"', page)
        self.assertEqual(len(heights), 2)
        self.assertEqual(heights[0], heights[1])

    def test_box_name_fits_the_box_or_is_refused(self):
        def name(where, text):
            def apply(d):
                d.clear()
                d.update(copy.deepcopy(REVIEW))
                d["review"]["structure"]["after"]["boxes"][where]["name"] = text
            return apply
        for where, text, limit in (("i1", "決める画面のテンプレートとトークンと描く口の組", "全角を含むなら 20 字まで、半角だけなら 40 字まで"),
                                   ("o0", "決める画面のテンプレートとトークンと描く口の組", "全角を含むなら 20 字まで、半角だけなら 40 字まで"),
                                   ("o0", "Agents Skills Builder and more and more and more", "全角を含むなら 20 字まで、半角だけなら 40 字まで")):
            found = self.violations(name(where, text))
            self.assertTrue(any(v["location"] == f"/review/structure/after/boxes/{where}/name" and limit in v["reason"] for v in found), found)

    def test_review_violations_are_caught(self):
        def review(change):
            def apply(d):
                d.clear()
                d.update(copy.deepcopy(REVIEW))
                change(d)
            return apply
        after = lambda d: d["review"]["structure"]["after"]
        cases = {
            "変更の 1 文が無い": (lambda d: d["review"].pop("summary"), "/review", "'summary' is a required property"),
            "意図が無い": (lambda d: d["review"].pop("intent"), "/review", "'intent' is a required property"),
            "意図に出所が無い": (lambda d: d["review"]["intent"].update(sources=[]), "/review/intent/sources", "should be non-empty"),
            "出所の種類": (lambda d: d["review"]["intent"]["sources"][0].update(kind="作り手の判断"), "/review/intent/sources/0/kind", "is not one of"),
            "知らない欄": (lambda d: d["review"].update(answers={}), "/review", "'answers' was unexpected"),
            "段の見た目の語": (lambda d: d["review"]["behavior"]["after"]["steps"][0].update(look="窓"), "/review/behavior/after/steps/0/look", "is not one of"),
            "決める画面の段に中身": (lambda d: d["review"]["behavior"]["after"]["steps"][0].update(lines=[{"text": "x", "as": "文"}]), "/review/behavior/after/steps/0", "中身（lines）を書かない"),
            "枠の段に中身が無い": (lambda d: d["review"]["behavior"]["after"]["steps"][1].pop("lines"), "/review/behavior/after/steps/1", "'lines' is a required property"),
            "図の問いが無い": (lambda d: d["review"]["structure"].pop("question"), "/review/structure", "'question' is a required property"),
            "文の出し方の語": (lambda d: d["review"]["behavior"]["after"]["steps"][1]["lines"][0].update(**{"as": "太字"}), "/review/behavior/after/steps/1/lines/0/as", "is not one of"),
            "段が 5 つ": (lambda d: d["review"]["behavior"]["after"]["steps"].extend([d["review"]["behavior"]["after"]["steps"][0]] * 2), "/review/behavior/after/steps", "is too long"),
            "箱の位置が無い名前": (lambda d: after(d)["boxes"].update(i3={"name": "x", "state": "変わらない"}), "/review/structure/after/boxes", "is not one of"),
            "i2 だけで i1 が無い": (lambda d: after(d)["boxes"].pop("i1") and after(d)["boxes"].update(i2={"name": "x", "state": "変わらない"}), "/review/structure/after/boxes", "'i1' is a dependency of 'i2'"),
            "つながりの端に箱が無い": (lambda d: after(d)["links"].append({"from": "i0", "to": "i2", "state": "変わった"}), "/review/structure/after", "つながりの端の位置 i2 に箱が無い"),
            "自分へのつながり": (lambda d: after(d)["links"].append({"from": "i0", "to": "i0", "state": "変わった"}), "/review/structure/after/links/3", "自分の箱へのつながりは描けない"),
            "間の箱を横切るつながり": (lambda d: after(d)["boxes"].update(i2={"name": "x", "state": "変わらない"}) or after(d)["links"].append({"from": "i0", "to": "i2", "state": "変わった"}), "/review/structure/after", "間の i1 の箱を横切る"),
            "外の箱と一番下でない箱": (lambda d: after(d)["boxes"].update(i2={"name": "x", "state": "変わらない"}), "/review/structure/after", "囲みの一番下の箱とだけつなげる"),
            "つながりの名前が長い": (lambda d: after(d)["links"][1].update(label="部品を写して使う"), "/review/structure/after/links/1/label", "is too long"),
            "影響に取り消しが無い": (lambda d: d["review"]["impact"].pop(), "/review/impact", "does not contain items"),
            "取り消しが 2 つ": (lambda d: d["review"]["impact"].insert(0, dict(d["review"]["impact"][-1])), "/review/impact", "Too many items match"),
            "影響の種類の語": (lambda d: d["review"]["impact"][0].update(kind="大事"), "/review/impact/0/kind", "is not one of"),
            "振る舞いの説明が無い": (lambda d: d["review"]["behavior"]["after"].pop("text"), "/review/behavior/after", "'text' is a required property"),
            "構成の変わった点が無い": (lambda d: d["review"]["structure"].pop("changes"), "/review/structure", "'changes' is a required property"),
            "影響に根拠が無い": (lambda d: d["review"]["impact"][0].pop("basis"), "/review/impact/0", "'basis' is a required property"),
            "根拠の種類": (lambda d: d["review"]["impact"][0]["basis"].update(kind="推測"), "/review/impact/0/basis/kind", "is not one of"),
            "信じてよいかが無い": (lambda d: d["review"].pop("trust"), "/review", "'trust' is a required property"),
            "信じてよいかの対象の書き方": (lambda d: d["review"]["trust"][0].update(**{"for": ["coordinator-local"]}), "/review/trust/0/for/0", "does not match"),
            "変わった所に差分も理由も無い": (lambda d: d["review"]["behavior"]["changes"][0].pop("diffs"), "/review/behavior/changes/0", "is not valid under any of the given schemas"),
            "差分と差分なしの両方": (lambda d: d["review"]["behavior"]["changes"][0].update(no_diff="版だけ"), "/review/behavior/changes/0", "is not valid under any of the given schemas"),
            "差分の id の書き方": (lambda d: d["review"]["behavior"]["changes"][0]["diffs"][0].update(hunk="h3"), "/review/behavior/changes/0/diffs/0/hunk", "does not match"),
            "範囲の理由に根拠が無い": (lambda d: d["review"]["behavior"]["changes"][0]["diffs"][0]["notes"][0].update(sources=[]), "/review/behavior/changes/0/diffs/0/notes/0/sources", "should be non-empty"),
            "振る舞いの変わった所が無い": (lambda d: d["review"]["behavior"].pop("changes"), "/review/behavior", "'changes' is a required property"),
            "承認の画面に残っていること": (lambda d: d.update(remaining=["a"]), "", "remaining を消す"),
            "承認の選択肢の順": (lambda d: d["items"][0]["options"].reverse() or [o.update(key=k) for o, k in zip(d["items"][0]["options"], "AB")], "/items/0/options/0/label", "'承認する' was expected"),
            "承認の選択肢が 3 つ": (lambda d: d["items"][0]["options"].append({"key": "C", "label": "待つ", "visible": "v", "cost": "c"}), "/items/0/options", "too long"),
        }
        for name, (change, location, reason) in cases.items():
            with self.subTest(name):
                found = self.violations(review(change))
                self.assertTrue(any(v["location"] == (location or "/") and reason in v["reason"] for v in found), found)
                self.assertTrue(all("もう一度実行する" in v["next_action"] for v in found), found)

    def test_changed_things_have_a_mark_besides_color(self):
        run, page = self.render(REVIEW)
        self.assertIn("◆ の付いた太い線の箱：変わった", page)
        self.assertIn("破線の空の箱：無い", page)
        self.assertEqual(page.count('<path class="am" d='), 2)  # 1 つの図に 1 か所

    def test_changed_terminal_is_outlined(self):
        doc = copy.deepcopy(REVIEW)
        doc["review"]["behavior"]["after"]["steps"][0].update(look="端末", lines=[{"text": "表を書く", "as": "文"}])
        run, page = self.render(doc)
        self.assertIn('class="tm tmh"', page)

    def test_labels_stay_inside_the_figure(self):
        doc = copy.deepcopy(REVIEW)
        after = doc["review"]["structure"]["after"]
        after["links"] = [{"from": "i1", "to": "o1", "label": "部品を読込む", "state": "変わった"}]
        doc["review"]["behavior"]["after"]["steps"][1]["lines"][0].update(**{"as": "推奨の選択肢"})
        doc["review"]["behavior"]["after"]["steps"][1]["lines"][0]["text"] = "とても長い推奨の選択肢の文がここに入る"
        run, page = self.render(doc)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('text-anchor="end">部品を読込む</text>', page)
        self.assertIn('lengthAdjust="spacingAndGlyphs">とても長い推奨の選択肢の文がここに入る</text>', page)

    def test_outer_link_label_is_refused(self):
        def change(d):
            d.clear()
            d.update(copy.deepcopy(REVIEW))
            d["review"]["structure"]["after"]["links"].append({"from": "o0", "to": "o1", "label": "呼ぶ", "state": "変わった"})
        found = self.violations(change)
        self.assertTrue(any(v["location"] == "/review/structure/after/links/3" and "囲みの外" in v["reason"] and "箱の間が狭く" in v["reason"] for v in found), found)

    def test_outer_link_to_an_inner_box_that_is_not_the_lowest_is_refused(self):
        # 囲みの外の箱と i0 を結ぶと、矢印が i1 を横切る
        def change(d):
            d.clear()
            d.update(copy.deepcopy(REVIEW))
            d["review"]["structure"]["after"]["links"].append({"from": "i0", "to": "o1", "state": "変わった"})
        found = self.violations(change)
        self.assertTrue(any(v["location"] == "/review/structure/after" and "一番下の箱" in v["reason"] for v in found), found)

    def hunks(self, diff, doc=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "doc.json"
            path.write_text(json.dumps(doc or REVIEW, ensure_ascii=False), encoding="utf-8")
            run = subprocess.run([sys.executable, str(SKILL / "scripts" / "hunks.py"), str(path)], input=diff.encode("utf-8"), capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr.decode("utf-8"))
            return json.loads(path.read_text(encoding="utf-8"))["review"]["hunks"], run.stdout.decode("utf-8")

    def check_refs(self, doc):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "doc.json"
            path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            run = subprocess.run([sys.executable, str(SKILL / "scripts" / "hunks.py"), "--check", str(path)], capture_output=True)
            return run.returncode, json.loads(run.stdout.decode("utf-8"))

    def test_hunks_script_writes_unified_lines_from_pr_diff(self):
        diff = """diff --git a/x.sql b/x.sql
--- a/x.sql
+++ b/x.sql
@@ -1,4 +1,4 @@
 a
--- 古い注記
+++ 新しい注記
 c
 d
diff --git a/old.md b/old.md
deleted file mode 100644
--- a/old.md
+++ /dev/null
@@ -1 +0,0 @@
-gone
diff --git a/logo.png b/logo.png
Binary files a/logo.png and b/logo.png differ
"""
        hunks, out = self.hunks(diff)
        self.assertEqual([h["path"] for h in hunks], ["x.sql", "old.md", "logo.png"])
        self.assertEqual(hunks[0]["lines"][1:3], [{"sign": "-", "n": 2, "text": "-- 古い注記", "range": hunks[0]["lines"][1]["range"]}, {"sign": "+", "n": 2, "text": "++ 新しい注記", "range": hunks[0]["lines"][1]["range"]}])
        self.assertRegex(hunks[0]["lines"][1]["range"], r"^r[0-9a-f]{6}$")  # 範囲の id は、ファイルと最初の変わった行から作る
        self.assertNotIn("range", hunks[0]["lines"][0])
        self.assertEqual(hunks[0]["lines"][4], {"sign": " ", "n": 4, "text": "d"})
        self.assertEqual(hunks[1]["lines"], [{"sign": "-", "n": 1, "text": "gone", "range": hunks[1]["lines"][0]["range"], "block": "text", "cells": [[{"text": "gone"}]]}])
        self.assertEqual(hunks[1]["view"], "markdown")
        self.assertNotIn("view", hunks[0])
        self.assertEqual(hunks[2]["lines"], [])
        self.assertIn("バイナリ", hunks[2]["note"])
        self.assertIn(f"{hunks[0]['id']}\tx.sql:2\t5 行", out)
        # 前に差分が増えても、同じ所は同じ id
        again, _ = self.hunks("diff --git a/a.md b/a.md\n--- a/a.md\n+++ b/a.md\n@@ -1 +1 @@\n-p\n+q\n" + diff)
        self.assertEqual(again[1]["id"], hunks[0]["id"])
        # 同じひと続きの中で、上に変わった行が増えても、前からある範囲の id は変わらない
        moved, _ = self.hunks(diff.replace(" a\n--- 古い注記", "-z\n+y\n a\n--- 古い注記").replace("@@ -1,4 +1,4 @@", "@@ -1,5 +1,5 @@"))
        self.assertEqual(moved[0]["lines"][3]["range"], hunks[0]["lines"][1]["range"])
        # 同じ行で始まる範囲が 2 つあっても、上に同じ形の変更が増えて id が入れ替わらない
        twin = "diff --git a/w.md b/w.md\n--- a/w.md\n+++ b/w.md\n@@ -1,3 +1,7 @@\n a\n+\n+P\n b\n+\n+Q\n c\n"
        more = twin.replace("@@ -1,3 +1,7 @@\n a\n", "@@ -1,3 +1,9 @@\n+\n+O\n a\n")
        old, new = self.hunks(twin)[0][0]["lines"], self.hunks(more)[0][0]["lines"]
        self.assertEqual([old[1]["range"], old[4]["range"]], [new[4]["range"], new[7]["range"]])

    def test_markdown_lines_are_drawn_with_changed_words_marked(self):
        diff = """diff --git a/s.md b/s.md
--- a/s.md
+++ b/s.md
@@ -1,3 +1,4 @@
 ## 手順
-| 5 | 取り込む | `thread.py list` で見る |
+| 5 | 取り込む | `thread.py list` で見て、確かめる |
+- 新しい箇条
"""
        hunks, _ = self.hunks(diff)
        lines = hunks[0]["lines"]
        self.assertEqual((lines[0]["block"], lines[0]["level"]), ("heading", 2))
        self.assertEqual(lines[2]["block"], "row")
        self.assertEqual(lines[2]["cells"][2], [{"text": " "}, {"text": "thread.py list", "code": True}, {"text": " で見"}, {"text": "て、確かめ", "mark": True}, {"text": "る "}])
        self.assertEqual(lines[1]["cells"][2][-1], {"text": " で見る "})  # 消した側には、変わった語が無い（足しただけ）
        # 逃がした縦線は区切りにしない。コードの囲みは、前と後で別に数える
        more = self.hunks("diff --git a/t.md b/t.md\n--- a/t.md\n+++ b/t.md\n@@ -1,4 +1,4 @@\n | a | `x \\| y` |\n-```js\n+```python\n code\n ```\n")[0][0]["lines"]
        self.assertEqual(len(more[0]["cells"]), 2)
        self.assertEqual(more[0]["cells"][1][1], {"text": "x | y", "code": True})
        self.assertEqual(more[3]["block"], "code")
        self.assertEqual(lines[3], {"sign": "+", "n": 3, "text": "- 新しい箇条", "range": lines[1]["range"], "block": "item", "level": 0, "cells": [[{"text": "新しい箇条"}]]})  # 対の無い行は、行の印だけ

    def test_markdown_markup_only_changes_are_shown_as_written(self):
        # 見出しの # ・ 箇条の番号 ・ 表の区切りだけが変わった行は、描くと見えなくなるので、書いたままの行で見せる
        diff = "diff --git a/m.md b/m.md\n--- a/m.md\n+++ b/m.md\n@@ -1,3 +1,3 @@\n-## X\n-3. step\n-|---|\n+### X\n+4. step\n+|:--|\n"
        lines = self.hunks(diff)[0][0]["lines"]
        self.assertEqual([x["block"] for x in lines], ["raw"] * 6)
        self.assertEqual(lines[4]["cells"][0], [{"text": "4", "mark": True}, {"text": ". step"}])
        # 足しただけの表は、区切りの行を描かずに 1 つの表のまま
        table = self.hunks("diff --git a/t.md b/t.md\n--- a/t.md\n+++ b/t.md\n@@ -0,0 +1,3 @@\n+| a | b |\n+|---|---|\n+| 1 | 2 |\n")[0][0]["lines"]
        self.assertEqual([x["block"] for x in table], ["row", "separator", "row"])
        # コードの囲みの途中から始まるかもしれない差分は、統一差分で見せる
        mid = self.hunks("diff --git a/n.md b/n.md\n--- a/n.md\n+++ b/n.md\n@@ -1,2 +1,3 @@\n # install\n ```\n+text\n")[0][0]
        self.assertNotIn("view", mid)

    def test_each_changed_range_opens_its_reason(self):
        run, page = self.render(REVIEW)
        # 範囲の最初の行の印は、符号と番号の付いたボタン。押すと、範囲の直下の入れ物に理由 ・ 意図 ・ 根拠が開く
        self.assertIn('<button type="button" class="rb" aria-expanded="false" aria-controls="n-B1-1-', page)
        self.assertIn('aria-label="変更 ① の理由を開く">−①</button>', page)
        self.assertIn('<div class="np" id="n-B1-1-', page)
        self.assertIn("<dt>理由</dt><dd>コーディネーターが書くファイルに決める画面を足さないと", page)
        self.assertIn("<dt>根拠</dt><dd><span class=\"src\">承認済みの決定：D3 決める画面を描いて開く</span>", page)
        # JS が動かないときに読む、番号つきの一覧
        self.assertIn('<ol class="notes"><li><span class="num">①</span><dl class="nt">', page)
        # 理由を書かなかった範囲は、その所に「理由なし」
        doc = copy.deepcopy(REVIEW)
        doc["review"]["behavior"]["changes"][1]["diffs"][0].pop("notes")
        run, page = self.render(doc)
        self.assertIn('<p class="nt none">理由なし', page)

    def test_note_for_a_range_that_is_not_shown_is_refused_by_check(self):
        # 空の行だけの範囲は、Markdown の画面に出ないので、理由を書けない
        md = {"id": "h0000aa", "path": "a.md", "view": "markdown", "lines": [{"sign": " ", "n": 1, "text": "x", "block": "text", "cells": [[{"text": "x"}]]}, {"sign": "+", "n": 2, "text": "", "range": "r0000aa", "block": "blank", "cells": []}]}
        blank = copy.deepcopy(REVIEW)
        blank["review"]["hunks"].append(md)
        blank["review"]["behavior"]["changes"][0]["diffs"].append({"hunk": "h0000aa", "notes": [{"range": "r0000aa", "reason": "r", "intent": "i", "sources": [{"kind": "実測", "ref": "x"}]}]})
        code, out = self.check_refs(blank)
        self.assertTrue(any(v["location"].endswith("/notes/0/range") and "r0000aa" in v["reason"] for v in out["violations"]), out)
        doc = copy.deepcopy(REVIEW)
        doc["review"]["behavior"]["changes"][0]["diffs"][0]["notes"][0]["range"] = "r000000"
        code, out = self.check_refs(doc)
        self.assertEqual(code, 1)
        self.assertTrue(any(v["location"] == "/review/behavior/changes/0/diffs/0/notes/0/range" and "見せる行の中に無い" in v["reason"] for v in out["violations"]), out)

    def test_hunks_check_returns_broken_references_as_violations(self):
        code, result = self.check_refs(REVIEW)
        self.assertEqual((code, result["ok"]), (0, True), result)
        doc = copy.deepcopy(REVIEW)
        r = doc["review"]
        r["behavior"]["changes"][0]["diffs"][0]["hunk"] = "h000000"
        r["behavior"]["changes"][1]["diffs"][0]["lines"] = [5, 2]
        r["structure"]["changes"][0]["id"] = "B1"
        r["trust"][0]["for"] = ["S9"]
        r.pop("other")
        code, result = self.check_refs(doc)
        self.assertEqual(code, 1)
        reasons = {v["location"]: v["reason"] for v in result["violations"]}
        self.assertIn("差分 h000000 が review.hunks に無い", reasons["/review/behavior/changes/0/diffs/0/hunk"])
        self.assertIn("行の範囲 [5, 2]", reasons["/review/behavior/changes/1/diffs/0/lines"])
        self.assertIn("B1 が /review/behavior/changes/0 と重なっている", reasons["/review/structure/changes/0/id"])
        self.assertIn("対象 S9 の変わった所が無い", reasons["/review/trust/0/for/0"])
        self.assertIn("その他の変更の理由（other）が無い", reasons["/review"])
        self.assertTrue(all("hunks.py --check" in v["next_action"] for v in result["violations"]))

    def test_change_with_unknown_hunk_says_what_to_do(self):
        doc = copy.deepcopy(REVIEW)
        doc["review"]["behavior"]["changes"][0]["diffs"][0]["hunk"] = "h999999"
        run, page = self.render(doc)
        self.assertIn("差分 h999999 の行が review.hunks にありません。scripts/hunks.py --check で確かめてください", page)

    @unittest.skipUnless(shutil.which("uv"), "uv が無い")
    def test_page_has_no_broken_layout_at_any_width(self):
        # 幅 320〜1920 ・ ライト ・ ダークで、はみ出し ・ 切れ ・ 折り返されない文字 ・ 重なり ・ SVG の文字のはみ出しを測る
        with tempfile.TemporaryDirectory() as tmp:
            for name, doc in (("review", REVIEW), ("decision", SAMPLE)):
                page = pathlib.Path(tmp) / f"{name}.html"
                run = subprocess.run(["uv", "run", "--quiet", "--directory", str(SKILL), "scripts/cli.py", "render", "decision", str(write(tmp, doc, f"{name}.json")), "--out", str(page)], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                measured = subprocess.run(["uv", "run", "--quiet", "--with", "playwright", "python", str(ROOT / "tests" / "measure_layout.py"), str(page)], capture_output=True, text=True)
                if "Executable doesn't exist" in measured.stderr:
                    self.skipTest("Chromium が入っていない（uv run --with playwright playwright install chromium）")
                self.assertEqual(measured.returncode, 0, measured.stdout + measured.stderr)

    def test_broken_diagram_is_returned_as_violation_not_template_error(self):
        doc = copy.deepcopy(REVIEW)
        doc["review"]["structure"]["after"]["links"].append({"from": "i0", "to": "i2", "state": "変わった"})
        run, page = self.render(doc)
        self.assertEqual(run.returncode, 1)
        self.assertIsNone(page)
        self.assertNotIn("search paths", run.stdout + run.stderr)
        self.assertIn("つながりの端の位置 i2 に箱が無い", run.stdout + run.stderr)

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
        self.assertIn("その手順で決める画面を描いて開き、返った 1 行で進めます（承認の画面でのマージも、その手順で行います）", text)
        self.assertIn("（説明の「人の承認が要るか」が「要る」なら、「決める画面」のマージ）", text)

    def test_skill_merges_only_the_approved_head(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`gh pr view <URL> --json headRefOid` で先頭のコミットを控える", text)
        self.assertIn("`D1-A` なら `gh pr merge <URL> --squash --delete-branch --match-head-commit <控えたコミット>` でマージする（先頭が動いて失敗したら描き直す）", text)
        self.assertIn("`D1-B` なら直す点を端末でユーザーに聞き、そのままスレッドに頼む", text)
        self.assertIn("決める画面は一度に 1 枚だけ開き、その 1 行を受けてから次を描く", text)
        self.assertIn("セッションの scratchpad に、事項の組ごとに同じ名前で書く", text)

    def test_skill_runs_the_command_without_moving(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`uv run --directory <この Skill のフォルダ> scripts/cli.py render decision <JSON> --out <HTML>`", text)
        self.assertIn("このプラグインは MCP のサーバーを登録していないので、描くのは CLI だけで行う", text)


if __name__ == "__main__":
    unittest.main()
