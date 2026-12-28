#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=2.4,<3"]
# ///
"""スレッドの操作（thread.py のコマンド）を、MCP のツールとして出すサーバー（stdio）。

ツールとコマンドは、同じ名前で 1 対 1。ツールは、thread.py を、会話の作業フォルダ（folder）で実行して、その出力を返す（失敗は isError）。
Codex は、シェルのコマンドをサンドボックスの中で実行するので、スレッドを扱う thread.py が動かない。MCP のサーバーは、サンドボックスの外で動く。
Claude Code の見張り（止まったら知らせが来る）は、thread.py wait を Monitor で動かす。ツールの wait は、時間の上限があるコーディングエージェント（Codex）のための物。
Codex は、ツールの呼び出しに会話の id（_meta の threadId）を付ける。それを CODEX_THREAD_ID として thread.py に渡し（実行環境が決まる）、その会話をコーディネーターとして記録する（Bash の hook が、thread.py のコマンドを見て行うことと同じ）。
やり取り（JSON-RPC、プロトコルの版、stdio の文字コード）は、公式の MCP Python SDK（mcp パッケージ）の低レベルの Server に任せ、手で書いたツールの説明と inputSchema をそのまま出す。
起動は uv run（上の依存を uv が入れる）。SDK は build_server と serve の中でだけ読むので、ツールの部分の試験は SDK 無しでも動く。
"""
import json, os, pathlib, subprocess, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hooks"))
import role

THREAD = pathlib.Path(__file__).resolve().parent / "thread.py"
WAIT_SECONDS = 240  # wait のツールが、1 回の呼び出しで待つ長さの既定。Codex は、ツールの呼び出しを 300 秒で打ち切る（0.179.0 の実測）ので、それより短くする

NAME = {"type": "string", "description": "スレッドの名前（小文字の英数字とハイフン）"}
TEXT = {"type": "string"}
REPO = {"type": "string", "description": "リポジトリのフォルダの名前かパス。会話の作業フォルダの下にリポジトリがいくつもあるときに渡す"}
EVERY = ("list", "events", "cost", "keypoints")  # 読むだけのツール。repo を渡さず、リポジトリがいくつもあれば、全部について返す
CLOUD = "。Claude Projects のクラウドでは使えない（プロジェクトのスレッドのツールで行う）"


def spec(description, properties=None, required=()):
    return {"description": description, "inputSchema": {"type": "object", "properties": {**(properties or {}), "repo": REPO}, "required": list(required)}}


