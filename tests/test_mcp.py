import importlib.util
import pathlib
import tempfile
import types
import unittest
from unittest import mock

__import__("os").environ["AGENT_COORDINATOR_LIBRARY"] = ""  # 本物のライブラリに、試験の行を足さない

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "plugins" / "agent-coordinator" / "scripts"
spec = importlib.util.spec_from_file_location("coordinator_mcp", SCRIPTS / "mcp.py")
mcp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mcp)


class Run:
    """subprocess.run の代わり。呼ばれた引数を覚えて、決めた結果を返す。"""

    def __init__(self, code=0, out="ok\n", err=""):
        self.calls, self.result = [], types.SimpleNamespace(returncode=code, stdout=out, stderr=err)

    def __call__(self, argv, **kw):
        self.calls.append((argv[2:], kw))
        return self.result


class Commands(unittest.TestCase):
    def call(self, name, arguments, run=None):
        run = run or Run()
        return mcp.call(name, arguments, run), run

    def test_each_tool_runs_the_command_of_the_same_name(self):
        cases = [
            ("start", {"name": "a", "request": "依頼"}, ["start", "a", "agent-coordinator:thread", "default", "依頼"]),
            ("start", {"name": "a", "request": "依頼", "agent": "x:thread", "model": "sonnet"}, ["start", "a", "x:thread", "sonnet", "依頼"]),
            ("resume", {"name": "a", "request": "続き"}, ["resume", "a", "続き"]),
            ("follow", {"name": "a"}, ["follow", "a"]),
            ("end", {"name": "a"}, ["end", "a"]),
            ("list", {}, ["list"]),
            ("merge", {"name": "a"}, ["merge", "a"]),
            ("merge", {"name": "a", "approved": True}, ["merge", "a", "--approved"]),
            ("accept", {"name": "a", "note": "直す"}, ["accept", "a", "直す"]),
            ("accept", {"name": "a", "done": 0}, ["accept", "a", "--done", "0"]),
            ("events", {}, ["events"]),
            ("events", {"count": 5}, ["events", "5"]),
            ("cost", {}, ["cost"]),
            ("totals", {}, ["totals"]),
            ("failures", {"count": 5}, ["failures", "5"]),
            ("effects", {}, ["effects"]),
            ("effects", {"count": 5}, ["effects"]),
            ("effects", {"hook": "check_remarks", "count": 5}, ["effects", "check_remarks", "5"]),
            ("said", {}, ["said"]),
            ("said", {"after": "cse_a:1", "count": 5}, ["said", "--after", "cse_a:1", "5"]),
            ("remark", {"text": "原文", "scope": "文章"}, ["remark", "文章", "原文"]),
            ("remark", {"text": "原文", "scope": "文章", "date": "2026-01-31T18:00+09:00"}, ["remark", "文章", "原文", "2026-01-31T18:00+09:00"]),
            ("remark", {"cancel": "cse_a:1"}, ["remark", "--cancel", "cse_a:1"]),
            ("remarks", {}, ["remarks"]),
            ("remarks", {"count": 5}, ["remarks", "5"]),
            ("claim", {"target": "検索画面", "work": "ボタンの変更"}, ["claim", "検索画面", "ボタンの変更"]),
            ("claim", {"end": True}, ["claim", "--end"]),
            ("claim", {"end": True, "key": "cse_a:1"}, ["claim", "--end", "cse_a:1"]),
            ("claims", {}, ["claims"]),
            ("pending", {"what": "検索画面の受け入れ"}, ["pending", "検索画面の受け入れ"]),
            ("pending", {"what": "検索画面の受け入れ", "url": "https://example.com/a"}, ["pending", "検索画面の受け入れ", "https://example.com/a"]),
            ("pending", {"end": True, "key": "cse_a:1"}, ["pending", "--end", "cse_a:1"]),
            ("pendings", {}, ["pendings"]),
            ("sweep", {}, ["sweep"]),
        ]
        for name, arguments, expected in cases:
            result, run = self.call(name, arguments)
            self.assertEqual(run.calls[0][0], expected, name)
            self.assertEqual(result, {"content": [{"type": "text", "text": "ok"}], "isError": False})

    def test_a_remark_is_saved_or_cancelled_not_both(self):
        for arguments in ({}, {"text": "原文"}, {"scope": "文章"}, {"text": "原文", "scope": "文章", "cancel": "cse_a:1"}, {"scope": "文章", "cancel": "cse_a:1"}):
            result, run = self.call("remark", arguments)
            self.assertTrue(result["isError"], arguments)
            self.assertEqual(run.calls, [])

    def test_every_tool_is_a_command_of_thread_py(self):
        usage = (SCRIPTS / "thread.py").read_text(encoding="utf-8")
        for name in mcp.TOOLS:
            self.assertIn(f"thread.py {name}", usage)

    def test_a_failed_command_returns_its_output_as_an_error(self):
        result = self.call("list", {}, run=Run(1, "", "読めない\n"))[0]
        self.assertEqual(result, {"content": [{"type": "text", "text": "読めない"}], "isError": True})

    def test_missing_or_conflicting_arguments_fail_without_running(self):
        for name, arguments in (("start", {"name": "a"}), ("accept", {"name": "a"}), ("accept", {"name": "a", "note": "x", "done": 1})):
            result, run = self.call(name, arguments)
            self.assertTrue(result["isError"])
            self.assertEqual(run.calls, [])


