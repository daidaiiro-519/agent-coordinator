#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema>=4.24", "jinja2>=3.1"]
# ///
"""出力の JSON の形を確かめて描く CLI。結果は JSON を標準出力に出す。

`uv run scripts/cli.py <道具> …` で動かす。
出す道具は、skill.json の scripts.tools に宣言した物。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from skill_outputs.entries import interface  # noqa: E402
from skill_outputs.entries.cli import run  # noqa: E402
from skill_outputs.usecases import declaration  # noqa: E402

ROOT = HERE.parent  # skill.json があるフォルダ


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cli.py", description="出力の JSON の形を確かめる ・ テンプレートで描く")
    commands = parser.add_subparsers(dest="command", required=True)
    interface.add_cli_commands(commands, declaration.exposed_tools(ROOT, list(interface.INTERFACE_TOOLS)))
    args = parser.parse_args(argv)
    return run(args, interface.cli_actions(ROOT)[args.command])


if __name__ == "__main__":
    sys.exit(main())
