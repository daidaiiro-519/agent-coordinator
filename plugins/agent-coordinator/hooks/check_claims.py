#!/usr/bin/env python3
"""スレッド間で、同じ対象を並行して変更しないためのフック。担当の保存先と読み方は、scripts/events.py の claims。

- UserPromptSubmit：依頼が届いたとき、担当中の作業を、会話に足す。一覧が変わらなければ、SHOW_SECONDS の間は足さない。
- PreToolUse（ファイルの変更 ・ git の commit と push ・ アーティファクトの更新）：この会話の担当が無いとき、先に担当を保存させる。まだ一度も保存していない会話では、一度だけ止める（同じ応答の、ほかの変更も止める）。保存したことのある会話では、止めずに、保存を促す文を会話に足す。その後 CHECK_SECONDS の間は、どちらもしない。
- PostToolUse（スレッドを閉じるツール）：そのスレッドの担当を終える。
重なるかの判断は、Claude が行う。スレッドでない会話（ローカルの普通の会話）では、何もしない。読み書きの失敗では、作業を止めない。
"""
import hashlib
import json
import os
import pathlib
import re
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import effects  # noqa: E402
import events  # noqa: E402
import role  # noqa: E402

SHOW_SECONDS = CHECK_SECONDS = 3600
RESEND_SECONDS = 2  # 止めてからこれより早い変更は、同じ応答の物とみなす
TEXT_MAX = 6000
GIT = re.compile(r"\bgit\b[^|;&\n]*\s(commit|push)\b")

MINE = "この会話が担当中の作業（終えた物は、ツール claim に end と key を渡して終える）："
SHOWN = """ほかのスレッドが担当中の作業：
{list}
これから変更する対象と重なる作業があれば、変更を始めずに、担当中のスレッドに依頼を渡す（ツール message_thread。無ければ返信先に伝える）。渡したことと、こちらでは変更していないことを、ユーザーに伝える。重ならなければ、質問せずに始める。ユーザーが重複を承知で頼んだときは、続ける。"""
FIRST = """この操作は止めたので、まだ実行していない。変更を始める前に、ツール claim で、この会話が変更する対象と内容を保存する。返ってきたほかのスレッドの担当と重ならなければ、同じ操作をもう一度行う。ユーザーへの質問は要らない。"""
NEXT = """この会話には、担当中の作業が無い（この操作は止めていない）。変更を続けるなら、次に、ツール claim で、変更する対象と内容を保存する。この操作で変更が終わるなら、保存しない。"""


def in_thread(data, env):
    """スレッドかコーディネーターの会話か。"""
    return events.pulls.cloud() or role.of(data, env) in ("thread", "coordinator")


def is_request(text):
    """作業の依頼が届く知らせか。通知や、ほかのスレッドの連絡では、担当を示さない。"""
    text = str(text or "")
    return bool(events.said_in(text)) or "<coordinator-relay>" in text or not text.lstrip().startswith(("<", "["))


def changes(data):
    """成果物を変更する操作か。一時フォルダへの書き込みは数えない。"""
    tool, given = str(data.get("tool_name")), data.get("tool_input")
    given = given if isinstance(given, dict) else {}
    if tool == "Bash":
        return bool(GIT.search(str(given.get("command"))))
    path = given.get("file_path") or given.get("notebook_path")
    return not path or not any(pathlib.Path(path).is_relative_to(t) for t in {tempfile.gettempdir(), "/tmp"})


def answer(data, env, now):
    """フックの出力。何もしないときは None。"""
    event = data.get("hook_event_name")
    if not in_thread(data, env):
        return None
    repo, session = events.repo_root(data.get("cwd") or os.getcwd()), data.get("session_id")
    keep = dict(repo=repo, session=session, thread=env.get("AGENT_COORDINATOR_THREAD"))
    if event == "PostToolUse":
        given = data.get("tool_input") or {}
        if str(given.get("resolved")).lower() == "true":
            events.end_claims(repo, session, name=given.get("thread_id"))
        return None
    if event == "UserPromptSubmit" and not is_request(data.get("prompt")) or event == "PreToolUse" and (role.of(data, env) == "coordinator" or not changes(data)):
        return None
    path = events.db_path()
    recent = lambda kind, seconds: events.read(path, "WHERE kind = ? AND session = ? AND ts > ?", [kind, session, now - seconds], 1)
    stopped = event == "PreToolUse" and recent("claim_check", CHECK_SECONDS)
    if stopped and now - stopped[-1]["ts"] > RESEND_SECONDS:
        return None
    found = events.claims(path, repo, session)[0]
    if event == "UserPromptSubmit":
        others = [c for c in found if not c["mine"]]
        mark = hashlib.sha256(" ".join(c["key"] for c in found).encode()).hexdigest()[:16]
        last = recent("claim_shown", SHOW_SECONDS)
        if not found or last and last[-1]["tool"] == mark:
            return None
        events.record_here(**keep, kind="claim_shown", summary=f"担当 {len(others)} 件を提示", tool=mark)
        listed, size = [], 0
        for c in reversed(others):  # 長すぎるときは、古い物を省く
            size += len(line := "- " + events.claim_line(c))
            if size > TEXT_MAX:
                listed.append("- ほかは、ツール claims で読む")
                break
            listed.append(line)
        own = [MINE, *(f"- {events.claim_line(c)}、番号 {c['key']}" for c in found if c["mine"])]
        text = "\n\n".join([SHOWN.format(list="\n".join(listed))] * bool(others) + ["\n".join(own)] * (len(own) > 1))
        return {"hookEventName": event, "additionalContext": text}
    if any(c["mine"] for c in found):
        return None
    if any(events.mine(r, session) for r in events.read(path, "WHERE kind = 'claim'")):
        if stopped:
            return None
        events.record(path, **keep, kind="claim_check", summary="担当の保存を促した")
        return {"hookEventName": event, "additionalContext": NEXT}
    if not stopped:  # 読む場所に書けなければ、例外になって止めない（書けないまま止めると、止め続ける）
        events.record(path, **keep, kind="claim_check", summary="担当の保存を依頼")
    return {"hookEventName": event, "permissionDecision": "deny", "permissionDecisionReason": FIRST}


def main():
    now = time.time()
    try:
        data = json.loads(sys.stdin.read())
        out = answer(data, os.environ, now) if isinstance(data, dict) else None
    except Exception:
        return 0
    if out:
        if out.get("permissionDecision") == "deny":
            effects.stopped(data, "check_claims")
        print(json.dumps({"hookSpecificOutput": out}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
