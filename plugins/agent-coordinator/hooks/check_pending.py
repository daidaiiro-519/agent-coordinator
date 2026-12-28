#!/usr/bin/env python3
"""Claude Projects で、確認待ちを保存し、終えるフック。保存先と読み方は、scripts/pending.py。操作は止めない。

- PostToolUse（確認のカード ・ カードの取り下げ ・ スレッドを閉じるツール）：確認待ちを保存する ・ 終える。
- PostToolUse（返信）：ユーザーの答えを待つ返信（update_type が needs_you か ready）を、確認待ちとして保存する。コーディネーターの返信は、スレッドの確認を伝え直した物なので、保存しない。
- PostToolUse（コメントを開くツール）：画面での答えはコメントで届くので、残っている確認待ちの番号を会話に足す。
- UserPromptSubmit：カードの答えが届いたら、その確認待ちを終える。残っている確認待ちがあれば、終えるための番号を会話に足す。
"""
import json
import os
import pathlib
import re
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import events  # noqa: E402
import pending  # noqa: E402

LIST_MAX = 12
NEAR = 180  # 秒。カードか pending で保存した直後の返信は、同じ確認の案内なので、保存しない
WAITS = ("needs_you", "ready")
LEFT = "この会話の確認待ち。答えを文章か画面で受けた物（カードで聞いた物も含む）と、頼み直す物は、返信の前に、ツール pending に end と key を渡して終える：\n{list}"


def asked(text):
    """返信の最初の行を、一覧に出す文にする。リンクと強調の記号は外す。"""
    first = next((l for l in str(text or "").splitlines() if l.strip()), "")
    return re.sub(r"\*\*|`", "", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", first)).lstrip("#> -").strip()


def left(repo, session):
    own = [p for p in pending.pendings(events.db_path(), repo, session)[0] if p["mine"]]
    return LEFT.format(list="\n".join(f"- 「{p['what']}」、番号 {p['key']}" for p in own[-LIST_MAX:])) if own else None


def save_reply(repo, session, given, response):
    if given.get("update_type") not in WAITS or not (what := asked(given.get("text"))) or "coordinator-rules" in events.rules_read(events.db_path(), session):
        return
    if any(p["mine"] and time.time() - p["ts"] < NEAR for p in pending.pendings(events.db_path(), repo, session)[0]):
        return
    found = pending.CARD.search(json.dumps(response, ensure_ascii=False))
    pending.save(repo, session, what, found.group(0) if found else "")


def answer(data):
    """保存と終了。会話に足す文があれば返す。"""
    if not events.pulls.cloud():
        return None
    event, tool, given = data.get("hook_event_name"), str(data.get("tool_name")), data.get("tool_input") or {}
    repo, session = events.repo_root(data.get("cwd") or os.getcwd()), data.get("session_id")
    if event == "PostToolUse":
        if tool.endswith("__request_decision"):
            found = pending.CARD.search(json.dumps(data.get("tool_response"), ensure_ascii=False))
            if found and given.get("question"):
                pending.save(repo, session, given["question"], found.group(0))
        elif tool.endswith("__close_decision") and given.get("message_id"):
            pending.end(repo, session, card=given["message_id"])
        elif tool.endswith("__set_thread_resolved") and str(given.get("resolved")).lower() == "true":
            pending.end(repo, session, name=given.get("thread_id"))
        elif tool.endswith("__post_message"):
            save_reply(repo, session, given, data.get("tool_response"))
        elif tool.endswith("__read_comments"):
            return left(repo, session)
        return None
    text = str(data.get("prompt") or "")
    if text.lstrip().startswith("<wake ") or "<wake reason=" in text:
        for card in set(re.findall(r"<system-note>decision_id=(cmsg_\w+)</system-note>", text)):
            pending.end(repo, session, card=card)
    if not events.said_in(text):
        return None
    return left(repo, session)


def main():
    try:
        data = json.loads(sys.stdin.read())
        text = answer(data) if isinstance(data, dict) else None
    except Exception:
        return 0
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": data["hook_event_name"], "additionalContext": text}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
