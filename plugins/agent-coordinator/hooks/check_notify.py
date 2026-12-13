#!/usr/bin/env python3
"""Stop のフック。コーディネーターが、この返事の中で thread.py start / resume を成功させたのに、そのスレッドの名前あてへの SendMessage（開始）を
送らないまま返事を終えようとしたとき、終えさせず（decision: block）、送るよう理由を返す。

判定は記録（events.db）だけで行う。この返事は、最後のプロンプトの記録以降。送ったかは、そのセッションの SendMessage が、成功の記録で「to <スレッドの名前>」であるかで見る。
通すとき：役割がコーディネーターでない（入力の agent_type が agent-coordinator:coordinator でない）（スレッド・役割なし）、stop_hook_active（止めた後の 2 回目。ループを避ける）、記録が読めない、プロンプトの記録が無い。
"""
import json
import os
import pathlib
import sqlite3
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import events  # noqa: E402

COORDINATOR = "agent-coordinator:coordinator"
MESSAGE = (
    "スレッド {names} を start / resume しましたが、そのスレッドの名前あてに、notify_when_idle: true で「開始」の SendMessage をまだ送っていません。"
    "送ってから返事を終えてください（スレッドが止まった知らせを、受け取れなくなります）。"
)


def missing(con, repo, session):
    """この返事（最後のプロンプト以降）で start / resume したスレッドのうち、名前あての SendMessage の無い名前を返す。"""
    prompt = con.execute("SELECT MAX(ts) FROM events WHERE kind='prompt' AND session=? AND repo=?", (session, repo)).fetchone()[0]
    if prompt is None:
        return []
    started = con.execute(
        "SELECT thread, MAX(ts) FROM events WHERE kind IN ('thread_start','thread_resume') AND thread IS NOT NULL AND repo=? AND ts>=? GROUP BY thread ORDER BY MAX(ts)",
        (repo, prompt)).fetchall()
    out = []
    for name, ts in started:
        sent = con.execute("SELECT 1 FROM events WHERE kind='tool' AND tool='SendMessage' AND success=1 AND session=? AND repo=? AND ts>=? AND summary=? LIMIT 1",
                           (session, repo, ts, f"to {name}")).fetchone()
        if not sent:
            out.append(name)
    return out


def decide(raw_input, db=None):
    """止めるときは、Stop の block を表す辞書を返す。通すときは None。"""
    try:
        data = json.loads(raw_input)
        if not isinstance(data, dict) or data.get("stop_hook_active") or data.get("agent_type") != COORDINATOR:
            return None
        session = data.get("session_id")
        repo = events.repo_root(data.get("cwd") or os.getcwd())
        con = sqlite3.connect(db or events.db_path())
        try:
            names = missing(con, repo, session) if session else []
        finally:
            con.close()
    except Exception:
        return None
    if not names:
        return None
    return {"decision": "block", "reason": MESSAGE.format(names="・".join(f"「{n}」" for n in names))}


def main():
    result = decide(sys.stdin.read())
    if result:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
