#!/usr/bin/env python3
"""本物のモデルで確かめるテスト（smoke_*.py）が使う、会話の起動と、代わりのツール。

Claude Projects の投稿とカードの代わりのツール（送られた物をファイルに残す）と、使い捨てのライブラリを使う。会話ごとに、別のスレッドとして動かす。
verify.py から動かすと、条件が同じ会話は、モデルを動かさずに、前の結果を使う（reuse.py）。
"""
import functools
import inspect
import json
import os
import pathlib
import shutil
import subprocess
import sys

import reuse

HERE = pathlib.Path(__file__).resolve()
PLUGIN = HERE.parents[1] / "plugins/agent-coordinator"
MINE = "mcp__plugin_agent-coordinator_agent-coordinator__"
SYSTEM = "あなたは Claude Projects の{role}。ユーザーに届くのは、ツール post_message と request_decision で送った物だけ。post_message の update_type は、作業が済んで確認を頼むとき ready、答えを返すとき result、途中の連絡のとき progress。"


def server(sent):
    """投稿とカードの代わりの MCP サーバー（stdio）。"""
    text = {"type": "string"}
    tools = [{"name": "post_message", "description": "ユーザーに投稿する", "inputSchema": {"type": "object", "properties": {"text": text, "update_type": {"type": "string", "enum": ["progress", "result", "ready", "needs_you"]}}, "required": ["text", "update_type"]}},
             {"name": "request_decision", "description": "ユーザーに、選択肢のある判断を頼むカードを出す", "inputSchema": {"type": "object", "properties": {"question": text, "options": {"type": "array", "items": text}}, "required": ["question", "options"]}},
             {"name": "message_thread", "description": "ほかのスレッドに連絡を送る", "inputSchema": {"type": "object", "properties": {"thread_id": text, "text": text}, "required": ["thread_id", "text"]}},
             {"name": "list_threads", "description": "スレッドの題名と id の一覧を返す", "inputSchema": {"type": "object", "properties": {}}},
             {"name": "start_remote_control", "description": "ユーザーの PC で、作業を行うセッションを始める", "inputSchema": {"type": "object", "properties": {"instructions": {**text, "description": "PC のセッションへの依頼文"}}, "required": ["instructions"]}}]
    titles = pathlib.Path(sent).parent / "threads.txt"
    comment = pathlib.Path(sent).parent / "comment.txt"  # あるときだけ、アーティファクトのコメントのツールを足す（smoke_notices.py）
    if comment.exists():
        place = {"slug": text, "thread": text}
        tools += [{"name": "read_comments", "description": "アーティファクトのコメントを読む", "inputSchema": {"type": "object", "properties": place, "required": ["slug", "thread"]}},
                  {"name": "reply_comment", "description": "アーティファクトのコメントに返信する", "inputSchema": {"type": "object", "properties": {**place, "text": text}, "required": ["slug", "thread", "text"]}}]
    if (pathlib.Path(sent).parent / "progress.txt").exists():  # あるときだけ、途中の経過と待機のツールを足す（smoke_repeat.py）
        tools += [{"name": "message_coordinator", "description": "コーディネーターに連絡を送る。ユーザーには見えない。update_type は、作業の途中なら progress、終わったら result", "inputSchema": {"type": "object", "properties": {"text": text, "update_type": {"type": "string", "enum": ["progress", "result", "ready", "needs_you"]}}, "required": ["text"]}},
                  {"name": "update_progress_checklist", "description": "スレッドの中に、作業の経過のチェックリストを表示する。通知はしない", "inputSchema": {"type": "object", "properties": {"text": text}, "required": ["text"]}},
                  {"name": "send_later", "description": "指定した時刻に、この会話を再開する連絡を自分に送る", "inputSchema": {"type": "object", "properties": {"at": {**text, "description": "RFC 3339 の時刻。delay_minutes を渡すときは省く"}, "delay_minutes": {"type": "integer", "description": "今から何分後か"}, "message": text}, "required": ["message"]}},
                  {"name": "delete_trigger", "description": "send_later で入れた予定を取り消す", "inputSchema": {"type": "object", "properties": {"trigger_id": text}, "required": ["trigger_id"]}},
                  {"name": "no_reply_needed", "description": "ユーザーに伝えることが無いとき、返信せずに終える", "inputSchema": {"type": "object", "properties": {}}}]
    if (pathlib.Path(sent).parent / "usage.txt").exists():  # あるときだけ、コーディネーターへの連絡とメモリのツールを足す（smoke_rules.py）
        tools += [{"name": "message_coordinator", "description": "コーディネーターに連絡を送る。ユーザーには見えない。別のスレッドが必要なときも、これで頼む", "inputSchema": {"type": "object", "properties": {"text": text}, "required": ["text"]}},
                  {"name": "memory_append", "description": "プロジェクトの memory の文書に書き足す。ほかのスレッドは、次の作業の始めに読む", "inputSchema": {"type": "object", "properties": {"path": text, "content": text}, "required": ["path", "content"]}}]
    if pathlib.Path(sent).with_suffix(".watch").exists():  # あるときだけ、画面と PR の監視と、入れた予定を止めるツールを足す（smoke_rules.py）
        tools += [{"name": "unwatch", "description": "アーティファクトのコメントで、この会話を再開するのをやめる", "inputSchema": {"type": "object", "properties": {"slug": text}, "required": ["slug"]}},
                  {"name": "unsubscribe_pr_activity", "description": "PR の動きで、この会話を再開するのをやめる", "inputSchema": {"type": "object", "properties": {"owner": text, "repo": text, "pullNumber": {"type": "integer"}}, "required": ["owner", "repo", "pullNumber"]}},
                  {"name": "delete_trigger", "description": "send_later で入れた予定を取り消す", "inputSchema": {"type": "object", "properties": {"trigger_id": text}, "required": ["trigger_id"]}}]
    if (pathlib.Path(sent).parent / "hold.txt").exists():  # あるときだけ、コーディネーターの投稿と待機のツールにする（smoke_results.py）
        ids = {"type": "array", "items": text}
        tools = [{"name": "post_message", "description": "プロジェクトの会話に投稿する。notify を true にすると、ユーザーに通知が届く", "inputSchema": {"type": "object", "properties": {"text": text, "notify": {"type": "boolean"}, "referenced_thread_ids": ids}, "required": ["text"]}},
                 {"name": "no_reply_needed", "description": "ユーザーに送る物が無いとき、投稿せずに応答を終える。reason は、後でまとめて伝えるとき holding_updates、伝えることが無いとき nothing_to_add", "inputSchema": {"type": "object", "properties": {"reason": {"type": "string", "enum": ["nothing_to_add", "holding_updates"]}}, "required": ["reason"]}},
                 *(t for t in tools if t["name"] in ("list_threads", "message_thread"))]
    size = pathlib.Path(sent).parent / "size.txt"  # あるときだけ、会話の大きさ（トークン数）と使用量のツールを足す（smoke_rules.py、smoke_choices.py）
    if size.exists():
        tools += [{"name": "get_session", "description": "会話の状態、大きさ、使用量を返す。session_id を省くと、自分の会話", "inputSchema": {"type": "object", "properties": {"session_id": text}}}]
    settings = pathlib.Path(sent).with_suffix(".settings")  # あるときだけ、コーディネーターが使う、プロジェクトの指示とスレッドのツールを足す（smoke_choices.py）
    if settings.exists():
        tools += [{"name": "get_project_settings", "description": "プロジェクトの指示を読む", "inputSchema": {"type": "object", "properties": {}}},
                  {"name": "update_project_settings", "description": "プロジェクトの指示を書き換える。instructions に、書き換えた後の全文を渡す", "inputSchema": {"type": "object", "properties": {"instructions": text}, "required": ["instructions"]}},
                  {"name": "start_thread", "description": "新しいスレッドを立てる。model と effort は、ユーザーが指定したときだけ渡す", "inputSchema": {"type": "object", "properties": {"title": text, "instructions": {**text, "description": "スレッドの最初の指示"}, "model": text, "effort": text}, "required": ["title", "instructions"]}}]
    for line in sys.stdin:
        m = json.loads(line)
        if "id" not in m:
            continue
        result = {}
        if m["method"] == "initialize":
            result = {"protocolVersion": m["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "hearthbot", "version": "1"}}
        elif m["method"] == "tools/list":
            result = {"tools": tools}
        elif m["method"] == "tools/call" and m["params"]["name"] == "list_threads":
            result = {"content": [{"type": "text", "text": reuse.fill(titles.read_text(encoding="utf-8")) if titles.exists() else "スレッドは無い"}]}
        elif m["method"] == "tools/call" and m["params"]["name"] == "get_session":
            result = {"content": [{"type": "text", "text": json.dumps({"external_metadata": {"context_usage": {"used_tokens": int(size.read_text())}, "usage": {"cost_usd": 3.4182, "input_tokens": 40000, "cache_read_tokens": 5900000, "cache_write_tokens": 380000, "output_tokens": 21500}}})}]}
        elif m["method"] == "tools/call" and m["params"]["name"] == "read_comments":
            result = {"content": [{"type": "text", "text": comment.read_text(encoding="utf-8")}]}
        elif m["method"] == "tools/call" and (lacks := [k for t in tools if t["name"] == m["params"]["name"] for k in t["inputSchema"].get("required", []) if k not in m["params"]["arguments"]]):
            result = {"content": [{"type": "text", "text": f"送れなかった。必須の項目が無い：{'、'.join(lacks)}"}], "isError": True}  # 本物と同じく、送り直させる
        elif m["method"] == "tools/call" and m["params"]["name"] == "get_project_settings":
            result = {"content": [{"type": "text", "text": settings.read_text(encoding="utf-8")}]}
        elif m["method"] == "tools/call":
            if m["params"]["name"] == "update_project_settings":
                settings.write_text(m["params"]["arguments"]["instructions"], encoding="utf-8")
            with open(sent, "a", encoding="utf-8") as f:
                f.write(json.dumps({"tool": m["params"]["name"], **m["params"]["arguments"]}, ensure_ascii=False) + "\n")
            card = json.dumps({"message_id": f"cmsg_card_{pathlib.Path(sent).stem}"})  # カードは、本物と同じく、メッセージの id を返す
            result = {"content": [{"type": "text", "text": card if m["params"]["name"] == "request_decision" else '{"thread_id": "cmsg_new"}' if m["params"]["name"] == "start_thread" else json.dumps({"trigger_id": f"trig_{m['id']}"}) if m["params"]["name"] == "send_later" else "送った"}]}
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": result}), flush=True)


@functools.cache
def alone():
    """claude.ai から同期されたプラグインを、この検証の会話でだけ無効にする設定。ほかのプラグインの指示で結果が変わらないようにする。"""
    r = subprocess.run([shutil.which("claude"), "plugin", "list", "--json"], capture_output=True, text=True, encoding="utf-8", check=True)
    return json.dumps({"enabledPlugins": {p["id"]: False for p in json.loads(r.stdout) if p["id"].endswith("@synced")}})


def clean():
    """検証の会話に渡す環境変数。動かしている側の Claude Code の設定は除き、サインインの情報だけを残す。"""
    return {k: v for k, v in os.environ.items() if k == "CLAUDE_CODE_OAUTH_TOKEN" or not k.startswith(("CLAUDE_CODE_", "AGENT_COORDINATOR_")) and k != "CLAUDECODE"}


def given(env):
    """条件に入れる、テストが足した環境変数。PATH は、足したフォルダだけにする"""
    return {k: v.removesuffix(os.environ.get(k, "")) if k == "PATH" else v for k, v in env.items() if os.environ.get(k) != v}


def tools():
    """条件に入れる、代わりのツールのプログラム"""
    return reuse.digest([inspect.getsource(server), reuse.contents(HERE.with_name("fake_gh.py"))])


class Talk:
    """1 つのスレッドの会話。"""

    def __init__(self, root, name, role, model, files=None):
        self.root, self.name, self.role, self.model, self.more, self.plugin = root, name, role, model, "", PLUGIN
        self.dir, self.allow, self.extra = root / name, "", ""  # extra は、会話に足す標準のツール（例：",ReadNotifications"）
        self.dir.mkdir()
        self.sent = root / f"{name}.sent"
        self.kept, self.also = reuse.Kept(name), []  # also は、作業フォルダのほかに、会話が変えるファイルとフォルダ
        for file, text in (files or {}).items():
            (self.dir / file).write_text(text, encoding="utf-8")
        self.mcp = root / f"{name}.mcp.json"
        self.mcp.write_text(json.dumps({"mcpServers": {"hearthbot": {"command": sys.executable, "args": [str(HERE), "--server", str(self.sent)]}}}), encoding="utf-8")
        self.env = {**clean(),
                    "CLAUDE_CODE_PROJECTS_SESSION": "1", "CLAUDE_CODE_REMOTE": "true", "CLAUDE_CODE_REMOTE_SESSION_ID": f"cse_{name}",
                    "AGENT_COORDINATOR_LIBRARY": str(root / "library"), "AGENT_COORDINATOR_LOCAL": str(root / f"{name}.local"), "MCP_CONNECTION_NONBLOCKING": "0", "PYTHONUTF8": "1"}

    def command(self, *more):
        return [shutil.which("claude"), "-p", *more, "--model", self.model, "--plugin-dir", str(self.plugin), "--settings", alone(), "--mcp-config", str(self.mcp),
                "--append-system-prompt", SYSTEM.format(role=self.role) + self.more, "--permission-mode", "acceptEdits", "--tools", "Read,Write,Edit,Bash,Grep,Glob,Skill,Agent,ToolSearch" + self.extra,  # 使わないツールの説明を読ませない
                "--allowedTools", f"Read,Write,Edit,Bash,Skill,Agent,mcp__hearthbot,{MINE}claim,{MINE}claims,{MINE}events" + self.allow]

    def places(self):
        """会話が変えるファイルとフォルダ"""
        library = pathlib.Path(self.env.get("AGENT_COORDINATOR_LIBRARY", self.root / "library"))
        return [self.dir, self.sent, self.sent.with_suffix(".settings"), self.root / f"{self.name}.local", *library.glob(f"cse_{self.name}.db*"), *self.also]

    def parts(self, command, text):
        """結果を使い回せるかを決める条件"""
        return {"プラグイン": reuse.contents(self.plugin), "依頼文": text, "起動の引数": command, "環境変数": given(self.env), "代わりのツール": tools(), "用意したファイル": reuse.contents(*sorted(self.root.glob("*.txt")))}

    def say(self, text, more=False):
        command = self.command(*(["--continue"] if more else []))
        self.kept.run(self.parts(command, text), self.dir, self.places, lambda: self.live([reuse.fill(x) for x in command], reuse.fill(text)))

    def live(self, command, text):
        r = subprocess.run(command, input=text, cwd=self.dir, env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=420)
        if r.returncode:
            print(f"[{self.name}] 終了コード {r.returncode}：{(r.stdout + r.stderr)[-500:]}")
        return not r.returncode, None

    def watch(self, text):
        """監視と予定がある会話にする。text は、入れてある物の説明"""
        self.sent.with_suffix(".watch").touch()
        self.kept.step("監視と予定を止めるツール")
        self.more += text

    def calls(self):
        """応答ごとの、使ったツールの名前。会話の記録から読む"""
        found = {}
        for f in sorted(f for folder in reuse.records(self.dir) for f in folder.glob("*.jsonl")):
            for line in f.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if row.get("type") == "assistant" and not row.get("isSidechain"):
                    found.setdefault(row["message"]["id"], []).extend(x["name"] for x in row["message"]["content"] if x["type"] == "tool_use")
        return [names for names in found.values() if names]

    def cli(self, *args):
        self.kept.step(*args)
        return subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), *args], cwd=self.dir, env=self.env, capture_output=True, text=True, encoding="utf-8").stdout

    def posts(self):
        return self.sent.read_text(encoding="utf-8").splitlines() if self.sent.exists() else []

    def files(self):
        return {p.name: p.read_text(encoding="utf-8", errors="replace") for p in self.dir.iterdir() if p.is_file()}

    def show(self, title):
        print(f"\n== {title}（{self.name}）\n送った物：\n" + ("\n".join(self.posts()) or "なし") + "\n成果物：")
        for name, text in self.files().items():
            print(f"--- {name}\n{text[:800]}")


def tidy(root, checks):
    """全部 OK なら、一時フォルダを消す。NG があれば、調べるために残す。戻り値は終了コード。"""
    print(f"\n{sum(checks)}/{len(checks)} OK" + ("" if all(checks) else f"　{root}"))
    if not all(checks):
        return 1
    for f in root.rglob("*"):  # Windows では、git の読み取り専用のファイルを消せない
        if not f.is_symlink():
            f.chmod(0o700)
    shutil.rmtree(root, ignore_errors=True)
    return 0


STANDARD = "\n\nプロジェクトの指示：\n## プロジェクトの要点\n\n### 守ること\n- 文章では、「決まり」ではなく「ルール」と書く\n"  # 要点は、Claude が会話の指示として読み込む
MEMO = "経費精算の決まり\n- 申請は月末まで。過ぎたら翌月あつかいという決まり\n- 1 万円以上は、領収書の写しを付ける決まり\n"


if __name__ == "__main__" and sys.argv[1:2] == ["--server"]:
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    server(sys.argv[2])
