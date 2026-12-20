#!/usr/bin/env python3
"""スレッドの操作（thread.py のコマンド）を、MCP の道具として出すサーバー（stdio、標準ライブラリだけ）。

道具とコマンドは、同じ名前で 1 対 1。道具は、thread.py を、会話の作業フォルダ（folder）で実行して、その出力を返す（失敗は isError）。
Codex は、シェルのコマンドをサンドボックスの中で実行するので、スレッドを扱う thread.py が動かない。MCP のサーバーは、サンドボックスの外で動く。
Claude Code の見張り（止まったら知らせが来る）は、thread.py wait を Monitor で動かす。道具の wait は、時間の上限があるコーディングエージェント（Codex）のための物。
Codex は、道具の呼び出しに会話の id（_meta の threadId）を付ける。それを CODEX_THREAD_ID として thread.py に渡し（置き場所が決まる）、その会話をコーディネーターとして記録する（Bash の hook が、thread.py のコマンドを見て行うことと同じ）。
標準出力には JSON-RPC の文だけを出す（1 行に 1 文）。
"""
import json, os, pathlib, subprocess, sys, tempfile, threading

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hooks"))
import role

THREAD = pathlib.Path(__file__).resolve().parent / "thread.py"
VERSIONS = ("2025-06-18", "2025-11-25")
WAIT_SECONDS = 240  # wait の道具が、1 回の呼び出しで待つ長さの既定。Codex は、道具の呼び出しを 300 秒で打ち切る（0.179.0 の実測）ので、それより短くする

NAME = {"type": "string", "description": "スレッドの名前（小文字の英数字とハイフン）"}
TEXT = {"type": "string"}


def spec(description, properties=None, required=()):
    return {"description": description, "inputSchema": {"type": "object", "properties": properties or {}, "required": list(required)}}


TOOLS = {
    "start": spec("スレッドを立てる", {
        "name": NAME, "request": {**TEXT, "description": "依頼文"},
        "model": {**TEXT, "description": "モデルの名前。渡さなければ、置き場所の既定のモデル"},
        "agent": {**TEXT, "description": "Claude Code のスレッドの Agent の名前（既定は agent-coordinator:thread）。Codex のスレッドには渡さない"},
        "place": {"type": "string", "enum": ["claude", "codex", "codex-cloud"], "description": "スレッドの置き場所。渡さなければ、今のコーディングエージェント"}},
        ["name", "request"]),
    "resume": spec("止まっているスレッドに、続きを頼む", {"name": NAME, "request": {**TEXT, "description": "続きの依頼"}}, ["name", "request"]),
    "follow": spec("続きの頼み方を 1 行で返す（先頭の語：start ・ wait ・ send ・ resume ・ new）", {"name": NAME}, ["name"]),
    "list": spec("このリポジトリのスレッドの一覧（名前 ・ 状態 ・ PR ・ 報告のファイルなど）を返す"),
    "wait": spec("スレッドが止まるのを待ち、「<名前> <状態>」を返す。seconds を過ぎても動いていれば「<名前> working」を返すので、もう一度呼ぶ", {
        "name": NAME, "seconds": {"type": "integer", "minimum": 1, "description": f"待つ長さ（秒）。既定は {WAIT_SECONDS}"}}, ["name"]),
    "merge": spec("承認 ・ 食い違い ・ チェックを確かめて、スレッドの PR をマージする", {
        "name": NAME, "approved": {"type": "boolean", "description": "人の承認が要る PR を、利用者が承認したあとに true"}}, ["name"]),
    "end": spec("スレッドを片づける", {"name": NAME}, ["name"]),
    "accept": spec("利用者の指摘を受け入れの一覧に足す（note）か、その番号の指摘を確かめ済みにして（done）、一覧の全部を返す", {
        "name": NAME, "note": {**TEXT, "description": "足す指摘"}, "done": {"type": "integer", "minimum": 0, "description": "確かめ済みにする指摘の番号"}}, ["name"]),
    "events": spec("このリポジトリの記録の新しい順の件数を、古い順に返す", {"count": {"type": "integer", "minimum": 1, "description": "件数。既定は 30"}}),
    "cost": spec("スレッドごとの実績（置き場所 ・ トークン ・ 費用の目安 ・ PR ・ 受け入れの指摘）を返す"),
    "sweep": spec("PR が MERGED か CLOSED のスレッドを片づける"),
    "keypoints": spec("プロジェクトの要点を返す。text を渡すと、要点をその全文に置き換える", {"text": {**TEXT, "description": "新しい要点の全文"}}),
}


