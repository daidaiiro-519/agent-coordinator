"""MCP サーバー（stdio、標準ライブラリだけ）の共通の部分。mcp.py が、道具の一覧を渡して動かす。

標準出力には JSON-RPC の文だけを出す（1 行に 1 文）。ログなどの人向けの文字は標準エラーへ出す。
"""

from __future__ import annotations

import json
import sys
from typing import Callable

from skill_outputs.entries import use_utf8
from skill_outputs.usecases.errors import UsecaseError

SUPPORTED_VERSIONS = ("2025-06-18", "2025-11-25")

Tools = dict[str, tuple[dict, Callable[[dict], dict]]]


def tool_spec(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"name": name, "description": description, "inputSchema": {"type": "object", "properties": properties, "required": required}}


def send(message: dict) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def error(request_id: object, code: int, text: str) -> None:
    send({"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": text}})


def answer(result: dict) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "structuredContent": result, "isError": False}


def failure(text: str) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": True}


def call_tool(tools: Tools, name: str, arguments: dict) -> dict:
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


def handle(tools: Tools, server_info: dict, message: dict) -> None:
    method, request_id = message.get("method"), message.get("id")
    if request_id is None:
        return  # 通知には答えない
    if method == "initialize":
        requested = message.get("params", {}).get("protocolVersion")
        version = requested if requested in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[-1]
        send({"jsonrpc": "2.0", "id": request_id, "result": {
            "protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": server_info}})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": request_id, "result": {}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": request_id, "result": {"tools": [tool for tool, _ in tools.values()]}})
    elif method == "tools/call":
        params = message.get("params", {})
        if params.get("name") not in tools:
            error(request_id, -32602, f"道具 {params.get('name')!r} は無い。tools/list で道具の一覧を確かめる")
            return
        send({"jsonrpc": "2.0", "id": request_id, "result": call_tool(tools, params["name"], params.get("arguments", {}))})
    else:
        error(request_id, -32601, f"メソッド {method!r} には応じない。initialize、tools/list、tools/call を使う")


def serve(tools: Tools, server_info: dict) -> int:
    use_utf8()  # Windows でも、UTF-8 で読み書きする（既定の cp932 では、相手と日本語が合わず化ける）
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            print(f"JSON でない行を受け取った：{line[:80]}", file=sys.stderr)
            error(None, -32700, "JSON として読めない。1 行に 1 つの JSON-RPC の文を送る")
            continue
        handle(tools, server_info, message)
    return 0
