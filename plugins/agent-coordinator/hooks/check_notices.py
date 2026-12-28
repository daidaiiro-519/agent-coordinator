#!/usr/bin/env python3
"""作業中に届いた依頼を、内容を開かずに見落とさないためのフック。

アーティファクトのコメントの通知には、コメントの番号だけがあり、本文が無い。開くまで、作業の依頼かが分からない。
- PostToolUse（ReadNotifications）と UserPromptSubmit：届いた通知から、本文の無いコメントの番号を保存し、すぐ開くよう会話に足す。
- PreToolUse（全部のツール）：保存した番号があるときは、変更や送信になる操作を、コメントを開くまで止める。読み取るだけの操作は止めずに、開くよう会話に足す。読み取りか分からない操作（シェルのコマンドなど）は、止める。番号を入力に含む操作を、開く操作とみなす。
- PreToolUse：作業中に届いた通知は、応答が終わるまで Claude に伝わらない。最後に確認してから CHECK_SECONDS がたったら、操作は止めずに、ReadNotifications を呼ぶよう会話に足す（クラウドのスレッドだけ）。
- PreToolUse（no_reply_needed）：終わっていない作業を残して、連絡せずに待機に入る前に、今の状況を送る案内を、1 回だけ止めて渡す（record_event.py の before_wait）。
本文のある通知（テストの結果、PR のコメントなど）は、番号を保存しないので、作業を止めない。
コメントを開けないときに止め続けないよう、STOP_MAX 回で止めるのをやめる。スレッドかコーディネーターでない会話と、サブエージェントでは、何もしない。読み書きの失敗では、作業を止めない。
"""
import html
import json
import os
import pathlib
import re
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import effects  # noqa: E402
import events  # noqa: E402
from check_claims import RESEND_SECONDS, in_thread  # noqa: E402

STOP_MAX = 3
CHECK_SECONDS = 180
FREE = ("ReadNotifications", "ToolSearch")  # 通知の続きを読む操作と、コメントを読むツールを使えるようにする操作
READ = re.compile(r"(?:.*__)?(?:(?:db_|memory_|device_)?(?:read|get|list|search|query|find|view|describe|fetch|stage)(?:_\w+)?|Read|Grep|Glob|LS|WebFetch|WebSearch)")  # 読み取るだけの操作の、ツールの名前
PAYLOAD = re.compile(r"<webhook-payload>(.*?)</webhook-payload>", re.S)
OBJECT = re.compile(r"\{[^{}]*\}")
ID = re.compile(r"[\w-]{8,64}")

OPEN = """内容を開いていないコメントが届いている。元の作業を続ける前に、ツール read_comments（無ければ ToolSearch で探す）で開く。
{list}
作業の依頼か採用の連絡なら、確認したことと、いつ始めるかを、元の作業の終了を待たずに短く返信する。その後、元の作業を続ける。返信が要らない内容なら、そのまま元の作業を続ける。"""
CHECK = "作業中に届いた通知は、応答が終わるまで表示されない。前の確認から時間がたったので、次に ReadNotifications（無ければ ToolSearch で探す）を呼び、作業中に依頼が届いていないかを確認する。届いていなければ、元の作業を続ける。このことをユーザーに伝える必要は無い。"
STOPPED = "この操作は止めたので、まだ実行していない。コメントを開いた後に、もう一度行う。\n"


def folder(session):
    return events.local_path().parent / "notices" / re.sub(r"[^\w-]", "_", str(session))


def checked(session, now):
    """通知を確認した時刻を保存する。"""
    path = folder(session).with_suffix(".checked")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(now), encoding="utf-8")


