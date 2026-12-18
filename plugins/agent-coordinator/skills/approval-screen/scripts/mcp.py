#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema>=4.24", "jinja2>=3.1"]
# ///
"""出力の JSON の形を確かめて描く MCP サーバー（stdio、標準ライブラリだけで動くサーバーの部分に、jsonschema と jinja2 を使う道具をつなぐ）。"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from skill_outputs.entries import interface  # noqa: E402
from skill_outputs.entries.mcp_server import serve  # noqa: E402
from skill_outputs.usecases import declaration  # noqa: E402

ROOT = HERE.parent  # skill.json があるフォルダ
SERVER_INFO = {"name": "skill-outputs", "version": "0.1.0"}

AVAILABLE = interface.mcp_tools(ROOT)
TOOLS = {name: AVAILABLE[name] for name in declaration.exposed_tools(ROOT, list(AVAILABLE))}  # skill.json の scripts.tools に宣言した物だけを出す

if __name__ == "__main__":
    sys.exit(serve(TOOLS, SERVER_INFO))
