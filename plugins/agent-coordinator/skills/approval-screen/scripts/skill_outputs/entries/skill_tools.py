"""作った Skill 自身の道具を、インターフェース（MCP サーバーと CLI）に足す口。標準ライブラリだけ。

Skill が scripts/skill_tools.py に TOOLS を書くと、同じ名前の、MCP の道具と CLI のサブコマンドになる。

    TOOLS = {
        "<道具の名前>": {
            "description": "<何をする道具か>",
            "properties": {"<引数>": {"type": "string" | "integer" | "boolean" | "array", "description": "…", "items": {"type": …}}},
            "required": ["<必須の引数>"],
            "run": <関数(引数の dict, Skill のフォルダ) -> 結果の dict>,
        },
    }

run は、失敗を UsecaseError（次にすることを書いた文）で知らせる。結果の ok が false のとき、CLI は終了コード 1 で終わる。
CLI の引数は、--<引数の名前>（_ は - にする）。array は値を空白で並べ、boolean は付けると true。
"""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
from typing import Callable

from skill_outputs.entries.mcp_server import answer, tool_spec
from skill_outputs.usecases.declaration import INTERFACE_TOOLS
from skill_outputs.usecases.errors import UsecaseError

FILE = "skill_tools.py"
_TYPES = {"integer": int, "number": float}


def load(scripts: Path) -> dict[str, dict]:
    """scripts/skill_tools.py の TOOLS。ファイルが無ければ空。"""
    path = Path(scripts) / FILE
    if not path.is_file():
        return {}
    spec = importlib.util.spec_from_file_location("skill_tools", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tools = dict(getattr(module, "TOOLS", {}))
    taken = sorted(set(tools) & set(INTERFACE_TOOLS))
    if taken:
        raise UsecaseError(f"{path} の道具の名前 {'、'.join(taken)} が、インターフェースの道具と同じ。別の名前にする")
    return tools


def mcp_tools(tools: dict[str, dict], root: Path) -> dict:
    def entry(name: str, tool: dict):
        return tool_spec(name, tool["description"], tool.get("properties", {}), tool.get("required", [])), lambda arguments: answer(tool["run"](arguments, root))
    return {name: entry(name, tool) for name, tool in tools.items()}


def add_cli_commands(commands: argparse._SubParsersAction, tools: dict[str, dict]) -> None:
    for name, tool in tools.items():
        parser = commands.add_parser(name, help=tool["description"])
        for argument, schema in tool.get("properties", {}).items():
            options: dict = {"dest": argument, "help": schema.get("description")}
            kind = schema.get("type")
            if kind == "boolean":
                options["action"] = "store_true"
            else:
                options["required"] = argument in tool.get("required", [])
                options["default"] = None
                if kind == "array":
                    options["nargs"] = "+"
                    kind = schema.get("items", {}).get("type")
                if kind in _TYPES:
                    options["type"] = _TYPES[kind]
            parser.add_argument("--" + argument.replace("_", "-"), **options)


def cli_actions(tools: dict[str, dict], root: Path) -> dict[str, Callable[[argparse.Namespace], dict]]:
    def action(tool: dict):
        names = list(tool.get("properties", {}))
        return lambda args: tool["run"]({name: getattr(args, name) for name in names if getattr(args, name) not in (None, False)}, root)
    return {name: action(tool) for name, tool in tools.items()}