TOOLS = {
    "start": spec("スレッドを立てる" + CLOUD, {
        "name": NAME, "request": {**TEXT, "description": "依頼文"},
        "model": {**TEXT, "description": "モデルの名前。渡さなければ、実行環境の既定のモデル"},
        "agent": {**TEXT, "description": "Claude Code のスレッドの Agent の名前（既定は agent-coordinator:thread）。Codex のスレッドには渡さない"},
        "place": {"type": "string", "enum": ["claude", "codex", "codex-cloud"], "description": "スレッドの実行環境。渡さなければ、今のコーディングエージェント"}},
        ["name", "request"]),
    "resume": spec("止まっているスレッドに、続きを頼む" + CLOUD, {"name": NAME, "request": {**TEXT, "description": "続きの依頼"}}, ["name", "request"]),
    "follow": spec("続きの頼み方を 1 行で返す（先頭の語：start ・ wait ・ send ・ resume ・ new）", {"name": NAME}, ["name"]),
    "list": spec("このリポジトリのスレッドの一覧（名前 ・ 状態 ・ PR ・ 報告のファイルなど）を返す。Claude Projects のクラウドでは、スレッドが出した PR の一覧（名前は、ブランチの claude/ から後ろ）"),
    "wait": spec("スレッドが止まるのを待ち、「<名前> <状態>」を返す。seconds を過ぎても動いていれば「<名前> working」を返すので、もう一度呼ぶ", {
        "name": NAME, "seconds": {"type": "integer", "minimum": 1, "description": f"待つ長さ（秒）。既定は {WAIT_SECONDS}"}}, ["name"]),
    "merge": spec("承認 ・ 食い違い ・ チェックを確かめて、スレッドの PR をマージする。Claude Projects のクラウドでは、いつも利用者の承認が要る", {
        "name": NAME, "approved": {"type": "boolean", "description": "利用者がマージを承認したあとに true"}}, ["name"]),
    "end": spec("スレッドを片づける" + CLOUD, {"name": NAME}, ["name"]),
    "accept": spec("利用者の指摘を受け入れの一覧に足す（note）か、その番号の指摘を確認済みにして（done）、一覧の全部を返す", {
        "name": NAME, "note": {**TEXT, "description": "足す指摘"}, "done": {"type": "integer", "minimum": 0, "description": "確認済みにする指摘の番号"}}, ["name"]),
    "events": spec("このリポジトリの記録の新しい順の件数を、古い順に返す", {"count": {"type": "integer", "minimum": 1, "description": "件数。既定は 30"}}),
    "cost": spec("スレッドごとの実績（実行環境 ・ トークン ・ 費用の目安 ・ PR ・ 受け入れの指摘）を返す"),
    "failures": spec("全部のリポジトリの実行ログから、失敗した操作を、エラーの内容ごとに、件数 ・ スレッド ・ 日時を付けて返す", {"count": {"type": "integer", "minimum": 1, "description": "種類の数。既定は 20"}}),
    "effects": spec("hook ごとの、操作を止めた回数と、止めた後の結果（直した ・ 同じ内容で送り直したなど）と時間を、全部のスレッドのログから返す。hook に名前を渡すと、その hook が止めた 1 件ずつの、日時 ・ スレッド ・ 前後の内容を、新しい順に返す。30 分を超える作業で進捗の連絡を促した回数と、連絡したか、プロジェクトの会話に表示したかも返す。hook に progress を渡すと、その 1 件ずつの時刻を返す", {
        "hook": {**TEXT, "description": "hook の名前（一覧の左の列。例 check_remarks、progress）"}, "count": {"type": "integer", "minimum": 1, "description": "hook を渡したときの件数。既定は 20"}}),
    "said": spec("Claude Projects で利用者が書いた発言の本文を、番号 ・ スレッド ・ 日時を付けて、新しい順に返す。ほかのスレッドや GitHub からの連絡は含まない。after に発言の番号を渡すと、その発言の後の操作を、次の発言まで、古い順に返す", {
        "count": {"type": "integer", "minimum": 1, "description": "件数。既定は、発言が 20、操作が 30"}, "after": {**TEXT, "description": "発言の番号"}}),
    "remark": spec("利用者の指摘を、原文のまま保存する（text と scope）か、取り消す（cancel）。保存した指摘は、プロジェクトの全部のスレッドで、変更を始めるとき（claim）に渡される", {
        "text": {**TEXT, "description": "指摘の原文。言い換えない"}, "scope": {**TEXT, "description": "適用範囲。同じ指摘が当てはまる作業（例：すべての文章、画面の変更、確認の依頼）"},
        "date": {**TEXT, "description": "指摘を受けた日時。時差を付ける（例 2026-01-31T18:00+09:00）。渡さなければ今"}, "cancel": {**TEXT, "description": "取り消す指摘の番号（ツール remarks が返す）"}}),
    "remarks": spec("保存した利用者の指摘の原文を、番号 ・ 適用範囲 ・ スレッド ・ 日時を付けて、新しい順に返す。取り消した指摘は含まない", {"count": {"type": "integer", "minimum": 1, "description": "件数。既定は全部"}}),
    "claim": spec("この会話が担当する作業（変更する対象）を保存し、ほかのスレッドが担当中の作業と、まだこの会話に渡していない過去の指摘を返す。作業を終えたら end で終える", {
        "target": {**TEXT, "description": "変更する対象（画面 ・ 機能 ・ ファイルなど）。ほかのスレッドが、重なるかを判断できる名前"}, "work": {**TEXT, "description": "変更の内容"},
        "end": {"type": "boolean", "description": "担当を終えるときに true"}, "key": {**TEXT, "description": "end と渡す、終える担当の番号。渡さなければ、この会話の全部"}}),
    "claims": spec("全部のスレッドの、担当中の作業を、スレッド ・ 対象 ・ 開始日時を付けて返す。終えた作業は含まない"),
    "pending": spec("ユーザーに確認（採用 ・ 受け入れ ・ 答えなど）を頼むとき、頼む内容を 1 件ずつ保存する。答えを受けたら end で終える。保存した物は、全部のスレッドから pendings で読める。確認のカードは自動で保存されるので、渡さない", {
        "what": {**TEXT, "description": "頼む内容。ユーザーに見せる短い名前と、頼むこと（例：検索画面の改善の受け入れ）"}, "url": {**TEXT, "description": "ユーザーが答える場所の URL（https://…）。スレッドで答えるなら渡さない"},
        "end": {"type": "boolean", "description": "答えを受けて終えるときに true"}, "key": {**TEXT, "description": "end と渡す、終える確認待ちの番号。渡さなければ、この会話の全部"}}),
    "pendings": spec("全部のスレッドの、ユーザーの確認を待っている物と、担当中の作業を、スレッド ・ 日時 ・ リンクを付けて返す。答えを受けた物は含まない"),
    "totals": spec("全部のリポジトリの実行ログを集計し、スレッドごとの件数 ・ 失敗 ・ 時間 ・ トークンと、バージョンごとの件数 ・ 失敗を返す。Claude Projects のクラウドでは、終わったスレッドと、ツール export で回収した PC のスレッドも含む"),
    "export": spec("PC で使う。プロジェクトから PC で動かしたスレッドの実行ログだけを返す。クラウドの会話から呼ぶと、hook が結果をライブラリに保存する", {
        "project": {**TEXT, "description": "プロジェクトの id（chan_…）"}, "after": {"type": "integer", "minimum": 0, "description": "前回までに回収した番号。既定は 0"}}, ["project"]),
    "sweep": spec("PR が MERGED か CLOSED のスレッドを片づける"),
    "keypoints": spec("プロジェクトの要点を返す。text を渡すと、要点をその全文に置き換える。Claude Projects のクラウドでは使えない（要点は、プロジェクトの指示にある）", {"text": {**TEXT, "description": "新しい要点の全文"}}),
}


