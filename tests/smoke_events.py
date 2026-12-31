#!/usr/bin/env python3
"""操作のログが、実際の Claude Code の会話で保存されることを確認する（単体テストとは別）。

普通の会話、スレッドの会話（別の worktree）、サブエージェントと失敗したツールのある会話を動かし、events.db の行を見る。リポジトリとログは、このテストが作る一時フォルダの中。
背景での起動（--bg）は、フォルダーの信頼の確認が要り、無人では動かせないので、含めない。起動の引数は tests/test_thread.py が見る。
使い方：python3 tests/smoke_events.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import json
import shutil
import subprocess
import sys

import reuse
from talk import PLUGIN, alone, clean, given, tidy

sys.path.insert(0, str(PLUGIN / "scripts"))
import events  # noqa: E402

ECHO = "Bash で echo ok を実行して、ok とだけ答えて"


def main(model):
    root, checks = reuse.room("events"), []
    shop, data, name = root / "shop", root / "data", f"smoke-{root.name}"
    shop.mkdir()
    settings = json.loads(alone())
    env = {**clean(), "AGENT_COORDINATOR_DATA": str(data), "PYTHONUTF8": "1"}
    kept = reuse.Kept("events")

    def run(*args):
        r = subprocess.run(args, cwd=shop, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=420, stdin=subprocess.DEVNULL)
        if r.returncode:
            print(f"終了コード {r.returncode}：{args[:4]}\n{(r.stdout + r.stderr)[-800:]}")
        return not r.returncode, None

    def claude(*args, role=None):
        command = [shutil.which("claude"), *args, "--model", model, "--plugin-dir", str(PLUGIN), "--settings", json.dumps({**settings, "env": {"AGENT_COORDINATOR_ROLE": role}} if role else settings)]
        kept.run({"プラグイン": reuse.contents(PLUGIN), "起動の引数": command, "環境変数": given(env)}, shop, lambda: [shop, data], lambda: run(*command))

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
    claude("-p", "--worktree", name, ECHO, "--allowedTools", "Bash", role="thread")
    every = rows()
    for r in every:
        print({k: r[k] for k in ("kind", "tool", "role", "success", "model", "context_tokens")})

    def kinds(found):
        return {r["kind"] for r in found} | {f"tool:{r['tool']}" for r in found if r["kind"] == "tool"}

    check("会話の、発言、ツール、停止が保存される", {"prompt", "tool:Bash", "stop"} <= kinds(front))
    check("停止の行に、モデルと文脈の大きさが入る", any(r["kind"] == "stop" and r["model"] and r["context_tokens"] for r in front))
    check("サブエージェントの停止が保存される", any(r["kind"] == "subagent_stop" for r in both))
    check("失敗したツールが、失敗として保存される", any(r["kind"] == "tool" and r["tool"] == "Read" and r["success"] == 0 for r in both))
    check("別の worktree の会話も、スレッドの行として、同じログに保存される", {"prompt", "tool:Bash", "stop"} <= kinds([r for r in every if r["role"] == "thread"]))
    return tidy(root, checks)


if __name__ == "__main__":
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
