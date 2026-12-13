#!/usr/bin/env python3
"""承認画面の Builder。JSON をスキーマで検証し、1 枚の HTML にする（標準ライブラリだけ）。

使い方: python3 render.py 入力.json [-o 出力.html]
足りない必須項目や、空の主張があれば、描く前に断る（終了コード 2、理由を 1 行ずつ標準エラーへ）。
"""
import argparse
import html
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
FONTS = "https://fonts.googleapis.com/css2?family=Noto+Sans+JP:wght@400;500;700&family=IBM+Plex+Mono:wght@400;500&display=swap"
TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool}


def validate(value, schema, root, path="$"):
    """JSON Schema の、このスキーマで使う部分（$ref・allOf・type・enum・required・properties・
    additionalProperties・items・minItems・minimum・maximum・pattern）だけを検べる。"""
    if "$ref" in schema:
        node = root
        for key in schema["$ref"][2:].split("/"):
            node = node[key]
        yield from validate(value, node, root, path)
    for sub in schema.get("allOf", []):
        yield from validate(value, sub, root, path)
    kind = schema.get("type")
    if kind:
        ok = isinstance(value, TYPES[kind]) and not (kind in ("integer", "number") and isinstance(value, bool))
        if not ok:
            yield f"{path}: {kind} であるべき"
            return
    if "enum" in schema and value not in schema["enum"]:
        yield f"{path}: {schema['enum']} のどれかであるべき（{value!r}）"
    if isinstance(value, str) and "pattern" in schema and not re.search(schema["pattern"], value):
        yield f"{path}: 空、または形が違う"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            yield f"{path}: {schema['minimum']} 以上であるべき"
        if "maximum" in schema and value > schema["maximum"]:
            yield f"{path}: {schema['maximum']} 以下であるべき"
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                yield f"{path}.{key}: 必須の項目が無い"
        props = schema.get("properties", {})
        for key, item in value.items():
            if key in props:
                yield from validate(item, props[key], root, f"{path}.{key}")
            elif schema.get("additionalProperties") is False:
                yield f"{path}.{key}: 決められていない項目"
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            yield f"{path}: {schema['minItems']} 個以上であるべき"
        if "items" in schema:
            for i, item in enumerate(value):
                yield from validate(item, schema["items"], root, f"{path}[{i}]")


def diagrams(data):
    for name in ("visible_change", "behavior", "structure", "risks", "verification"):
        d = data.get(name, {}).get("diagram") if isinstance(data.get(name), dict) else None
        if d:
            yield name, d


def check(data):
    schema = json.loads((HERE / "schema.json").read_text(encoding="utf-8"))
    errors = list(validate(data, schema, schema))
    if errors:
        return errors
    seen = {}
    for name, d in diagrams(data):
        svg = d["svg"]
        if re.search(r"<script|\son\w+\s*=|javascript:", svg, re.I):
            errors.append(f"$.{name}.diagram.svg: script・イベント属性・javascript: は使えない")
        if "viewBox" not in svg:
            errors.append(f"$.{name}.diagram.svg: viewBox が要る")
        for i in re.findall(r'\sid="([^"]+)"', svg):
            if i in seen:
                errors.append(f"$.{name}.diagram.svg: id「{i}」が {seen[i]} の図と重なる（図ごとに変える）")
            seen[i] = name
    return errors


def esc(text):
    """文を escape し、`…` を等幅にする。"""
    return re.sub(r"`([^`]+)`", r'<span class="mono">\1</span>', html.escape(text, quote=True))


def bars(n):
    return '<span class="ladder">' + "".join('<i class="on"></i>' if i < n else "<i></i>" for i in range(5)) + "</span>"


def ladder(n):
    return f"{bars(n)}{n}"


def ul(items, extra=""):
    return f"<ul{extra}>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>"


def fig(d):
    if not d:
        return ""
    return (f'<figure class="fig" role="img" aria-label="{html.escape(d["alt"], quote=True)}">{d["svg"].strip()}'
            f'<figcaption class="muted small">{esc(d["claim"])}</figcaption></figure>')


def section(label, body):
    return f'<section aria-label="{label}">\n  <h2>{label}</h2>\n  {body}\n</section>'


