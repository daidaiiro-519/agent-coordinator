#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=2.4,<3"]
# ///
"""スレッドの操作（thread.py のコマンド）を、MCP のツールとして出すサーバー（stdio）。

ツールとコマンドは、同じ名前で 1 対 1。ツールは、thread.py を、会話の作業フォルダ（folder）で実行して、その出力を返す（失敗は isError）。
やり取り（JSON-RPC、プロトコルの版、stdio の文字コード）は、公式の MCP Python SDK（mcp パッケージ）の低レベルの Server に任せ、手で書いたツールの説明と inputSchema をそのまま出す。
起動は uv run（上の依存を uv が入れる）。SDK は build_server と serve の中でだけ読むので、ツールの部分の試験は SDK 無しでも動く。
"""
import os, pathlib, subprocess, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hooks"))
THREAD = pathlib.Path(__file__).resolve().parent / "thread.py"
NAME = {"type": "string", "description": "スレッドの名前（小文字の英数字とハイフン）"}
TEXT = {"type": "string"}
REPO = {"type": "string", "description": "リポジトリのフォルダの名前かパス。会話の作業フォルダの下にリポジトリがいくつもあるときに渡す"}
EVERY = ("list",)  # 読むだけのツール。repo を渡さず、リポジトリがいくつもあれば、全部について返す
CLOUD = "。Claude Projects のクラウドでは使えない（プロジェクトのスレッドのツールで行う）"


def spec(description, properties=None, required=()):
    return {"description": description, "inputSchema": {"type": "object", "properties": {**(properties or {}), "repo": REPO}, "required": list(required)}}


TOOLS = {
    "start": spec("スレッドを立てる" + CLOUD, {
        "name": NAME, "request": {**TEXT, "description": "依頼文"},
        "model": {**TEXT, "description": "モデルの名前。渡さなければ、実行環境の既定のモデル"},
        "agent": {**TEXT, "description": "スレッドに使う Agent の名前。作業に合う Agent があるときだけ渡す"}},
        ["name", "request"]),
    "resume": spec("止まっているスレッドに、続きを頼む" + CLOUD, {"name": NAME, "request": {**TEXT, "description": "続きの依頼"}}, ["name", "request"]),
    "follow": spec("続きの頼み方を 1 行で返す（先頭の語：start ・ send ・ resume ・ new）", {"name": NAME}, ["name"]),
    "list": spec("このリポジトリのスレッドの一覧（名前 ・ 状態 ・ PR ・ 報告のファイルなど）を返す。Claude Projects のクラウドでは、スレッドが出した PR の一覧（名前は、ブランチの claude/ から後ろ）"),
    "merge": spec("承認 ・ 食い違い ・ チェックを確かめて、スレッドの PR をマージする。Claude Projects のクラウドでは、いつも利用者の承認が要る。結果の承認は、マージの承認も兼ねる", {
        "name": NAME, "approved": {**TEXT, "description": "利用者が結果を承認した後に、承認を求めたときの PR の最新のコミットを渡す。その後に変更があれば、マージしない"}}, ["name"]),
    "end": spec("スレッドを片づける" + CLOUD, {"name": NAME}, ["name"]),
    "accept": spec("利用者の指摘を受け入れの一覧に足す（note）か、その番号の指摘を確認済みにして（done）、一覧の全部を返す", {
        "name": NAME, "note": {**TEXT, "description": "足す指摘"}, "done": {"type": "integer", "minimum": 0, "description": "確認済みにする指摘の番号"}}, ["name"]),
    "events": spec("実行ログの行を、条件で取り出す。操作、利用者の発言、hook が止めた操作、担当、トークンの累積などを、日時 ・ スレッド ・ 番号を付けて、古い順に返す。条件を渡さなければ、全部のスレッドの新しい行を返す。集計や分析は、返った行をもとに行う", {
        "kind": {**TEXT, "description": "行の種類。tool（操作）、said（利用者の発言）、hook_stop（hook が止めた操作）、usage と stop（トークンの累積）、claim（担当）、prompt（届いた知らせ）、compact（会話の要約）など"},
        "thread": {**TEXT, "description": "スレッドの id（cmsg_…）か名前"}, "text": {**TEXT, "description": "内容、エラー、ツールの名前に含まれる語"},
        "failed": {"type": "boolean", "description": "失敗した操作だけを返すときに true"}, "after": {**TEXT, "description": "行の番号。その行の後の、同じ会話の行を返す（例：発言の後の操作）"},
        "count": {"type": "integer", "minimum": 1, "description": "件数。既定は 30"}}),
    "claim": spec("この会話が担当する作業（変更する対象）を保存し、ほかのスレッドが担当中の作業を返す。作業を終えたら end で終える", {
        "target": {**TEXT, "description": "変更する対象（画面 ・ 機能 ・ ファイルなど）。ほかのスレッドが、重なるかを判断できる名前"}, "work": {**TEXT, "description": "変更の内容"},
        "end": {"type": "boolean", "description": "担当を終えるときに true"}, "key": {**TEXT, "description": "end と渡す、終える担当の番号。渡さなければ、この会話の全部"}}),
    "claims": spec("全部のスレッドの、担当中の作業を、スレッド ・ 対象 ・ 開始日時を付けて返す。終えた作業は含まない。Claude Projects では、回答の無い確認のカードも、質問 ・ スレッド ・ リンクを付けて返す"),
    "export": spec("PC で使う。プロジェクトから PC で動かしたスレッドの実行ログだけを返す。クラウドの会話から呼ぶと、hook が結果をライブラリに保存する", {
        "project": {**TEXT, "description": "プロジェクトの id（chan_…）"}, "after": {"type": "integer", "minimum": 0, "description": "前回までに回収した番号。既定は 0"}}, ["project"]),
    "sweep": spec("PR が MERGED か CLOSED のスレッドを片づける"),
}


