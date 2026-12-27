#!/usr/bin/env python3
"""Claude Projects で、確認待ちと残りの作業を、利用者が質問しなくても分かるようにするフック。保存先と読み方は、scripts/pending.py。

- PostToolUse（確認のカード ・ カードの取り下げ ・ スレッドを閉じるツール）：確認待ちを保存する ・ 終える。
- UserPromptSubmit：カードの答えが届いたら、その確認待ちを終える。残っている確認待ちがあれば、終えるための番号を会話に足す。
- 投稿の前（reason。check_remarks.py から呼ぶ）：確認の依頼（ready ・ needs_you）と、作業の結果（result）に、一覧が入るまで止める。
result は、この会話が担当か確認待ちを動かした後の、最初の 1 回だけを見る。質問への答えには、一覧を付けさせない。
STOP_MAX 回止めても入らないときは、止めない。読み書きの失敗でも、止めない。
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

STOP_MAX = 2
STOP_SECONDS = 600
IDLE_SECONDS = 86400  # 最後の操作からこれより長く動いていないスレッドの担当は、作業中に数えない
LIST_MAX = 12
MOVED = ("claim", "claim_end", "pending_end")  # 作業か確認が進んだことを表す行

LEAD = "この投稿は止めたので、まだ届いていない。ユーザーが質問しなくても、確認待ちと残りの作業が分かるように、次を行ってから、もう一度送る。"
SAVE = "この投稿で頼む確認を、1 件ずつツール pending で保存し、保存した名前を投稿に書く。確認を頼んでいない投稿なら、保存しない。ツールが使えないときも、保存せずに送る。"
OWN = "この会話の確認待ちを見直す。答えを受けた物は、ツール pending に end と key を渡して終える。待っている物は、名前を変えずに投稿に書く。\n{list}"
ADD = "投稿の最後に、次の一覧を付ける。リンクと確認待ちの名前は変えない。作業中の内容は、ユーザーに分かる短い言葉に直してよい。件数を書くなら、この一覧に合わせる。\n\n{list}"
LEFT = "この会話の確認待ち。答えを文章で受けた物（カードで聞いた物も含む）は、返信の前に、ツール pending に end と key を渡して終える：\n{list}"


def others(path, repo, session, now):
    """ほかのスレッドの、確認待ちと、作業中の担当（スレッドごとに 1 つ）。"""
    waits = [p for p in pending.pendings(path, repo, session)[0] if not p["mine"]]
    works = {}
    for c in events.claims(path, repo, session)[0]:
        if not c["mine"] and now - (c["last"] or c["ts"]) < IDLE_SECONDS:
            works[c["name"]] = c  # 新しい物を残す
    return waits, list(works.values())


def missing(text, waits, works, own):
    """投稿に入っていない物があるか。"""
    has = lambda p: p["link"] in text if p["card"] else p["what"] in text
    return not all(map(has, waits[:LIST_MAX])) or not all((pending.place(c["name"]) or c["work"]) in text for c in works[:LIST_MAX]) or not all(p["what"] in text for p in own if not p["card"])


def listing(waits, works):
    more = lambda found: [f"- ほか {len(found) - LIST_MAX} 件"] * (len(found) > LIST_MAX)
    parts = []
    if waits:
        parts.append("\n".join(["**ほかの確認待ち**", *(pending.item(p["what"], pending.link(p)) for p in waits[:LIST_MAX]), *more(waits)]))
    if works:
        parts.append("\n".join(["**ほかに作業中**", *(pending.item(c["work"], pending.place(c["name"])) for c in works[:LIST_MAX]), *more(works)]))
    return "\n\n".join(parts)


def reason(data, path, repo, now):
    """投稿を止める理由。止めないときは None。"""
    given, session = data.get("tool_input"), data.get("session_id")
    if not events.pulls.cloud() or not str(data.get("tool_name")).endswith("__post_message") or not isinstance(given, dict):
        return None
    kind, text = given.get("update_type"), str(given.get("text") or "")
    if kind not in ("ready", "needs_you", "result"):
        return None
    mine = [r for r in events.read(path, f"WHERE kind IN ('pending_shown', 'pending_check', {', '.join(map(repr, MOVED))})") if events.mine(r, session)]
    shown = max((r["ts"] for r in mine if r["kind"] == "pending_shown"), default=0)
    if kind == "result" and not any(r["kind"] in MOVED and r["ts"] > shown for r in mine):
        return None
    own = [p for p in pending.pendings(path, repo, session)[0] if p["mine"]]
    waits, works = others(path, repo, session, now)
    keep = dict(repo=repo, session=session)
    stops = sum(r["kind"] == "pending_check" and r["ts"] > max(shown, now - STOP_SECONDS) for r in mine)
    lacks, unsaved = missing(text, waits, works, own), kind != "result" and not own
    if stops >= STOP_MAX or not lacks and not (unsaved and not stops):
        events.record(path, **keep, kind="pending_shown", summary=f"確認待ち {len(waits) + len(own)} 件、作業中 {len(works)} 件")
        return None
    events.record(path, **keep, kind="pending_check", summary="確認待ちと残りの作業の一覧を依頼")  # 読む場所に書けなければ、例外になって止めない
    steps = [SAVE] * unsaved
    if any(not p["card"] for p in own):
        steps.append(OWN.format(list="\n".join(f"- 「{p['what']}」、番号 {p['key']}" for p in own if not p["card"])))
    if waits or works:
        steps.append(ADD.format(list=listing(waits, works)))
    return "\n".join([LEAD, *(f"{n}. {s}" for n, s in enumerate(steps, 1))])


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
        return None
    text = str(data.get("prompt") or "")
    if text.lstrip().startswith("<wake ") or "<wake reason=" in text:
        for card in set(re.findall(r"<system-note>decision_id=(cmsg_\w+)</system-note>", text)):
            pending.end(repo, session, card=card)
    if not events.said_in(text):
        return None
    own = [p for p in pending.pendings(events.db_path(), repo, session)[0] if p["mine"]]
    return LEFT.format(list="\n".join(f"- 「{p['what']}」、番号 {p['key']}" for p in own[-LIST_MAX:])) if own else None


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