def due(session, env, now):
    """通知を確認する時期か。会話の最初の操作では、時刻の保存だけを行う。"""
    try:
        last = float(folder(session).with_suffix(".checked").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        last = now
    seconds = float(env.get("AGENT_COORDINATOR_NOTICE_SECONDS") or CHECK_SECONDS)
    if last == now or now - last > seconds:
        checked(session, now)
    return now - last > seconds


def texts(value):
    """ツールの結果の中の、全部の文字列。"""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from texts(v)


def comments(value, wrapped=False):
    """通知に含まれる、本文の無いコメントの {番号: アーティファクトの番号}。会話に直接届いた文（wrapped）では、通知の枠の中だけを読む。"""
    found = {}
    for text in texts(value):
        for body in OBJECT.findall(html.unescape(" ".join(PAYLOAD.findall(text)) if wrapped else text)):
            try:
                data = json.loads(body)
            except ValueError:
                continue
            if data.get("event") == "comment" and not data.get("text") and ID.fullmatch(str(data.get("thread"))):
                found[data["thread"]] = data["slug"] if ID.fullmatch(str(data.get("slug"))) else ""
    return found


def message(found):
    return OPEN.format(list="\n".join(f"- thread：{t}" + (f"、slug：{s}" if s else "") for t, s in found.items()))


def stop(path, now):
    """止める回数を数えて、止めるかを返す。同じ応答の操作は、まとめて 1 回と数える。"""
    with open(path, "r+", encoding="utf-8") as f:  # 開いた後に消えた番号を、作り直さない
        times = [float(x) for x in f.read().split()[1:]]
        count = sum(1 for a, b in zip([0, *times], times) if b - a > RESEND_SECONDS)
        if count >= STOP_MAX and now - times[-1] > RESEND_SECONDS:
            return False
        f.write(f"\n{now}")
    return True


def answer(data, env, now):
    """フックの出力。何もしないときは None。"""
    event, session = data.get("hook_event_name"), data.get("session_id")
    place = folder(session)
    if data.get("agent_id") or not in_thread(data, env):
        return None
    if event != "PreToolUse":
        checked(session, now)
        found = comments(data.get("tool_response")) if event == "PostToolUse" else comments(data.get("prompt"), wrapped=True)
        for thread, slug in found.items():
            place.mkdir(parents=True, exist_ok=True)
            (place / thread).write_text(slug or "-", encoding="utf-8")
        return {"hookEventName": event, "additionalContext": message(found)} if found else None
    waiting = sorted(place.iterdir()) if place.is_dir() else []
    if not waiting:
        if data.get("tool_name") in FREE or not events.pulls.cloud() or not due(session, env, now):
            return None
        return {"hookEventName": event, "additionalContext": CHECK}
    given = json.dumps(data.get("tool_input"), ensure_ascii=False)
    opened = [p for p in waiting if p.name in given]
    for p in opened:
        p.unlink(missing_ok=True)
    if opened or data.get("tool_name") in FREE:
        return None
    if READ.fullmatch(str(data.get("tool_name"))):
        return {"hookEventName": event, "additionalContext": message({p.name: p.read_text(encoding="utf-8").split()[0].strip("-") for p in waiting})}
    left = {}
    for p in waiting:
        slug = p.read_text(encoding="utf-8").split()[0]
        if stop(p, now):
            left[p.name] = slug.strip("-")
        else:
            p.unlink(missing_ok=True)
    if not left:
        return None
    return {"hookEventName": event, "permissionDecision": "deny", "permissionDecisionReason": STOPPED + message(left)}


def main():
    now = time.time()
    try:
        data = json.loads(sys.stdin.read())
        out = answer(data, os.environ, now) if isinstance(data, dict) else None
    except Exception:
        return 0
    try:
        if "permissionDecision" not in (out or {}) and str(data.get("tool_name")).endswith("__no_reply_needed") and data.get("hook_event_name") == "PreToolUse":
            import record_event

            if text := record_event.before_wait(data, now):  # 止めた回数は、進捗の案内として数える（progress_ask）
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": text}}, ensure_ascii=False))
                return 0
    except Exception:
        return 0
    if out:
        if out.get("permissionDecision") == "deny":
            effects.stopped(data, "check_notices")
        print(json.dumps({"hookSpecificOutput": out}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