def command(name, a):
    """ツールの引数から、thread.py の引数を作る。作れないときは、理由の文を返す。"""
    if name == "start":
        return ["start", a["name"], a.get("agent") or "default", a.get("model") or "default", a["request"]]
    if name in ("resume",):
        return ["resume", a["name"], a["request"]]
    if name in ("follow", "end"):
        return [name, a["name"]]
    if name == "merge":
        return ["merge", a["name"], *(["--approved", str(a["approved"])] if a.get("approved") else [])]
    if name == "accept":
        if ("note" in a) == ("done" in a):
            return "note か done の、どちらか 1 つを渡す"
        return ["accept", a["name"], *([a["note"]] if "note" in a else ["--done", str(int(a["done"]))])]
    if name == "claim":
        if a.get("end"):
            return ["claim", "--end", *([a["key"]] if a.get("key") else [])]
        return ["claim", a["target"], a["work"]] if a.get("target") and a.get("work") else "target と work を渡す。終えるときは end を渡す"
    if name == "events":
        given = [x for key in ("kind", "thread", "text", "after") if a.get(key) for x in (f"--{key}", str(a[key]))]
        return ["events", *([str(int(a["count"]))] if a.get("count") else []), *given, *(["--failed"] if a.get("failed") else [])]
    if name == "export":
        return ["export", a["project"], str(int(a.get("after") or 0))]
    return [name]  # list ・ claims ・ sweep


def folder(env=None):
    """会話の作業フォルダ。プラグインのサーバーは、作業フォルダで起きるとは限らないので、コーディングエージェントが伝える場所を使う。

    Claude Code は、環境変数 CLAUDE_PROJECT_DIR で伝える。無ければ、サーバーの作業フォルダ。"""
    env = os.environ if env is None else env
    return env.get("CLAUDE_PROJECT_DIR") or os.getcwd()


def is_repository(path):
    return any((place / ".git").exists() for place in (path, *path.parents))


