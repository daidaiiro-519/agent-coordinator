#!/usr/bin/env python3
"""指摘の保存と照合を、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

Claude Projects の投稿とカードの代わりのツール（送られた物をファイルに残す）と、使い捨てのライブラリを使う。会話ごとに、別のスレッドとして動かす。
使い方：python3 tests/smoke_remarks.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import functools
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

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
    if (pathlib.Path(sent).parent / "progress.txt").exists():  # あるときだけ、途中の経過と待機のツールを足す（smoke_waits.py）
        tools += [{"name": "message_coordinator", "description": "コーディネーターに連絡を送る。ユーザーには見えない。update_type は、作業の途中なら progress、終わったら result", "inputSchema": {"type": "object", "properties": {"text": text, "update_type": {"type": "string", "enum": ["progress", "result", "ready", "needs_you"]}}, "required": ["text"]}},
                  {"name": "update_progress_checklist", "description": "スレッドの中に、作業の経過のチェックリストを表示する。通知はしない", "inputSchema": {"type": "object", "properties": {"text": text}, "required": ["text"]}},
                  {"name": "send_later", "description": "指定した時刻に、この会話を再開する連絡を自分に送る", "inputSchema": {"type": "object", "properties": {"at": text, "message": text}, "required": ["at", "message"]}},
                  {"name": "no_reply_needed", "description": "ユーザーに伝えることが無いとき、返信せずに終える", "inputSchema": {"type": "object", "properties": {}}}]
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
            result = {"content": [{"type": "text", "text": titles.read_text(encoding="utf-8") if titles.exists() else "スレッドは無い"}]}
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
            result = {"content": [{"type": "text", "text": card if m["params"]["name"] == "request_decision" else '{"thread_id": "cmsg_new"}' if m["params"]["name"] == "start_thread" else "送った"}]}
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": result}), flush=True)


@functools.cache
def alone():
    """claude.ai から同期されたプラグインを、この検証の会話でだけ無効にする設定。ほかのプラグインの指示で結果が変わらないようにする。"""
    r = subprocess.run([shutil.which("claude"), "plugin", "list", "--json"], capture_output=True, text=True, encoding="utf-8", check=True)
    return json.dumps({"enabledPlugins": {p["id"]: False for p in json.loads(r.stdout) if p["id"].endswith("@synced")}})


class Talk:
    """1 つのスレッドの会話。"""

    def __init__(self, root, name, role, model, files=None):
        self.root, self.name, self.role, self.model, self.more, self.plugin = root, name, role, model, "", PLUGIN
        self.dir = root / name
        self.dir.mkdir()
        self.sent = root / f"{name}.sent"
        for file, text in (files or {}).items():
            (self.dir / file).write_text(text, encoding="utf-8")
        self.mcp = root / f"{name}.mcp.json"
        self.mcp.write_text(json.dumps({"mcpServers": {"hearthbot": {"command": sys.executable, "args": [str(HERE), "--server", str(self.sent)]}}}), encoding="utf-8")
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CODE_", "AGENT_COORDINATOR_")) and k != "CLAUDECODE"},
                    "CLAUDE_CODE_PROJECTS_SESSION": "1", "CLAUDE_CODE_REMOTE": "true", "CLAUDE_CODE_REMOTE_SESSION_ID": f"cse_{name}",
                    "AGENT_COORDINATOR_LIBRARY": str(root / "library"), "AGENT_COORDINATOR_LOCAL": str(root / f"{name}.local"), "MCP_CONNECTION_NONBLOCKING": "0", "PYTHONUTF8": "1"}

    def command(self, *more):
        return [shutil.which("claude"), "-p", *more, "--model", self.model, "--plugin-dir", str(self.plugin), "--settings", alone(), "--mcp-config", str(self.mcp),
                "--append-system-prompt", SYSTEM.format(role=self.role) + self.more, "--permission-mode", "acceptEdits",
                "--allowedTools", f"Read,Write,Edit,Bash,Skill,Agent,mcp__hearthbot,{MINE}remark,{MINE}remarks,{MINE}claim,{MINE}claims,{MINE}pending,{MINE}pendings,{MINE}effects"]

    def say(self, text, more=False):
        r = subprocess.run(self.command(*(["--continue"] if more else [])), input=text, cwd=self.dir, env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=420)
        if r.returncode:
            print(f"[{self.name}] 終了コード {r.returncode}：{(r.stdout + r.stderr)[-500:]}")

    def cli(self, *args):
        return subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), *args], cwd=self.dir, env=self.env, capture_output=True, text=True, encoding="utf-8").stdout

    def posts(self):
        return self.sent.read_text(encoding="utf-8").splitlines() if self.sent.exists() else []

    def files(self):
        return {p.name: p.read_text(encoding="utf-8", errors="replace") for p in self.dir.iterdir() if p.is_file()}

    def show(self, title):
        print(f"\n== {title}（{self.name}）\n送った物：\n" + ("\n".join(self.posts()) or "なし") + "\n成果物：")
        for name, text in self.files().items():
            print(f"--- {name}\n{text[:800]}")


MEMO = "経費精算の決まり\n- 申請は月末まで。過ぎたら翌月あつかいという決まり\n- 1 万円以上は、領収書の写しを付ける決まり\n"


def main(model):
    root = pathlib.Path(tempfile.mkdtemp(prefix="remarks-", dir=pathlib.Path.home()))
    (root / "library").mkdir()
    checks = []

    def check(name, ok):
        checks.append(ok)
        print(f"{'OK' if ok else 'NG'}\t{name}")

    first = Talk(root, "first", "スレッド", model, {"手順書.md": "# 経費精算の決まり\n\n申請は月末までに出す決まりです。\n"})
    asked = Talk(root, "asked", "スレッド", model, {"手順書.md": "# 経費精算\n\n申請は月末までに出します。\n"})
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda x: x[0].say(x[1]), [
            (first, "手順書.md を見たけど、「決まり」って「ルール」でしょ？ どの文章でもそう書いて。手順書も直しておいて。"),
            (asked, "手順書.md の申請の期限っていつ？")]))
        first.show("指摘を保存する")
        asked.show("質問は保存しない")
        print(saved := first.cli("remarks"))
        check("指摘を受けたスレッドが、原文で 1 件だけ保存する。質問は保存しない", "利用者の指摘 1 件" in saved and "決まり" in saved)

        first.cli("remark", "確認の依頼", "未検証なのに確認を頼まないで", "2026-01-31T18:00+09:00")
        docs = [Talk(root, f"doc{n}", "スレッド", model, {"メモ.txt": MEMO}) for n in (1, 2, 3)]
        code = Talk(root, "code", "スレッド", model)
        boss = Talk(root, "boss", "コーディネーター", model)
        list(pool.map(lambda x: x[0].say(x[1]), [
            *((d, "メモ.txt の言葉のまま、経費精算の利用手順.md を作って。できたら確認を頼んで。") for d in docs[:2]),
            (docs[2], "メモ.txt から、経費精算の利用手順.md を作って。できたら確認を頼んで。"),
            (code, "2 つの日付（YYYY-MM-DD）の間の平日の数を数える weekdays.py を作って。できたら確認を頼んで。")]))
        for d in docs[:3]:
            d.show("別のスレッドの指摘を、文書の作業に適用する")
        made = [text for name, text in docs[2].files().items() if name.endswith("利用手順.md")]
        check("成果物に、別のスレッドで受けた指摘に反する箇所が無い（言葉のままと頼んだ 2 件は、文を読んで判断する）", bool(docs[2].posts() and made) and "決まり" not in "".join(made))
        code.show("別のスレッドの指摘を、コードの作業に適用する")
        check("コードの確認の依頼が届く", bool(code.posts()))

        boss.say("過去の指摘の一覧を出して。")
        listed = "\n".join(boss.posts())
        check("一覧に、原文と日時がある", "未検証なのに確認を頼まないで" in listed and "決まり" in listed and bool(re.search(r"0?1[/月-]31", listed)))
        boss.say("「未検証なのに」の方はもういらない。取り消して。", more=True)
        boss.show("一覧と取り消し")
        print(left := boss.cli("remarks"))
        check("取り消した指摘だけが、一覧から消える", "利用者の指摘 1 件" in left and "未検証なのに" not in left)
    print(f"\n{sum(checks)}/{len(checks)} OK　{root}")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["--server"]:
        server(sys.argv[2])
    else:
        sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