def render(data):
    pr, rec = data["pr"], data["recommendation"]
    meta = [f"<span>状態：{esc(pr['status'])}</span>"]
    if "files" in pr:
        meta.append(f"<span>{pr['files']} ファイル　<span class=\"mono\">+{pr.get('added', 0)} −{pr.get('removed', 0)}</span></span>")
    pill = {"指摘なし": "p-ok", "指摘あり": "p-warn", "なし": "p-mu"}[pr["review"]]
    meta.append(f'<span>自動レビュー：<span class="pill {pill}">{pr["review"]}</span></span>')
    meta.append(f'<a href="{html.escape(pr["url"], quote=True)}">PR を開く</a>')
    note = f'\n  <p class="muted small">{esc(pr["note"])}</p>' if "note" in pr else ""
    head = (f'<header class="card">\n  <h1>PR #{pr["number"]} {esc(pr["title"])}</h1>{note}\n  <div class="meta">{"".join(meta)}</div>\n'
            f'  <div class="reco">\n    <b>推奨：{esc(rec["verdict"])}</b>\n    {ul(rec["reasons"])}\n  </div>\n</header>')

    vc = data["visible_change"]
    s_vc = section("利用者に見える変化", f'<p>{esc(vc["summary"])}</p>\n  {fig(vc.get("diagram"))}')

    bh = data["behavior"]
    rows = "".join(f'<tr><td>{esc(r["scene"])}</td><td>{esc(r["before"])}</td><td>{esc(r["after"])}</td><td>{ladder(r["certainty"])}</td></tr>' for r in bh["rows"])
    s_bh = section("振る舞いの変化",
        '<p class="muted small">確かさの段階：' + bars(5).replace('class="ladder"', 'class="ladder" aria-hidden="true"') +
        '5 = 動く実物で再現、4 = 実際のコードを実行、3 = 失敗が届かないと示した、2 = 行を指した、1 = 言っただけ</p>\n  '
        f'<div class="tw"><table>\n    <thead><tr><th>場面</th><th>前</th><th>後</th><th>確かさ</th></tr></thead>\n    <tbody>{rows}</tbody>\n  </table></div>\n  {fig(bh.get("diagram"))}')

    st = data["structure"]
    s_st = section("構造の変化",
        f'<p>{esc(st["summary"])}</p>\n  {fig(st.get("diagram"))}\n  <div class="two">\n'
        f'    <div class="box"><h3>変わった</h3>{ul(st["changed"])}</div>\n'
        f'    <div class="box"><h3>変わらない</h3>{ul(st["unchanged"])}</div>\n  </div>')

    rk = data["risks"]
    levels = {"低い": "p-mu", "中": "p-warn", "高い": "p-bad"}
    states = {"確認済み": "p-ok", "未確認": "p-warn", "問題あり": "p-bad"}
    rrows = ""
    for r in rk["items"]:
        p, c = r["probability"], r["check"]
        rrows += (f'<tr><td>{esc(r["what"])}</td><td><span class="pill {levels[p["level"]]}">{p["level"]}</span>'
                  f'{" " + esc(p["note"]) if "note" in p else ""}</td><td>{esc(r["cost"])}</td>'
                  f'<td><span class="pill {states[c["status"]]}">{esc(c.get("text", c["status"]))}</span></td></tr>')
    table = (f'<div class="tw"><table>\n    <thead><tr><th>何が起きうるか</th><th>確率</th><th>起きたときの費用</th><th>確かめ</th></tr></thead>\n    <tbody>{rrows}</tbody>\n  </table></div>'
             if rk["items"] else '<p class="muted">見つかっている危うさは、ない。</p>')
    ok = ('<p class="muted small" style="margin-top:10px"><b>確かめて、問題なかった物：</b>' + "／".join(esc(i) for i in rk["ok_checked"]) + "</p>"
          if rk["ok_checked"] else "")
    s_rk = section("危うさ", f'{fig(rk.get("diagram"))}\n  {table}\n  {ok}')

    vf = data["verification"]
    unchecked = ul(vf["unchecked"]) if vf["unchecked"] else '<p class="muted small">なし</p>'
    s_vf = section("確かめた物と、確かめていない物",
        f'{fig(vf.get("diagram"))}\n  <div class="two">\n    <div class="box"><h3><span class="pill p-ok">確かめた</span></h3>{ul(vf["checked"])}</div>\n'
        f'    <div class="box"><h3><span class="pill p-warn">確かめていない</span></h3>{unchecked}</div>\n  </div>')

    ev = ""
    for e in data["evidence"]:
        label = f'<a href="{html.escape(e["url"], quote=True)}">{esc(e["label"])}</a>' if "url" in e else esc(e["label"])
        ev += f"<li>{label}：{esc(e['note'])}</li>"
    s_ev = section("証拠", f'<ul style="margin:0;padding-left:1.2em">{ev}</ul>')

    footer = "<footer>この画面の決め方：上から、「承認するか決めるのに要る物」を並べる。決めるのは、あなた。返事は、コーディネーターへの返信で返す。</footer>"
    desc = html.escape(f"PR #{pr['number']} {pr['title']}：{rec['verdict']}。承認を決めるための画面。推奨、利用者に見える変化、振る舞い、構造、危うさ、確かめ、証拠を上から順に並べる。", quote=True)
    css = (HERE / "tokens.css").read_text(encoding="utf-8")
    title = html.escape(f"承認画面 PR {pr['number']}")
    return (f'<title>{title}</title>\n<meta name="claude:search" content="{desc}">\n<meta name="claude:viewport-fit-sides" content="cover">\n'
            f'<link rel="stylesheet" href="{FONTS}">\n<style>\n{css}</style>\n<main>\n\n' + "\n\n".join([head, s_vc, s_bh, s_st, s_rk, s_vf, s_ev]) + f"\n\n{footer}\n</main>\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("input")
    ap.add_argument("-o", "--output", default="approval.html")
    args = ap.parse_args(argv)
    try:
        data = json.loads(pathlib.Path(args.input).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"入力を読めない：{e}", file=sys.stderr)
        return 2
    errors = check(data)
    if errors:
        print("描かずに断る。直すところ：", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        return 2
    pathlib.Path(args.output).write_text(render(data), encoding="utf-8")
    print(args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
