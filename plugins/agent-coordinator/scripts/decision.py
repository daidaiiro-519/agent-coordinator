#!/usr/bin/env python3
"""判断待ちの事項の JSON を、スキーマで検証してから、決める画面の HTML に描く。

使い方: python3 decision.py <JSON のパス、または - で標準入力> <書き出す HTML のパス>
検証に通らなければ、HTML を書かず、違反ごとに位置と直し方を標準エラーに出して 1 で終わる。
"""
import html
import json
import pathlib
import re
import string
import sys

HERE = pathlib.Path(__file__).resolve().parent.parent / "decision"
SCHEMA = HERE / "decision.schema.json"
TEMPLATE = HERE / "decision.html"

TYPES = {"object": dict, "array": list, "string": str}


def where(path):
    out = ""
    for p in path:
        out += f"[{p}]" if isinstance(p, int) else (f".{p}" if out else p)
    return out or "最上位"


def describe(props, name):
    d = props.get(name, {}).get("description")
    return f"（{d}）" if d else ""


class Validator:
    """スキーマが使う JSON Schema のキーワードだけを確かめる。"""

    def __init__(self, schema):
        self.root = schema

    def resolve(self, s):
        while "$ref" in s:
            ref = s["$ref"]
            if not ref.startswith("#/"):
                raise ValueError(f"スキーマの $ref {ref} は、このファイルの中だけを指せます")
            s = self.root
            for part in ref[2:].split("/"):
                s = s[part]
        return s

    def errors(self, value):
        return list(self.check(self.root, value, [], {}))

    def check(self, s, v, path, props):
        s = self.resolve(s)
        loc = where(path)
        head = f"{loc}（{s['description']}）" if "description" in s else loc
        if "type" in s and not isinstance(v, TYPES[s["type"]]):
            yield f"{head}：{s['type']} で書いてください"
            return
        if "const" in s and v != s["const"]:
            yield f"{loc}：{s['const']!r} でなければなりません"
        if "enum" in s and v not in s["enum"]:
            yield f"{loc}：{v!r} は使えません。{' ・ '.join(s['enum'])} のどれかを書いてください"
        if isinstance(v, str):
            if len(v) < s.get("minLength", 0):
                yield f"{head}：空です。中身を書いてください"
            if "maxLength" in s and len(v) > s["maxLength"]:
                yield f"{loc}：{len(v)} 字あり、{s['maxLength']} 字を超えています。{s['maxLength']} 字以内に縮めてください"
            if "pattern" in s and not re.search(s["pattern"], v):
                yield f"{head}：{v!r} は形が違います。{s['pattern']} の形で書いてください"
        if isinstance(v, list):
            if len(v) < s.get("minItems", 0):
                yield f"{head}：{len(v)} 個です。{s['minItems']} 個以上書いてください"
            if "maxItems" in s and len(v) > s["maxItems"]:
                yield f"{loc}：{len(v)} 個あり、{s['maxItems']} 個を超えています。{s['maxItems']} 個以内に絞ってください"
            if "items" in s:
                for i, x in enumerate(v):
                    yield from self.check(s["items"], x, path + [i], {})
        if isinstance(v, dict):
            own = s.get("properties", {})
            names = {**props, **own}
            for name in s.get("required", []):
                if name not in v:
                    yield f"{loc}：{name} がありません。{name}{describe(names, name)}を書いてください"
            if len(v) < s.get("minProperties", 0):
                yield f"{loc}：中身がありません。{' ・ '.join(own)} のどれかを書くか、{loc} ごと消してください"
            for name, needs in s.get("dependentRequired", {}).items():
                if name in v:
                    for n in needs:
                        if n not in v:
                            yield f"{loc}：{name} があるのに {n} がありません。{n}{describe(names, n)}も書いてください"
            if s.get("additionalProperties") is False:
                for name in v:
                    if name not in own:
                        yield f"{loc}：{name} という欄はありません。{' ・ '.join(own)} だけを書いてください"
            for name, sub in own.items():
                if name in v:
                    sub = self.resolve(sub)
                    if "description" not in sub and "description" in self.resolve(props.get(name, {})):
                        sub = {**sub, "description": self.resolve(props[name])["description"]}
                    yield from self.check(sub, v[name], path + [name], {})
            if "if" in s:
                ok = not list(self.check(s["if"], v, path, names))
                branch = s.get("then" if ok else "else")
                if branch is not None:
                    yield from self.check(branch, v, path, names)
            if "not" in s and "required" in s["not"]:
                present = [n for n in s["not"]["required"] if n in v]
                if len(present) == len(s["not"]["required"]):
                    yield f"{loc}：この中身では {' ・ '.join(present)} を書けません。{s.get('description', '')}{' ・ '.join(present)} を消してください"
        elif "not" in s:
            if not list(self.check(s["not"], v, path, props)):
                yield f"{loc}：この値は使えません"


