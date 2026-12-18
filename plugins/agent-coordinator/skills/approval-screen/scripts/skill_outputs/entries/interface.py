"""出力を確かめて描くインターフェース（check、render）の CLI のサブコマンドと MCP の道具。Builder の入口と、作る Skill に置く入口が共有する。"""

from __future__ import annotations

import argparse
from typing import Callable

from skill_outputs.entries.mcp_server import answer, tool_spec
from skill_outputs.usecases.declaration import INTERFACE_TOOLS
from skill_outputs.usecases.render import render
from skill_outputs.usecases.check import check

_CLI_HELP = {
    "check": "出力の JSON が、skill.json の outputs で決まるスキーマの形か確かめる（違反があれば終了コード 1）",
    "render": "出力の JSON の形を確かめ、合えば、出力のテンプレートで描いてファイルに書く（違反があれば、書かずに終了コード 1）",
}


def add_cli_commands(commands: argparse._SubParsersAction, names: list[str], builder: bool = False) -> None:
    """names のうちインターフェースの道具を、サブコマンドとして足す。builder が真のときだけ、render に形を確かめない指定（評価結果などを足して組み立てた入力を描くための --without-check）を足す。"""
    parsers = {name: commands.add_parser(name, help=_CLI_HELP[name]) for name in INTERFACE_TOOLS if name in names}
    for parser in parsers.values():
        parser.add_argument("name", help="出力の名前（skill.json の outputs にある）")
        parser.add_argument("file", help="出力の JSON のファイル")
    if "render" in parsers:
        parsers["render"].add_argument("--out", required=True, help="書くファイル")
        parsers["render"].add_argument("--variant", default=None, help="描き分けの指定（例：claude-code、codex。assets/templates/output/<名前>/<指定>.<拡張子>.j2）")
        parsers["render"].add_argument("--format", default=None, choices=["md", "html"], help="テンプレートの拡張子が複数あるときに選ぶ")
        if builder:
            parsers["render"].add_argument("--without-check", action="store_true", help="形を確かめずに描く。出力そのものでなく、出力に評価結果などの項目を足して組み立てた入力を描くときだけ使う")


def cli_actions(root) -> dict[str, Callable[[argparse.Namespace], dict]]:
    return {
        "check": lambda a: check(root, a.name, a.file),
        "render": lambda a: render(root, a.name, a.file, a.out, a.variant, a.format, check_schema=not getattr(a, "without_check", False)),
    }


NAME = {"type": "string", "description": "出力の名前（skill.json の outputs にある）"}
FILE = {"type": "string", "description": "JSON のファイルのパス"}

CHECK_TOOL = tool_spec(
    "check",
    "出力の JSON が、skill.json の outputs で決まるスキーマ（schemas/output/<名前>.schema.json）の形かを、JSON Schema 2020-12 の検証器で確かめる。違反を、位置、理由で返す（ok が false なら違反がある）",
    {"name": NAME, "file": FILE},
    ["name", "file"],
)
RENDER_TOOL = tool_spec(
    "render",
    "出力の JSON の形を check と同じに確かめ（違反があれば ok が false で、違反を位置、理由で返し、書かない）、合えば、出力のテンプレート（assets/templates/output/<名前>.<拡張子>.j2。variant があれば <名前>/<variant>.<拡張子>.j2）で描いて、out のファイルに書く",
    {
        "name": NAME,
        "file": FILE,
        "out": {"type": "string", "description": "書くファイルのパス"},
        "variant": {"type": "string", "description": "描き分けの指定（例：claude-code、codex）。無ければ省く"},
        "format": {"type": "string", "enum": ["md", "html"], "description": "テンプレートの拡張子が複数あるときに選ぶ。無ければ省く"},
    },
    ["name", "file", "out"],
)


def mcp_tools(root) -> dict:
    """インターフェースの MCP の道具（名前 → (定義, 呼び出し)）。"""

    def call_check(arguments: dict) -> dict:
        return answer(check(root, arguments["name"], arguments["file"]))

    def call_render(arguments: dict) -> dict:
        return answer(render(root, arguments["name"], arguments["file"], arguments["out"], arguments.get("variant") or None, arguments.get("format") or None))

    return {"check": (CHECK_TOOL, call_check), "render": (RENDER_TOOL, call_render)}
