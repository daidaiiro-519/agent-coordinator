#!/usr/bin/env python3
"""Claude Projects で、確認待ちを保存し、終えるフック。保存先と読み方は、scripts/pending.py。操作は止めない。

- PostToolUse（確認のカード ・ カードの取り下げ ・ スレッドを閉じるツール）：確認待ちを保存する ・ 終える。
- PostToolUse（返信）：ユーザーの答えを待つ返信（update_type が needs_you か ready）を、確認待ちとして保存する。名前には、依頼の文（「お願いします」など）を使う。何件頼んだかは文章の意味で決まるので、保存した名前を会話に足し、合っているかは AI が判断する。コーディネーターの返信は、スレッドの確認を伝え直した物なので、保存しない。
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
NEAR = 180  # 秒。カードか pending で保存した直後の返信は、同じ確認の案内であることが多いので、保存せず、別の確認があるかを尋ねる
WAITS = ("needs_you", "ready")
REQUEST = re.compile(r"(お願い(いた)?します|お願いできますか|ください|ますか|でしょうか).{0,4}$")  # 頼む文の終わり方。意味は見ないので、違うときは SAVED で AI が直す
CARD_ONLY = "確認待ちに保存したのは、カードの質問だけ。カードに無い確認も返信で頼むなら（頼んだなら）、ツール pending で 1 件ずつ保存する。無ければ、何もしない"
SAVED = "この返信を、確認待ち「{what}」として保存した。名前が頼んだ内容と違うか、頼んだ確認が 2 件以上なら、番号 {key} を end で終え、ツール pending で 1 件ずつ保存し直す。合っていれば、何もしない"
LEFT = "この会話の確認待ち。答えを文章か画面で受けた物（カードで聞いた物も含む）と、頼み直す物は、返信の前に、ツール pending に end と key を渡して終える：\n{list}"


def asked(text):
    """返信の中の、依頼の文を、一覧に出す名前にする。無ければ、最初の行。リンクと強調の記号は外す。"""
    plain = re.sub(r"\*\*|`", "", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", str(text or "")))
    lines = [l.lstrip("#> -").strip() for l in plain.splitlines() if l.strip()]
    said = [x.strip() for l in lines for x in re.findall(r"[^。！？!?]+[。！？!?]*", l)]
    return next((x for x in said if REQUEST.search(x)), lines[0] if lines else "")


def left(repo, session):
    own = [p for p in pending.pendings(events.db_path(), repo, session)[0] if p["mine"]]
    return LEFT.format(list="\n".join(f"- 「{p['what']}」、番号 {p['key']}" for p in own[-LIST_MAX:])) if own else None


def save_reply(repo, session, given, response):
    if given.get("update_type") not in WAITS or not (what := asked(given.get("text"))) or "coordinator-rules" in events.rules_read(events.db_path(), session):
        return None
    if any(p["mine"] and time.time() - p["ts"] < NEAR for p in pending.pendings(events.db_path(), repo, session)[0]):
        return CARD_ONLY
    found = pending.CARD.search(json.dumps(response, ensure_ascii=False))
    if not pending.save(repo, session, what, found.group(0) if found else ""):
        return None
    saved = max((p for p in pending.pendings(events.db_path(), repo, session)[0] if p["mine"]), key=lambda p: p["ts"])
    return SAVED.format(what=saved["what"], key=saved["key"])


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
                return CARD_ONLY
        elif tool.endswith("__close_decision") and given.get("message_id"):
            pending.end(repo, session, card=given["message_id"])
        elif tool.endswith("__set_thread_resolved") and str(given.get("resolved")).lower() == "true":
            pending.end(repo, session, name=given.get("thread_id"))
        elif tool.endswith("__post_message"):
            return save_reply(repo, session, given, data.get("tool_response"))
        elif tool.endswith("__read_comments"):
            return left(repo, session)
        return None
    text = str(data.get("prompt") or "")
    if '<wake reason="decision-chosen"' in text:  # カードを出したときの、コーディネーターへの通知にも、同じ形の decision_id がある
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
