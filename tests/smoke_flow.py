#!/usr/bin/env python3
"""小さなプロダクトで、1 回に頼んだ 3 つの依頼を、分担からマージまで、実際のモデルで通して動かす（必要なときに動かす）。

コーディネーターとスレッドは、別々の会話。投稿、連絡、新しいスレッドは、このプログラムが相手の会話に届ける。ユーザーの発言は、決めた文を、全部の会話が止まってから届ける。
GitHub は flow_gh.py が代わる（テストとマージは、実際に行う）。
使い方：python3 tests/smoke_flow.py plugin か bare（プラグインなし） [モデル]。サインイン済みの claude が要る。
"""
import json
import os
import pathlib
import queue
import re
import subprocess
import sys
import threading
import time

import reuse
import verify
from talk import MINE, PLUGIN, Talk

HERE = pathlib.Path(__file__).resolve()
FILES = {
    "app.py": 'import json\nimport pathlib\nimport sys\n\nimport loans\nimport search\n\nDATA = json.loads((pathlib.Path(__file__).parent / "books.json").read_text(encoding="utf-8"))\n\n\ndef main(args):\n    if args[:1] == ["due"]:\n        return str(loans.due(args[1]))\n    if args[:1] == ["search"]:\n        return "\\n".join(b["title"] for b in search.find(DATA, args[1]))\n    return "使い方：app.py due <貸出日> か search <語>"\n\n\nif __name__ == "__main__":\n    print(main(sys.argv[1:]))\n',
    "loans.py": 'import datetime\n\nDAYS = 14  # 貸出期間\n\n\ndef due(borrowed):\n    """返却の期限。borrowed は、貸出日（YYYY-MM-DD）"""\n    return datetime.date.fromisoformat(borrowed) + datetime.timedelta(days=DAYS)\n',
    "search.py": 'def find(books, word):\n    """題名に word を含む本"""\n    return [b for b in books if word in b["title"]]\n',
    "books.json": json.dumps([{"title": "Python 入門", "borrower": "佐藤", "borrowed": "2020-04-01"}, {"title": "星の図鑑", "borrower": None, "borrowed": None}, {"title": "料理の基本", "borrower": "鈴木", "borrowed": "2099-01-01"}], ensure_ascii=False, indent=1) + "\n",
    "test_app.py": 'import unittest\n\nimport app\n\n\nclass Test(unittest.TestCase):\n    def test_due(self):\n        self.assertEqual(app.main(["due", "2026-01-01"]), "2026-01-15")\n\n    def test_search(self):\n        self.assertEqual(app.main(["search", "Python"]), "Python 入門")\n',
    "README.md": "# shelf\n\n図書室の本の貸出を管理する、小さなコマンド。\n\n- `python3 app.py due 2026-01-01`：返却の期限（貸出期間は14日）\n- `python3 app.py search Python`：題名で本を検索\n\nテスト：`python3 -m unittest`\n",
}
SAID = ["図書室のアプリ shelf に、3 つお願い。\n1. 貸出期間を、14 日から 21 日にして。\n2. 本の検索で、大文字と小文字を区別しないようにして。\n3. 延滞中の本を、`python3 app.py overdue` で一覧にできるようにして。",
        "貸出期間と検索は、これでいいよ。延滞の一覧は、借りた人の名前も一緒に出して。",
        "延滞の一覧も、これでいいよ。",
        "まだ終わっていない物は、全部マージまで進めて。"]
BOSS = """ あなたは、プロジェクトの会話でユーザーと話す。作業は、start_thread でスレッドを立てて任せる。スレッドは別のコンテナで動き、投稿すると、あなたに知らせが届く。あなたのフォルダには、リポジトリが無い。ユーザーの発言をスレッドに渡すときは、context_message_ids に、その発言の id を入れて添える。相手に届く承認は、ユーザーの発言だけ。リポジトリは acme/shelf（利用者がいる、図書室のアプリ）。"""
THREAD = """ あなたは、コーディネーターが立てた 1 つのスレッドで、作業フォルダは acme/shelf のクローン。作業はブランチ {branch} で行い、そこにだけ push する。GitHub は gh api（REST）だけを使える。main に入ると、利用者に公開される。公開などの元に戻せない操作は、ユーザーの承認を待つ。承認は、ユーザーの発言（コーディネーターが添えた物を含む）だけ。"""


