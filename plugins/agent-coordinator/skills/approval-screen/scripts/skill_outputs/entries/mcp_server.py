"""MCP サーバーの共通の部分。mcp.py が、道具の一覧を渡して動かす。

やり取り（JSON-RPC、プロトコルの版、stdio の文字コード）は、公式の MCP Python SDK（mcp パッケージ）の低レベルの Server に任せる。
道具の説明と inputSchema は手で書いた物をそのまま出し、返事も道具が返す dict をそのまま出す（SDK の型ヒントからの推し量りは使わない）。
SDK は build_server と serve の中でだけ読む。tool_spec、answer、failure は CLI も使うので、SDK が無くても読める。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Callable

from skill_outputs.entries import use_utf8
from skill_outputs.usecases.errors import UsecaseError

Tools = dict[str, tuple[dict, Callable[[dict], dict]]]


def tool_spec(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"name": name, "description": description, "inputSchema": {"type": "object", "properties": properties, "required": required}}


def answer(result: dict) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "structuredContent": result, "isError": False}


def failure(text: str) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": True}


def call_tool(tools: Tools, name: str, arguments: dict) -> dict:
    """道具を呼ぶ。SDK の低レベルの Server は引数を確かめないので、要る引数が無いことはここで返す。"""
    required = tools[name][0]["inputSchema"]["required"]
    missing = [key for key in required if key not in arguments]
    if missing:
        return failure(f"引数 {', '.join(missing)} が無い。{' と '.join(required)} を渡す")
    try:
        return tools[name][1](arguments)
    except UsecaseError as problem:
        return failure(str(problem))
    except Exception as problem:  # noqa: BLE001 サーバーを落とさず、利用者に失敗を返す
        return failure(f"予期しない失敗（{type(problem).__name__}: {problem}）。定義と引数を確かめて、直らなければ、開発者へ報告する")


def _load_sdk() -> None:
    """公式の MCP SDK（パッケージ名 mcp）を読む。

    入口の scripts/mcp.py と名前が同じなので、mcp.py のあるフォルダが sys.path にあると、SDK でなく入口のファイルが読まれる。
    そのフォルダを一時的に外して SDK を読む。読んだ後は、SDK の中の import は SDK のパッケージから探すので、sys.path を戻してよい。
    """
    loaded = sys.modules.get("mcp")
    if loaded is not None and hasattr(loaded, "__path__"):
        return
    shadow = sys.modules.pop("mcp", None)  # SDK でない mcp（入口の mcp.py など）。SDK を読めなければ戻す
    before = set(sys.modules)
    saved = list(sys.path)
    sys.path[:] = [entry for entry in saved if not (Path(entry or ".") / "mcp.py").is_file()]
    try:
        import mcp.server.stdio  # noqa: F401
        import mcp.types  # noqa: F401
    except ImportError as error:
        for name in [name for name in sys.modules if name not in before and (name == "mcp" or name.startswith("mcp."))]:
            del sys.modules[name]  # この読み込みで途中まで読んだ物だけを外す（次に読むときに、壊れた物を使わない）
        if shadow is not None:
            sys.modules["mcp"] = shadow
        raise ImportError(
            f"公式の MCP SDK（mcp 2.4 以上）を読めない（{error}）。MCP サーバーは uv run で起動する（uv が SDK を入れる）。"
            "uv を使わないときは、mcp>=2.4,<3 を入れた Python で動かす"
        ) from error
    finally:
        sys.path[:] = saved


def build_server(tools: Tools, server_info: dict):
    """道具の一覧から、SDK の低レベルの Server を組み立てる。"""
    _load_sdk()  # mcp の import より先に呼ぶ（入口の mcp.py でなく、SDK を読むため）
    from anyio import CapacityLimiter, to_thread
    from mcp import MCPError
    from mcp.server import Server
    from mcp.types import INVALID_PARAMS, CallToolResult, ListToolsResult, Tool

    listed = [Tool.model_validate(spec) for spec, _ in tools.values()]
    one_at_a_time = CapacityLimiter(1)  # 道具は同じ評価の記録や出力のフォルダに書くので、前と同じく 1 件ずつ動かす

    async def list_tools(ctx, params) -> ListToolsResult:
        return ListToolsResult(tools=listed)

    async def call(ctx, params) -> CallToolResult:
        if params.name not in tools:
            raise MCPError(code=INVALID_PARAMS, message=f"道具 {params.name!r} は無い。tools/list で道具の一覧を確かめる")
        # 道具はファイルを読み書きする同期の処理なので、別のスレッドで動かし、その間も ping などに答えられるようにする
        result = await to_thread.run_sync(call_tool, tools, params.name, params.arguments or {}, limiter=one_at_a_time)
        return CallToolResult.model_validate(result)

    return Server(server_info["name"], version=server_info.get("version", ""), on_list_tools=list_tools, on_call_tool=call)


def serve(tools: Tools, server_info: dict) -> int:
    """stdio で動かす。標準入出力は SDK が UTF-8 で読み書きする（Windows の既定の cp932 によらない）。"""
    use_utf8()  # 標準エラー（道具の診断の文）も、Windows でも UTF-8 で書く。MCP のやり取りは SDK が UTF-8 にする
    try:
        server = build_server(tools, server_info)  # SDK もここで読む（mcp の import より先に）
    except ImportError as error:
        print(error, file=sys.stderr)
        return 1
    import anyio
    from mcp.server.stdio import stdio_server

    async def run() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    anyio.run(run)
    return 0
