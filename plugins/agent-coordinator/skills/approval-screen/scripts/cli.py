#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema>=4.24", "jinja2>=3.1"]
# ///
"""出力の JSON の形を確かめて描く CLI。結果は JSON を標準出力に出す。

`uv run scripts/cli.py <道具> …` で動かす。
出す道具は、インターフェースの道具（check と render）と、この Skill 自身の道具（scripts/skill_tools.py があれば）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from skill_outputs.entries import interface, skill_tools, use_utf8  # noqa: E402
from skill_outputs.entries.cli import run  # noqa: E402

ROOT = HERE.parent  # skill.json があるフォルダ


def main(argv: list[str] | None = None) -> int:
    use_utf8()  # 引数の解析（--help、引数の誤り）の文字も、Windows でも UTF-8 で出す
    parser = argparse.ArgumentParser(prog="cli.py", description="出力の JSON の形を確かめる、テンプレートで描く")
    commands = parser.add_subparsers(dest="command", required=True)
    interface.add_cli_commands(commands, list(interface.INTERFACE_TOOLS))
    own = skill_tools.load(HERE)  # この Skill 自身の道具（scripts/skill_tools.py）
    skill_tools.add_cli_commands(commands, own)
    args = parser.parse_args(argv)
    return run(args, {**interface.cli_actions(ROOT), **skill_tools.cli_actions(own, ROOT)}[args.command])


if __name__ == "__main__":
    sys.exit(main())