def rules(doc):
    """スキーマでは書けない、欄どうしの規則。"""
    seen = set()
    for i, item in enumerate(doc["items"]):
        loc = f"items[{i}]"
        if item["id"] in seen:
            yield f"{loc}.id：{item['id']} がほかの事項と重なっています。D1、D2 のように別の番号を振ってください"
        seen.add(item["id"])
        keys = [o["key"] for o in item["options"]]
        expected = list("ABCD"[: len(keys)])
        if keys != expected:
            yield f"{loc}.options：key が {' ・ '.join(keys)} です。A から順に {' ・ '.join(expected)} と振ってください"
        if "pick" in item and item["pick"] not in keys:
            yield f"{loc}.pick：{item['pick']} という選択肢はありません。{' ・ '.join(keys)} のどれかを書いてください"


def validate(doc):
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    found = Validator(schema).errors(doc)
    if not found:
        found = list(rules(doc))
    return found


e = html.escape


def render_item(item):
    rid = e(item["id"])
    opts = []
    for o in item["options"]:
        rec = ' <span class="rec">推奨</span>' if o["key"] == item.get("pick") else ""
        checked = " checked" if o["key"] == item.get("pick") else ""
        opts.append(
            f'<label class="opt"><input type="radio" name="{rid}" value="{e(o["key"])}"{checked}>'
            f'<span class="key">{e(o["key"])}</span><span><span class="lb">{e(o["label"])}</span>{rec}</span>'
            f'<span class="d">{e(o["visible"])} ・ 量：{e(o["cost"])}</span></label>'
        )
    ev = ""
    if "evidence" in item:
        x = item["evidence"]
        parts = []
        if "before" in x:
            parts.append(f'<div><span class="h">変える前の要求</span>{e(x["before"])}</div>')
            parts.append(f'<div><span class="h">変えた後の要求</span>{e(x["after"])}</div>')
        if "output" in x:
            parts.append(f'<div class="full"><span class="h">動いた出力</span><pre>{e(x["output"])}</pre></div>')
        ev = f'<div class="ev">{"".join(parts)}</div>'
    srcs = " ・ ".join(f"{e(s['kind'])}：{e(s['ref'])}" for s in item["sources"]) or "なし"
    return (
        f'<section class="item" data-id="{rid}"><h2><span class="id">{rid}</span>{e(item["decide"])}</h2>'
        f'<fieldset><legend class="vh">{rid} の選択肢</legend>{"".join(opts)}</fieldset>{ev}'
        f'<p class="why"><span class="h">理由</span>{e(item["reason"])}</p>'
        f'<p class="src"><span class="h">出所</span>{srcs}<br><span class="h">確かさ</span>{e(item["confidence"])}</p></section>'
    )


def render(doc):
    page = string.Template(TEMPLATE.read_text(encoding="utf-8"))
    return page.substitute(
        remaining="".join(f"<li>{e(r)}</li>" for r in doc["remaining"]),
        items="".join(render_item(i) for i in doc["items"]),
        answer=e(" ".join(f"{i['id']}-{i.get('pick', '?')}" for i in doc["items"])),
    )


def fail(lines):
    sys.stderr.write("\n".join(lines) + "\n")
    sys.exit(1)


def main(argv):
    if len(argv) != 2:
        fail(["使い方: python3 decision.py <JSON のパス、または -> <書き出す HTML のパス>"])
    src, out = argv
    try:
        text = sys.stdin.read() if src == "-" else pathlib.Path(src).read_text(encoding="utf-8")
    except OSError as err:
        fail([f"{src} を読めません（{err.strerror}）。JSON のパスを確かめてください"])
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as err:
        fail([f"JSON として読めません（{err.lineno} 行 {err.colno} 字目：{err.msg}）。その箇所を直して、もう一度実行してください"])
    found = validate(doc)
    if found:
        fail([f"判断待ちの事項が、描ける形ではありません（{len(found)} 件）。HTML は書いていません。"]
             + [f"- {m}" for m in found]
             + ["JSON を直して、もう一度実行してください。欄の意味は " + str(SCHEMA) + " の description にあります。"])
    path = pathlib.Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(doc), encoding="utf-8")
    print(f"{path} に描きました。Artifact ツールで、このファイルを公開してください。")


if __name__ == "__main__":
    main(sys.argv[1:])