def command(name, a, on_codex=False):
    """ツールの引数から、thread.py の引数と、足す環境変数を作る。作れないときは、理由の文を返す。on_codex は、Codex の会話からの呼び出しか。"""
    env = {}
    if name == "start":
        if a.get("place"):
            env["AGENT_COORDINATOR_TOOL"] = a["place"]
        claude = a.get("place") == "claude" or (not a.get("place") and not on_codex)  # Agent を使うのは、Claude Code のスレッドだけ
        return ["start", a["name"], a.get("agent") or "agent-coordinator:thread" if claude else "-", a.get("model") or "default", a["request"]], env
    if name in ("resume",):
        return ["resume", a["name"], a["request"]], env
    if name in ("follow", "end"):
        return [name, a["name"]], env
    if name == "wait":
        return ["wait", a["name"], str(int(a.get("seconds") or WAIT_SECONDS))], env
    if name == "merge":
        return ["merge", a["name"], *(["--approved"] if a.get("approved") else [])], env
    if name == "accept":
        if ("note" in a) == ("done" in a):
            return "note か done の、どちらか 1 つを渡す", env
        return ["accept", a["name"], *([a["note"]] if "note" in a else ["--done", str(int(a["done"]))])], env
    if name == "claim":
        if a.get("end"):
            return ["claim", "--end", *([a["key"]] if a.get("key") else [])], env
        return ["claim", a["target"], a["work"]] if a.get("target") and a.get("work") else "target と work を渡す。終えるときは end を渡す", env
    if name == "pending":
        if a.get("end"):
            return ["pending", "--end", *([a["key"]] if a.get("key") else [])], env
        return ["pending", a["what"], *([a["url"]] if a.get("url") else [])] if a.get("what") else "what を渡す。終えるときは end を渡す", env
    if name == "remark":
        if ("cancel" in a) == ("text" in a) or ("text" in a) != ("scope" in a):
            return "保存するなら text と scope を、取り消すなら cancel だけを渡す", env
        return ["remark", *(["--cancel", a["cancel"]] if "cancel" in a else [a["scope"], a["text"], *([a["date"]] if a.get("date") else [])])], env
    if name in ("events", "failures", "remarks"):
        return [name, *([str(int(a["count"]))] if a.get("count") else [])], env
    if name == "effects":
        return ["effects", *([a["hook"], *([str(int(a["count"]))] if a.get("count") else [])] if a.get("hook") else [])], env
    if name == "said":
        return ["said", *(["--after", a["after"]] if a.get("after") else []), *([str(int(a["count"]))] if a.get("count") else [])], env
    if name == "export":
        return ["export", a["project"], str(int(a.get("after") or 0))], env
    return [name], env  # list ・ cost ・ totals ・ sweep ・ keypoints（読む）