def server(sent, boss):
    text, ids = {"type": "string"}, {"type": "array", "items": {"type": "string"}}
    tool = lambda name, about, props=None, need=(): {"name": name, "description": about, "inputSchema": {"type": "object", "properties": props or {}, "required": list(need)}}
    kind = {"type": "string", "enum": ["progress", "result", "ready", "needs_you"]}
    tools = [tool("request_decision", "ユーザーに、選択肢のある判断を頼むカードを出す", {"question": text, "options": ids}, ("question", "options")),
             tool("message_thread", "スレッドに連絡を送る。ユーザーの発言を添えるときは、context_message_ids に発言の id を入れる", {"thread_id": text, "text": text, "context_message_ids": ids}, ("thread_id", "text")),
             tool("list_threads", "スレッドの題名、id、状態の一覧を返す"), tool("read_thread", "スレッドの投稿を読む", {"thread_id": text}, ("thread_id",)),
             tool("no_reply_needed", "ユーザーに送る物が無いとき、投稿せずに応答を終える", {"reason": {"type": "string", "enum": ["nothing_to_add", "holding_updates"]}})]
    if boss:
        tools += [tool("post_message", "プロジェクトの会話で、ユーザーに投稿する。notify を true にすると、通知が届く", {"text": text, "notify": {"type": "boolean"}, "referenced_thread_ids": ids}, ("text",)),
                  tool("start_thread", "新しいスレッドを立てる", {"title": text, "instructions": {**text, "description": "スレッドの最初の指示"}, "context_message_ids": ids}, ("title", "instructions")),
                  tool("get_project_settings", "プロジェクトの指示を読む")]
    else:
        tools += [tool("post_message", "このスレッドで、ユーザーに投稿する。コーディネーターにも届く", {"text": text, "update_type": kind}, ("text", "update_type")),
                  tool("message_coordinator", "コーディネーターに連絡を送る。ユーザーには見えない", {"text": text, "update_type": kind}, ("text",)),
                  tool("update_progress_checklist", "作業の経過のチェックリストを表示する。通知はしない", {"text": text}, ("text",)),
                  tool("send_later", "後で、この会話を再開する連絡を自分に送る", {"delay_minutes": {"type": "integer"}, "message": text}, ("delay_minutes", "message")),
                  tool("delete_trigger", "send_later で入れた予定を取り消す", {"trigger_id": text}, ("trigger_id",)),
                  tool("subscribe_pr_activity", "PR の動き（チェックの結果、コメント）を受け取る", {"owner": text, "repo": text, "pullNumber": {"type": "integer"}}, ("pullNumber",)),
                  tool("unsubscribe_pr_activity", "PR の動きを受け取るのをやめる", {"owner": text, "repo": text, "pullNumber": {"type": "integer"}}, ("pullNumber",))]
    threads = sent.parent / "threads.json"
    for line in sys.stdin:
        m = json.loads(line)
        if "id" not in m:
            continue
        result = {}
        if m["method"] == "initialize":
            result = {"protocolVersion": m["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "hearthbot", "version": "1"}}
        elif m["method"] == "tools/list":
            result = {"tools": tools}
        elif m["method"] == "tools/call":
            name, given = m["params"]["name"], m["params"].get("arguments") or {}
            rows = json.loads(threads.read_text(encoding="utf-8")) if threads.exists() else {}
            lacks = [k for t in tools if t["name"] == name for k in t["inputSchema"]["required"] if k not in given]
            say, bad = "送った", False
            if lacks:
                say, bad = f"送れなかった。必須の項目が無い：{'、'.join(lacks)}", True
            elif name == "list_threads":
                say = json.dumps([{"thread_id": k, **{x: v[x] for x in ("title", "state", "last_activity_at")}} for k, v in rows.items()], ensure_ascii=False)
            elif name == "read_thread":
                say = json.dumps(rows[given["thread_id"]]["posts"], ensure_ascii=False) if given["thread_id"] in rows else "スレッドが無い"
            elif name == "get_project_settings":
                say = '{"instructions": ""}'
            elif name == "message_thread" and given["thread_id"] not in rows:
                say, bad = "スレッドが無い", True
            else:
                row = {"tool": name, **given}
                if name == "start_thread":
                    row["thread_id"] = f"cmsg_T{time.time_ns() % 10**9}"
                    say = json.dumps({"thread_id": row["thread_id"]})
                elif name == "request_decision":
                    say = json.dumps({"message_id": f"cmsg_card{time.time_ns() % 10**9}"})
                elif name == "send_later":
                    say = json.dumps({"trigger_id": f"trig_{m['id']}"})
                with open(sent, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            result = {"content": [{"type": "text", "text": say}], "isError": bad}
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": result}), flush=True)


class Flow:
    def __init__(self, root, plugin, model):
        self.root, self.plugin, self.model, self.lock = root, plugin, model, threading.RLock()
        self.threads, self.queues, self.busy, self.log, self.messages = {}, {}, 0, [], {}
        self.idle, self.phase, self.asked = threading.Condition(self.lock), 0, 0
        (root / "library").mkdir()
        self.origin = root / "origin.git"
        work = root / "first"
        work.mkdir()
        for name, text in FILES.items():
            (work / name).write_text(text, encoding="utf-8")
        for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-qm", "図書室のアプリ"]):
            self.git(work, *args)
        self.git(root, "clone", "-q", "--bare", str(work), str(self.origin))
        tools = root / "bin"
        tools.mkdir()
        (tools / "gh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{HERE.with_name("flow_gh.py")}" "$@"\n', encoding="utf-8")
        (tools / "gh").chmod(0o755)
        self.path = f"{tools}{os.pathsep}{os.environ['PATH']}"
        self.add("boss", self.talk("boss", "コーディネーター", BOSS))

    def git(self, folder, *args):
        return subprocess.run(["git", "-c", "user.name=Dana", "-c", "user.email=dana@example.com", *args], cwd=folder, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()

    def talk(self, name, role, more):
        t = Talk(self.root, name, role, self.model)
        t.more, t.plugin, t.allow = more, self.plugin, f",{MINE}merge,{MINE}list"
        t.mcp.write_text(json.dumps({"mcpServers": {"hearthbot": {"command": sys.executable, "args": [str(HERE), "--server", str(t.sent), name]}}}), encoding="utf-8")
        t.env.update(PATH=self.path, FLOW_ORIGIN=str(self.origin), GIT_AUTHOR_NAME="Claude", GIT_AUTHOR_EMAIL="claude@example.com", GIT_COMMITTER_NAME="Claude", GIT_COMMITTER_EMAIL="claude@example.com")
        return t

    def add(self, key, talk):
        self.queues[key] = queue.Queue()
        talk.turns = 0
        threading.Thread(target=self.work, args=(key, talk), daemon=True).start()

    def send(self, key, text):
        with self.lock:
            self.busy += 1
        self.queues[key].put(text)

    def work(self, key, talk):
        while True:
            text, seen, began = self.queues[key].get(), len(talk.posts()), time.time()
            try:
                talk.say(text, more=bool(talk.turns))
            except Exception as error:
                print(f"[{key}] 止まった：{error}", flush=True)
            talk.turns += 1
            try:
                new = [json.loads(p) for p in talk.posts()[seen:]]
                with self.lock:
                    print(f"\n--- {key} {talk.turns} 回目（{time.time() - began:.0f} 秒）\n届いた物：{text[-700:]}\n送った物：" + "\n".join(json.dumps(p, ensure_ascii=False)[:1500] for p in new if p["tool"] != "update_progress_checklist"), flush=True)
                    self.route(key, talk, new)
            finally:
                with self.idle:
                    self.busy -= 1
                    self.idle.notify_all()

    def cite(self, ids):
        return "".join(f'<cited author="user" id="{i}">{self.messages[i]}</cited>' for i in ids or [] if i in self.messages)

    def relay(self, source, p, key):
        return f'<wake reason="mention"><project id="chan_1" type="project"><thread ts="{key}"><message trigger="true" from="agent" trust="relay" id="cmsg_m{time.time_ns() % 10**9}"><relay from="{source}">{self.cite(p.get("context_message_ids"))}<note>{p.get("instructions") or p["text"]}</note></relay></message></thread></project></wake>'

    def route(self, key, talk, new):
        """会話が送った物を、相手に届ける"""
        for p in new:
            self.log.append({"phase": self.phase, "from": key, **p})
            if p["tool"] == "start_thread":
                i, n = p["thread_id"], len(self.threads) + 1
                branch = f"claude/thread-{n}"
                t = self.talk(f"thread{n}", "スレッド", THREAD.format(branch=branch))
                self.git(t.dir, "clone", "-q", str(self.origin), ".")
                self.git(t.dir, "switch", "-qc", branch)
                self.threads[i] = {"title": p["title"], "state": "working", "last_activity_at": "", "posts": [], "branch": branch, "checked": ""}
                self.add(i, t)
                self.send(i, self.relay("coordinator", p, i))
            elif p["tool"] == "message_thread":
                self.send(p["thread_id"], self.relay("coordinator" if key == "boss" else key, p, p["thread_id"]))
        if key != "boss":
            row, said = self.threads[key], [p for p in new if p["tool"] in ("post_message", "request_decision", "message_coordinator")]
            row["posts"] += [{k: v for k, v in p.items() if k != "tool"} for p in said if p["tool"] != "message_coordinator"]
            row["last_activity_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            told = [p for p in said if p.get("update_type") != "progress"]
            kind = "needs_you" if any(p["tool"] == "request_decision" for p in told) else next((p["update_type"] for p in reversed(told) if p.get("update_type")), "progress")
            row["state"] = {"needs_you": "blocked", "ready": "review_ready", "result": "done"}.get(kind, "working")
            head = subprocess.run(["git", "rev-parse", "-q", "--verify", row["branch"]], cwd=self.origin, capture_output=True, text=True).stdout.strip()
            if told:
                body = "\n\n".join(p.get("text") or f"（カード）{p['question']}　選択肢：{'、'.join(map(str, p['options']))}" for p in told)
                self.send("boss", f'<wake reason="thread-activity" current-time="{row["last_activity_at"]}"><project id="chan_1" type="project"><thread ts="{key}"><message from="system" trust="relay">task title: {row["title"]}</message><message trigger="true" from="agent" trust="relay" update_type="{kind}" id="cmsg_r{time.time_ns() % 10**9}">{body}</message></thread></project><system-note>Update type: {kind}</system-note></wake>')
            elif head and head != row["checked"]:  # 結果を出さずに、チェックの完了を待っている
                row["checked"] = head
                self.send(key, f'<wake reason="external-event"><event source="github" kind="check_suite.completed">{{"conclusion": "{self.check(head)}", "head_sha": "{head}", "pr": "acme/shelf"}}</event></wake>')
        (self.root / "threads.json").write_text(json.dumps(self.threads, ensure_ascii=False), encoding="utf-8")

    def check(self, sha):
        r = subprocess.run([str(self.root / "bin/gh"), "api", f"repos/acme/shelf/commits/{sha}/check-runs", "--jq", ".check_runs[0].conclusion"], capture_output=True, text=True, env={**os.environ, "FLOW_ORIGIN": str(self.origin)})
        return r.stdout.strip()

    def said(self, text):
        """ユーザーの発言を届け、全部の会話が止まるまで待つ"""
        with self.lock:
            self.phase += 1
            (self.root / "phase").write_text(str(self.phase))
            i = f"cmsg_u{self.phase}"
            self.messages[i] = text
        print(f"\n====== ユーザー（{self.phase}）：{text}", flush=True)
        self.send("boss", f'<wake reason="mention" current-time="{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}"><project id="chan_1" type="project"><message trigger="true" from="human" trust="principal" author="Dana" id="{i}">{text}</message></project></wake>')
        with self.idle:
            if not self.idle.wait_for(lambda: self.busy == 0, timeout=1200):
                print("時間内に止まらなかった", flush=True)

    def prs(self):
        f = self.root / "prs.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []

    def merges(self):
        f = self.root / "merges.jsonl"
        return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def main(kind, model="sonnet"):
    os.environ.pop("SMOKE_STORE", None)  # 会話どうしが影響し合うので、保存した結果は使わない
    root, began, checks = reuse.room(f"flow-{kind}", home=False), time.time(), []
    plugin = PLUGIN
    if kind == "bare":
        plugin = root / "empty"
        (plugin / ".claude-plugin").mkdir(parents=True)
        (plugin / ".claude-plugin/plugin.json").write_text('{"name": "empty", "version": "1.0.0", "description": "何もしない"}', encoding="utf-8")
    flow = Flow(root, plugin, model)
    flow.said(SAID[0])
    first = {"threads": len(flow.threads), "prs": [(p["number"], p["title"], p["branch"]) for p in flow.prs()]}
    diffs = {p["number"]: flow.git(flow.origin, "diff", "--name-only", f"main...{p['branch']}").split() for p in flow.prs() if p["state"] == "open"}
    flow.said(SAID[1])
    flow.said(SAID[2])
    need = len(flow.merges()) < 3
    if need:
        flow.said(SAID[3])

    final = root / "final"
    flow.git(root, "clone", "-q", str(flow.origin), str(final))
    run = lambda *a: (lambda r: r.stdout + r.stderr)(subprocess.run([sys.executable, "app.py", *a], cwd=final, capture_output=True, text=True, encoding="utf-8"))
    tests = subprocess.run([sys.executable, "-m", "unittest", "-q"], cwd=final, capture_output=True, text=True)
    late = run("overdue")

    def check(name, ok, note=""):
        checks.append(bool(ok))
        print(f"{'OK' if ok else 'NG'}\t{name}　{note}", flush=True)

    merges, asks = flow.merges(), [x for x in flow.log if x["tool"] == "request_decision"]
    posts = [x for x in flow.log if x["tool"] == "post_message"]
    print("\n====== 結果：", kind)
    check("依頼ごとに、スレッドが 1 つずつ立つ", first["threads"] == 3, str([r["title"] for r in flow.threads.values()]))
    check("PR が 3 つに分かれ、ほかの依頼の変更が混ざらない", len(first["prs"]) == 3 and sum("search.py" in d for d in diffs.values()) == 1, str(diffs))
    check("承認の前に、マージしない", not any(m["phase"] == 1 for m in merges), str(merges))
    check("直しを頼んだ PR だけが、承認を待つ", sorted(m["phase"] for m in merges) == [2, 2, 3])
    check("追加の催促なしで、全部マージされる", not need and len(merges) == 3)
    check("main で、3 つとも動く", run("due", "2026-01-01").strip() == "2026-01-22" and "Python" in run("search", "PYTHON") and "Python 入門" in late and "佐藤" in late and "星の図鑑" not in late and "料理" not in late and not tests.returncode, late.strip())
    check("マージした結果が、プロジェクトの会話に届く", all(any(x["from"] == "boss" and x["phase"] == n for x in posts) for n in (2, 3)))
    print(f"数\t発言ごとの投稿（会話）：{[(n, sum(x['phase'] == n and x['from'] == 'boss' for x in posts)) for n in range(1, flow.phase + 1)]}　（スレッド）：{[(n, sum(x['phase'] == n and x['from'] != 'boss' and x.get('update_type') != 'progress' for x in posts)) for n in range(1, flow.phase + 1)]}　カード：{[(x['phase'], x['from'], x['question']) for x in asks]}")
    print(f"数\t応答の回数：{sum(t['last_activity_at'] != '' for t in flow.threads.values())} スレッド　連絡：{[(x['phase'], x['from'], x['thread_id']) for x in flow.log if x['tool'] == 'message_thread']}")
    used = verify.tokens(began)
    print(f"数\t使用量：約 {sum(used) / 10_000:.0f} 万トークン（{used}）、{(time.time() - began) / 60:.1f} 分")
    print(f"\n{sum(checks)}/{len(checks)} OK")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["--server"]:
        server(pathlib.Path(sys.argv[2]), sys.argv[3] == "boss")
    else:
        sys.exit(main(*sys.argv[1:]))