def command(name, a, on_codex=False):
    """道具の引数から、thread.py の引数と、足す環境変数を作る。作れないときは、理由の文を返す。on_codex は、Codex の会話からの呼び出しか。"""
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
    if name == "events":
        return ["events", *([str(int(a["count"]))] if a.get("count") else [])], env
    return [name], env  # list ・ cost ・ sweep ・ keypoints（読む）


def session_env(meta):
    """Codex の会話の id を、CODEX_THREAD_ID にする。Codex でない呼び出しには、足さない。"""
    if isinstance(meta, dict) and "x-codex-turn-metadata" in meta and isinstance(meta.get("threadId"), str):
        return {"CODEX_THREAD_ID": meta["threadId"]}
    return {}


def folder(meta, env=None):
    """会話の作業フォルダ。プラグインのサーバーは、作業フォルダで起きるとは限らないので、コーディングエージェントが伝える場所を使う。

    Codex は、道具の呼び出しの _meta（x-codex-turn-metadata の workspaces）で、Claude Code は、環境変数 CLAUDE_PROJECT_DIR で伝える。どちらも無ければ、サーバーの作業フォルダ。"""
    env = os.environ if env is None else env
    turn = meta.get("x-codex-turn-metadata") if isinstance(meta, dict) else None
    if isinstance(turn, dict):
        spaces = turn.get("workspaces")
        return next(iter(spaces)) if isinstance(spaces, dict) and spaces else os.getcwd()
    return env.get("CLAUDE_PROJECT_DIR") or os.getcwd()


def call(name, arguments, meta, run=subprocess.run):
    missing = [key for key in TOOLS[name]["inputSchema"]["required"] if key not in arguments]
    if missing:
        return failure(f"引数 {', '.join(missing)} が無い")
    session = session_env(meta)
    args, env = command(name, arguments, bool(session))
    if isinstance(args, str):
        return failure(args)
    note = None
    try:
        if name == "keypoints" and "text" in arguments:
            note = tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False)
            note.write(arguments["text"])
            note.close()
            args = ["keypoints", note.name]
        if session and role.remember(session["CODEX_THREAD_ID"]):  # Codex のコーディネーターが決まった。終わったスレッドの片づけを、待たずに始める
            role.start_sweep(folder(meta), session["CODEX_THREAD_ID"])
        done = run([sys.executable, str(THREAD), *args], cwd=folder(meta), env={**os.environ, **session, **env},
                   stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as problem:
        return failure(f"thread.py を実行できない（{problem}）")
    finally:
        if note is not None:
            pathlib.Path(note.name).unlink(missing_ok=True)
    text = (done.stdout + done.stderr).strip() or "（出力は無い）"
    return {"content": [{"type": "text", "text": text}], "isError": done.returncode != 0}


def failure(text):
    return {"content": [{"type": "text", "text": text}], "isError": True}


LOCK = threading.Lock()


def send(message):
    with LOCK:
        sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def handle(message):
    method, request_id = message.get("method"), message.get("id")
    if request_id is None:
        return  # 通知には答えない
    params = message.get("params") or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        send({"jsonrpc": "2.0", "id": request_id, "result": {"protocolVersion": asked if asked in VERSIONS else VERSIONS[-1],
              "capabilities": {"tools": {}}, "serverInfo": {"name": "agent-coordinator", "version": "1"}}})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": request_id, "result": {}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": request_id, "result": {"tools": [{"name": name, **tool} for name, tool in TOOLS.items()]}})
    elif method == "tools/call":
        if params.get("name") not in TOOLS:
            send({"jsonrpc": "2.0", "id": request_id, "error": {"code": -32602, "message": f"道具 {params.get('name')!r} は無い"}})
            return
        # 待つ道具（wait）が、ほかの道具を止めないように、呼び出しごとに別のスレッドで動かす
        threading.Thread(target=lambda: send({"jsonrpc": "2.0", "id": request_id, "result": call(params["name"], params.get("arguments") or {}, params.get("_meta"))}), daemon=True).start()
    else:
        send({"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": f"メソッド {method!r} には応じない"}})


def serve(lines=None):
    for line in sys.stdin if lines is None else lines:
        line = line.strip()
        if not line:
            continue
        try:
            handle(json.loads(line))
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON として読めない"}})
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(serve())
