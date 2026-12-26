#!/usr/bin/env python3
"""各プラグインの .mcp.json のツールの一覧（toolListing）を、MCP サーバーが実際に返す一覧（tools/list）にそろえる。

Claude Projects のクラウドのスレッドは、toolListing の無いプラグインの MCP サーバーを起動しても、ツールを Claude に出さない（2026-12-24 に確かめた）。
toolListing は公式の文書に無い欄なので、出なくなったら、まずここを疑う。Codex が読む mcp.json は変えない。

使い方（uv が要る）：
  python3 scripts/sync_tool_listing.py          一覧を書き直す
  python3 scripts/sync_tool_listing.py --check  書かずに、ずれていれば終了コード 1
"""
import json
import pathlib
import subprocess
import sys
import threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
KEYS = ("name", "description", "inputSchema", "annotations")
TIMEOUT = 120  # 初回は、uv が依存を取りに行く
MESSAGES = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "sync-tool-listing", "version": "1"}}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
]


def listing(plugin, server):
    """サーバーを起動し、ツールの一覧を返す。返らなければ RuntimeError。"""
    argv = [part.replace("${CLAUDE_PLUGIN_ROOT}", str(plugin)) for part in [server["command"], *server.get("args", [])]]
    process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")
    timer = threading.Timer(TIMEOUT, process.kill)
    timer.start()
    try:
        for message in MESSAGES:
            process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()
        for line in process.stdout:
            answer = json.loads(line)
            if answer.get("id") != 2:
                continue
            if "result" not in answer:
                raise RuntimeError(f"tools/list が失敗した：{answer.get('error')}")
            return [{key: tool[key] for key in KEYS if key in tool} for tool in answer["result"]["tools"]]
        raise RuntimeError("tools/list の答えが返る前に、サーバーが止まった")
    finally:
        timer.cancel()
        process.kill()
        process.communicate()


def main(check):
    stale = []
    for path in sorted(ROOT.glob("plugins/*/.mcp.json")):
        before = path.read_text(encoding="utf-8")
        config = json.loads(before)
        for server in config["mcpServers"].values():
            server["toolListing"] = listing(path.parent, server)
        after = json.dumps(config, ensure_ascii=False, indent=2) + "\n"
        if after == before:
            continue
        stale.append(path)
        if not check:
            path.write_text(after, encoding="utf-8", newline="\n")
    for path in stale:
        print(f"{'一覧がずれている' if check else '書き直した'}：{path.relative_to(ROOT).as_posix()}")
    if check and stale:
        print("python3 scripts/sync_tool_listing.py を実行して、できた差分をコミットする")
        return 1
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main("--check" in sys.argv[1:]))