def choose(name, arguments, base):
    """ツールを動かすリポジトリのフォルダ。決められないときは、理由の文を返す。

    Claude Projects のクラウドでは、会話の作業フォルダはリポジトリではなく、その下にリポジトリが並ぶ。"""
    base = pathlib.Path(base)
    below = [] if is_repository(base) or not base.is_dir() else sorted(p for p in base.iterdir() if (p / ".git").exists())
    names = " ・ ".join(p.name for p in below)
    if arguments.get("repo"):
        asked = base / arguments["repo"]
        if asked.is_dir() and is_repository(asked):
            return [str(asked)]
        return f"リポジトリ「{arguments['repo']}」が見つからない" + (f"。あるのは {names}" if below else "")
    if len(below) > 1 and name not in EVERY:
        return f"リポジトリがいくつもあるので、どれかを repo で渡す（{names}）"
    return [str(p) for p in below] or [str(base)]


def call(name, arguments, run=subprocess.run):
    missing = [key for key in TOOLS[name]["inputSchema"]["required"] if key not in arguments]
    if missing:
        return failure(f"引数 {', '.join(missing)} が無い")
    args = command(name, arguments)
    if isinstance(args, str):
        return failure(args)
    folders = [folder()] if name in ("claim", "claims", "export") or name == "events" and not arguments.get("repo") else choose(name, arguments, folder())  # これらは、リポジトリを分けない
    if isinstance(folders, str):
        return failure(folders)
    try:
        results = [run([sys.executable, str(THREAD), *args], cwd=place, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace") for place in folders]
    except OSError as problem:
        return failure(f"thread.py を実行できない（{problem}）")
    texts = [(done.stdout + done.stderr).strip() or "（出力は無い）" for done in results]
    if len(folders) > 1:
        texts = [f"## {pathlib.Path(place).name}\n{text}" for place, text in zip(folders, texts)]
    return {"content": [{"type": "text", "text": "\n\n".join(texts)}], "isError": any(done.returncode for done in results)}


def failure(text):
    return {"content": [{"type": "text", "text": text}], "isError": True}


def load_sdk():
    """公式の MCP SDK（パッケージ名 mcp）を読む。読めなければ ImportError。

    このファイル（mcp.py）と名前が同じなので、mcp.py のあるフォルダが sys.path にあると、SDK でなくこのファイルが読まれる。
    そのフォルダを一時的に外して SDK を読む。読んだ後は、SDK の中の import は SDK のパッケージから探すので、sys.path を戻してよい。
    """
    loaded = sys.modules.get("mcp")
    if loaded is not None and hasattr(loaded, "__path__"):
        return
    sys.modules.pop("mcp", None)
    saved = list(sys.path)
    sys.path[:] = [entry for entry in saved if not (pathlib.Path(entry or ".") / "mcp.py").is_file()]
    try:
        import mcp.server.stdio  # noqa: F401
        import mcp.types  # noqa: F401
    finally:
        sys.path[:] = saved


def sdk_available():
    try:
        load_sdk()
    except ImportError:
        return False
    return True


def build_server():
    """ツールの一覧から、SDK の低レベルの Server を組み立てる。"""
    load_sdk()  # mcp の import より先に呼ぶ（このファイルでなく、SDK を読むため）
    from anyio import to_thread
    from mcp import MCPError
    from mcp.server import Server
    from mcp.types import INVALID_PARAMS, CallToolResult, ListToolsResult, Tool

    listed = [Tool.model_validate({"name": name, **tool}) for name, tool in TOOLS.items()]

    async def list_tools(ctx, params):
        return ListToolsResult(tools=listed)

    async def call_tool(ctx, params):
        if params.name not in TOOLS:
            raise MCPError(code=INVALID_PARAMS, message=f"ツール {params.name!r} は無い")
        # 時間のかかるツールが、ほかのツールを止めないように、呼び出しごとに別のスレッドで動かす
        result = await to_thread.run_sync(call, params.name, params.arguments or {})
        return CallToolResult.model_validate(result)

    return Server("agent-coordinator", version="1", on_list_tools=list_tools, on_call_tool=call_tool)


def serve():
    """stdio で動かす。標準入出力は SDK が UTF-8 で読み書きする（Windows の既定の cp932 によらない）。"""
    server = build_server()  # SDK もここで読む（mcp の import より先に）
    import anyio
    from mcp.server.stdio import stdio_server

    async def run():
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    anyio.run(run)
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、標準エラーなどを UTF-8 で書く（MCP のやり取りは SDK が UTF-8 にする）

    utf8.use()
    sys.exit(serve())