class Folder(unittest.TestCase):
    def test_claude_code_tells_the_folder_in_the_environment(self):
        self.assertEqual(mcp.folder({"CLAUDE_PROJECT_DIR": "/repo/claude"}), "/repo/claude")
        self.assertEqual(mcp.folder({}), mcp.os.getcwd())

    def test_the_command_runs_in_that_folder(self):
        run = Run()
        with mock.patch.dict(mcp.os.environ, {"CLAUDE_PROJECT_DIR": "/repo/claude"}):
            mcp.call("list", {}, run)
        self.assertEqual(pathlib.Path(run.calls[0][1]["cwd"]), pathlib.Path("/repo/claude"))


class Repositories(unittest.TestCase):
    """Claude Projects のクラウドでは、会話の作業フォルダはリポジトリではなく、その下にリポジトリが並ぶ。"""

    def setUp(self):
        self._base = tempfile.TemporaryDirectory()
        self.addCleanup(self._base.cleanup)
        self.base = pathlib.Path(self._base.name)

    def add(self, *names):
        for name in names:
            (self.base / name / ".git").mkdir(parents=True)

    def call(self, name, arguments, run=None):
        run = run or Run()
        with mock.patch.dict(mcp.os.environ, {"CLAUDE_PROJECT_DIR": str(self.base)}):
            return mcp.call(name, arguments, run), [kw["cwd"] for _, kw in run.calls]

    def test_the_only_repository_below_is_used(self):
        self.add("a")
        (self.base / "notes").mkdir()
        self.assertEqual(self.call("merge", {"name": "x"})[1], [str(self.base / "a")])

    def test_reading_tools_cover_every_repository(self):
        self.add("b", "a")
        for name in ("list", "events", "cost"):
            result, places = self.call(name, {})
            self.assertEqual(places, [str(self.base / "a"), str(self.base / "b")], name)
            self.assertEqual(result, {"content": [{"type": "text", "text": "## a\nok\n\n## b\nok"}], "isError": False})

    def test_other_tools_ask_which_repository_and_do_not_run(self):
        self.add("a", "b")
        for name, arguments in (("start", {"name": "x", "request": "y"}), ("merge", {"name": "x"}), ("sweep", {})):
            result, places = self.call(name, arguments)
            self.assertTrue(result["isError"])
            self.assertIn("a ・ b", result["content"][0]["text"])
            self.assertEqual(places, [])

    def test_the_named_repository_is_used(self):
        self.add("a", "b")
        self.assertEqual(self.call("merge", {"name": "x", "repo": "b"})[1], [str(self.base / "b")])
        self.assertEqual(self.call("list", {"repo": str(self.base / "a")})[1], [str(self.base / "a")])
        result, places = self.call("list", {"repo": "c"})
        self.assertTrue(result["isError"])
        self.assertEqual(places, [])

    def test_a_folder_inside_a_repository_is_used_as_it_is(self):
        self.add(".", "nested")
        self.assertEqual(self.call("list", {})[1], [str(self.base)])


HAS_SDK = mcp.sdk_available()  # ほかの試験が scripts を sys.path に足していても、SDK を読む


@unittest.skipUnless(HAS_SDK, "公式の MCP SDK が無い（uv run --with 'mcp>=2.4,<3' python -m unittest discover -s tests で動かす）")
class Protocol(unittest.TestCase):
    """やり取りは公式の MCP SDK が受け持つ。SDK の Client で、サーバーをその場で動かして話す。"""

    def talk(self, body):
        import anyio
        from mcp import Client

        async def main():
            async with Client(mcp.build_server()) as client:
                return await body(client)

        return anyio.run(main)

    def test_tools_list_is_the_tools_as_written(self):
        async def body(client):
            return await client.list_tools()

        listed = self.talk(body).tools
        self.assertEqual([t.name for t in listed], list(mcp.TOOLS))
        for tool in listed:
            self.assertEqual(tool.description, mcp.TOOLS[tool.name]["description"])
            self.assertEqual(tool.input_schema, mcp.TOOLS[tool.name]["inputSchema"])

    def test_a_call_returns_what_the_tool_returns(self):
        seen = {}

        def call(name, arguments, run=None):
            seen.update(name=name, arguments=arguments)
            return {"content": [{"type": "text", "text": "ok"}], "isError": False}

        async def body(client):
            return await client.call_tool("list", {"repo": "a"})

        with mock.patch.object(mcp, "call", call):
            result = self.talk(body)
        self.assertEqual((result.content[0].text, result.is_error), ("ok", False))
        self.assertEqual(seen, {"name": "list", "arguments": {"repo": "a"}})

    def test_an_unknown_tool_gets_an_error(self):
        from mcp import MCPError

        async def body(client):
            with self.assertRaises(MCPError) as caught:
                await client.call_tool("nope", {})
            return caught.exception

        self.assertEqual(self.talk(body).code, -32602)

    def test_a_slow_tool_does_not_hold_up_the_others(self):
        import time

        import anyio

        def call(name, arguments, run=None):
            if name == "merge":
                time.sleep(2)
            return {"content": [{"type": "text", "text": name}], "isError": False}

        async def body(client):
            order = []

            async def go(name):
                await client.call_tool(name, {"name": "a"})
                order.append(name)

            async with anyio.create_task_group() as group:
                group.start_soon(go, "merge")
                await anyio.sleep(0.2)
                group.start_soon(go, "list")
            return order

        with mock.patch.object(mcp, "call", call):
            self.assertEqual(self.talk(body), ["list", "merge"])


if __name__ == "__main__":
    unittest.main()
