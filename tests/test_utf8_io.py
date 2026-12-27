"""Windows でも日本語が化けないことの検査。

Windows では、パイプにつないだ Python の標準入出力の既定が cp932 になる。Claude Code と Codex は UTF-8 で読み書きするので、
MCP のツールの説明や hook の理由が化け、日本語の引数を受け取ると読めずに落ちる。PYTHONIOENCODING=cp932 で、その状態を Linux で真似て確かめる。
"""
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

os.environ["AGENT_COORDINATOR_LIBRARY"] = ""  # 本物のライブラリに、試験の行を足さない

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugins" / "agent-coordinator"
DATA = tempfile.TemporaryDirectory()
WINDOWS_LIKE = {**os.environ, "PYTHONIOENCODING": "cp932", "AGENT_COORDINATOR_DATA": DATA.name, "AGENT_COORDINATOR_LOCAL": DATA.name}
NAME = "日本語の名前"


def run_raw(argv, data="", env=None):
    """UTF-8 のバイト列を渡し、出力をバイト列のまま受け取る（Claude Code と Codex と同じく、UTF-8 として読む）。"""
    return subprocess.run(argv, input=data.encode("utf-8"), capture_output=True, timeout=60, env={**WINDOWS_LIKE, **(env or {})})


def has_sdk():
    """この Python に公式の MCP SDK があるか。ほかの試験が scripts（mcp.py がある）を sys.path に足していても、取り違えない。"""
    spec = importlib.util.spec_from_file_location("coordinator_mcp_sdk_check", PLUGIN / "scripts" / "mcp.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.sdk_available()


HAS_SDK = has_sdk()


def converse(argv, requests):
    """MCP サーバーと、本物のクライアントのように話す（1 件ずつ答えを待つ）。SDK は標準入力が閉じると、答えていない要求を捨てるため。"""
    process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=WINDOWS_LIKE)
    out = []
    try:
        for request in requests:
            process.stdin.write((json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8"))
            process.stdin.flush()
            while "id" in request:
                line = process.stdout.readline()
                if not line:
                    break
                out.append(line)
                if json.loads(line).get("id") == request["id"]:
                    break
        process.stdin.close()
        out.append(process.stdout.read())
        err = process.stderr.read()
        return process.wait(timeout=60), b"".join(out), err
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()
        process.stderr.close()


class Utf8EvenWhenTheDefaultIsCp932(unittest.TestCase):
    @unittest.skipUnless(HAS_SDK, "公式の MCP SDK が無い（uv run --with 'mcp>=2.4,<3' python -m unittest discover -s tests で動かす）")
    def test_mcp_server(self):
        requests = [
            {"jsonrpc": "2.0", "id": 0, "method": "initialize",
             "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "tests", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": NAME, "arguments": {}}},
        ]
        code, out, err = converse([sys.executable, str(PLUGIN / "scripts" / "mcp.py")], requests)
        self.assertEqual(code, 0, err.decode("utf-8", "replace"))
        self.assertNotIn(b"\r\n", out)
        messages = {m["id"]: m for m in map(json.loads, out.decode("utf-8").splitlines())}  # UTF-8 として読めなければ、ここで落ちる
        tools = {tool["name"]: tool for tool in messages[1]["result"]["tools"]}
        self.assertTrue(tools["start"]["description"].startswith("スレッドを立てる"))
        self.assertIn(NAME, messages[2]["error"]["message"])

    def test_hook(self):
        payload = {"agent_type": "agent-coordinator:thread", "tool_name": "Write",
                   "tool_input": {"file_path": "/home/u/.claude/projects/-p/memory/要点.md"}}
        done = run_raw([sys.executable, str(PLUGIN / "hooks" / "check_write.py")], json.dumps(payload, ensure_ascii=False))
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        reason = json.loads(done.stdout.decode("utf-8"))["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("要点の変更", reason)

    def test_thread_py(self):
        done = run_raw([sys.executable, str(PLUGIN / "scripts" / "thread.py"), "help"])
        self.assertIn("依頼文", done.stdout.decode("utf-8") + done.stderr.decode("utf-8"))

    def test_the_mcp_server_reads_thread_py_as_utf8(self):
        spec = importlib.util.spec_from_file_location("coordinator_mcp_utf8", PLUGIN / "scripts" / "mcp.py")
        mcp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mcp)
        seen = {}

        def run(argv, **kw):
            seen.update(kw)
            return subprocess.CompletedProcess(argv, 0, "", "")
        mcp.call("list", {}, None, run)
        self.assertEqual(seen["encoding"], "utf-8")

    def test_the_error_handlers_stay(self):
        """encoding だけを渡すと errors が strict に戻る。stderr の backslashreplace などは、そのまま残す。"""
        code = f"import sys; sys.path.insert(0, {str(PLUGIN / 'hooks')!r}); import utf8; utf8.use(); print(sys.stdout.encoding, sys.stderr.errors)"
        done = run_raw([sys.executable, "-c", code])
        self.assertEqual(done.stdout.decode("utf-8").split(), ["utf-8", "backslashreplace"])


class EveryTextSubprocessNamesItsEncoding(unittest.TestCase):
    def test_text_true_comes_with_utf8(self):
        """text=True だけでは、Windows で cp932 として読み書きし、UTF-8 で話す子プロセス（claude、codex、gh、git、thread.py）と合わない。"""
        missing = []
        for path in sorted(PLUGIN.rglob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"\btext=True\b", line) and "encoding=" not in line:
                    missing.append(f"{path.relative_to(PLUGIN)}:{number}")
        self.assertEqual(missing, [], "text=True と同じ行に encoding=\"utf-8\" が無い")


if __name__ == "__main__":
    unittest.main()
