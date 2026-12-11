"""Design Tokens Format Module のトークンのファイルを、テンプレートに渡す木（各トークンに css を足す）にする。標準ライブラリだけ。"""
import json
import re

_WEIGHTS = {"thin": 100, "hairline": 100, "extra-light": 200, "ultra-light": 200, "light": 300, "normal": 400,
            "regular": 400, "book": 400, "medium": 500, "semi-bold": 600, "demi-bold": 600, "bold": 700,
            "extra-bold": 800, "ultra-bold": 800, "black": 900, "heavy": 900, "extra-black": 950, "ultra-black": 950}
_FUNCTIONS = {"hsl", "hwb", "lab", "lch", "oklab", "oklch"}
_ALIAS = re.compile(r"^\{([^{}]+)\}$")


def _text(value):
    return value if isinstance(value, str) else json.dumps(value)


def css_of(kind, value):
    if kind in ("dimension", "duration"):
        return f"{_text(value['value'])}{value['unit']}"
    if kind == "color":
        alpha = value.get("alpha", 1)
        if alpha == 1 and "hex" in value:
            return value["hex"]
        body = " ".join(_text(c) for c in value["components"]) + ("" if alpha == 1 else f" / {_text(alpha)}")
        space = value["colorSpace"]
        return f"{space}({body})" if space in _FUNCTIONS else f"color({space} {body})"
    if kind == "fontFamily":
        names = value if isinstance(value, list) else [value]
        return ", ".join('"' + n.replace('"', '\\"') + '"' if (" " in n or "\t" in n) else n for n in names)
    if kind == "fontWeight":
        return str(_WEIGHTS.get(value, "")) if isinstance(value, str) else _text(value)
    if kind == "cubicBezier":
        return "cubic-bezier(" + ", ".join(_text(v) for v in value) + ")"
    return _text(value)


def _find(root, dotted):
    node = root
    for part in dotted.split("."):
        node = node[part]
    return node


def _resolve(root, token, inherited, seen=()):
    value, kind = token["$value"], token.get("$type", inherited)
    match = _ALIAS.match(value) if isinstance(value, str) else None
    if not match:
        return kind, value
    name = match.group(1)
    if name in seen:
        raise ValueError(f"別名が輪になっている：{' → '.join(seen + (name,))}。どれか 1 つを値にして、もう一度実行する")
    target = _find(root, name)
    return _resolve(root, target, kind, seen + (name,))


def tree(root, node=None, inherited=None):
    """グループはそのまま辿り、トークン（$value を持つ物）は、値の欄と css ・ description を持つ物にする。"""
    node = root if node is None else node
    inherited = node.get("$type", inherited)
    out = {}
    for key, child in node.items():
        if key.startswith("$") or not isinstance(child, dict):
            continue
        if "$value" in child:
            kind, value = _resolve(root, child, inherited)
            item = dict(value) if isinstance(value, dict) else {"value": value}
            item.update(css=css_of(kind, value), description=child.get("$description", ""))
            out[key] = item
        else:
            out[key] = tree(root, child, inherited)
    return out
