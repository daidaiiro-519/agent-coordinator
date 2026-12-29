#!/usr/bin/env python3
"""操作のログが、実際の Claude Code の会話で保存されることを確認する（単体テストとは別）。

前景（-p）、背景（--bg --worktree）、サブエージェントと失敗したツールの 3 つの会話を動かし、events.db の行を見る。リポジトリとログは、このテストが作る一時フォルダの中。
使い方：python3 tests/smoke_events.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

from talk import PLUGIN, alone, clean, tidy

sys.path.insert(0, str(PLUGIN / "scripts"))
import events  # noqa: E402

ECHO = "Bash で echo ok を実行して、ok とだけ答えて"


def main(model):
    root, checks = pathlib.Path(tempfile.mkdtemp(prefix="events-", dir=pathlib.Path.home())), []
    shop, data, name = root / "shop", root / "data", f"smoke-{root.name}"
    shop.mkdir()
    settings = json.loads(alone())
    # 背景の会話は、別のプロセスが動かすので、環境変数は設定で渡す
    env = {**clean(), "AGENT_COORDINATOR_DATA": str(data), "PYTHONUTF8": "1"}

    def run(*args, **more):
        r = subprocess.run(args, cwd=shop, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=420, stdin=subprocess.DEVNULL, **more)
        if r.returncode:
            print(f"終了コード {r.returncode}：{args[:4]}\n{(r.stdout + r.stderr)[-800:]}")
        return r.stdout

    def claude(*args, role=None):
        given = {**settings, "env": {"AGENT_COORDINATOR_DATA": str(data), **({"AGENT_COORDINATOR_ROLE": role} if role else {})}}
        return run(shutil.which("claude"), *args, "--model", model, "--plugin-dir", str(PLUGIN), "--settings", json.dumps(given))

    def check(title, ok):
        checks.append(bool(ok))
        print(f"{'OK' if ok else 'NG'}\t{title}", flush=True)

    def rows():
        return [r for f in data.rglob("events.db") for r in events.read(f)]

    for args in (("init", "-q", "-b", "main"), ("config", "user.name", "t"), ("config", "user.email", "t@example.com"), ("commit", "-q", "--allow-empty", "-m", "最初")):
        run("git", *args)
    claude("-p", ECHO, "--allowedTools", "Bash")
    front = rows()
    claude("-p", "Agent ツール（subagent_type は general-purpose）で、サブエージェントに「ok とだけ答えて」と頼み、続けて Read ツールで存在しないファイル /nonexistent/zzz.txt を読んで（失敗してよい）。終わったら done と答えて。", "--allowedTools", "Agent,Read")
    both = rows()
    print(claude("--bg", "-n", name, "--worktree", name, ECHO, "--allowedTools", "Bash", role="thread"))

    def mine():
        return [x for x in json.loads(run(shutil.which("claude"), "agents", "--json", "--all") or "[]") if x.get("name") == name]

    for _ in range(45):
        time.sleep(4)
        if (found := mine()) and all(x.get("state") != "working" for x in found) and any(r["kind"] == "stop" and r["role"] == "thread" for r in rows()):
            break
    print("背景の会話：", found)
    every = rows()
    for r in every:
        print({k: r[k] for k in ("kind", "tool", "role", "success", "model", "context_tokens")})

    def kinds(found):
        return {r["kind"] for r in found} | {f"tool:{r['tool']}" for r in found if r["kind"] == "tool"}

    check("前景の会話の、発言、ツール、停止が保存される", {"prompt", "tool:Bash", "stop"} <= kinds(front))
    check("停止の行に、モデルと文脈の大きさが入る", any(r["kind"] == "stop" and r["model"] and r["context_tokens"] for r in front))
    check("サブエージェントの停止が保存される", any(r["kind"] == "subagent_stop" for r in both))
    check("失敗したツールが、失敗として保存される", any(r["kind"] == "tool" and r["tool"] == "Read" and r["success"] == 0 for r in both))
    check("背景の会話も、スレッドの行として保存される", {"prompt", "tool:Bash", "stop"} <= kinds([r for r in every if r["role"] == "thread"]))
    for x in mine():
        run(shutil.which("claude"), "stop", x["id"])
        run(shutil.which("claude"), "rm", x["id"])
    return tidy(root, checks)


if __name__ == "__main__":
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