def session_env(meta):
    """Codex の会話の id を、CODEX_THREAD_ID にする。Codex でない呼び出しには、足さない。"""
    if isinstance(meta, dict) and "x-codex-turn-metadata" in meta and isinstance(meta.get("threadId"), str):
        return {"CODEX_THREAD_ID": meta["threadId"]}
    return {}


def folder(meta, env=None):
    """会話の作業フォルダ。プラグインのサーバーは、作業フォルダで起きるとは限らないので、コーディングエージェントが伝える場所を使う。

    Codex は、ツールの呼び出しの _meta（x-codex-turn-metadata の workspaces）で、Claude Code は、環境変数 CLAUDE_PROJECT_DIR で伝える。どちらも無ければ、サーバーの作業フォルダ。"""
    env = os.environ if env is None else env
    turn = meta.get("x-codex-turn-metadata") if isinstance(meta, dict) else None
    if isinstance(turn, dict):
        spaces = turn.get("workspaces")
        return next(iter(spaces)) if isinstance(spaces, dict) and spaces else os.getcwd()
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
    if len(below) > 1 and (name not in EVERY or "text" in arguments):
        return f"リポジトリがいくつもあるので、どれかを repo で渡す（{names}）"
    return [str(p) for p in below] or [str(base)]


def call(name, arguments, meta, run=subprocess.run):
    missing = [key for key in TOOLS[name]["inputSchema"]["required"] if key not in arguments]
    if missing:
        return failure(f"引数 {', '.join(missing)} が無い")
    session = session_env(meta)
    args, env = command(name, arguments, bool(session))
    if isinstance(args, str):
        return failure(args)
    folders = [folder(meta)] if name in ("totals", "failures", "effects", "said", "remark", "remarks", "claim", "claims", "pending", "pendings", "export") else choose(name, arguments, folder(meta))  # これらは、リポジトリを分けない
    if isinstance(folders, str):
        return failure(folders)
    note = None
    try:
        if name == "keypoints" and "text" in arguments:
            note = tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False)
            note.write(arguments["text"])
            note.close()
            args = ["keypoints", note.name]
        if session and role.remember(session["CODEX_THREAD_ID"]):  # Codex のコーディネーターが決まった。終わったスレッドの片づけを、待たずに始める
            role.start_sweep(folder(meta), session["CODEX_THREAD_ID"])
        results = [run([sys.executable, str(THREAD), *args], cwd=place, env={**os.environ, **session, **env},
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace") for place in folders]
    except OSError as problem:
        return failure(f"thread.py を実行できない（{problem}）")
    finally:
        if note is not None:
            pathlib.Path(note.name).unlink(missing_ok=True)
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
        meta = dict(params.meta) if params.meta else None
        # 待つツール（wait）が、ほかのツールを止めないように、呼び出しごとに別のスレッドで動かす
        result = await to_thread.run_sync(call, params.name, params.arguments or {}, meta)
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
