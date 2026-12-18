"""テンプレートが使う、文字列の書き方（YAML の二重引用符、TOML の基本文字列、Markdown の表のセル）。標準ライブラリだけ。"""

from __future__ import annotations

import json


def yaml_string(value: str) -> str:
    """YAML の二重引用符の文字列。JSON の文字列の書き方は YAML でも同じ意味になる（行の区切りになる文字だけ追加で退避する）。"""
    text = json.dumps(value, ensure_ascii=False)
    for char in ("\u0085", " ", " "):
        text = text.replace(char, f"\\u{ord(char):04x}")
    return text


def table_cell(value: object) -> str:
    """Markdown の表のセルの中身。表の区切りの | を \\| に退避し、改行を <br> にする。"""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("|", "\\|").replace("\n", "<br>")


def toml_escape(value: str) -> str:
    """TOML の基本文字列の中身。\\ と " を退避し、制御文字を \\n、\\t、\\r か \\uXXXX にする（改行も退避する）。"""
    named = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r", "\b": "\\b", "\f": "\\f"}
    return "".join(named.get(c) or (f"\\u{ord(c):04x}" if ord(c) < 0x20 or ord(c) == 0x7F else c) for c in value)


def toml_string(value: str) -> str:
    return '"' + toml_escape(value) + '"'


def toml_multiline(value: str) -> str:
    """複数行の基本文字列。改行はそのまま残し、それ以外は toml_escape と同じに退避する（開きの直後の改行は読むとき無視される）。"""
    return '"""\n' + "\n".join(toml_escape(line) for line in value.split("\n")) + '"""'


def tidy_lines(value: str) -> str:
    """Markdown の本文の整え：3 つ以上続く改行を空行 1 つにし、末尾の空白を落として改行 1 つで終える。"""
    text = str(value)
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text.rstrip() + "\n"
