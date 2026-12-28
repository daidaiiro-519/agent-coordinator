"""hook が操作を止めた回数と、止めた後の結果の、保存と集計。

- stopped：操作を止める hook が、止めるときに呼ぶ。ログに kind = hook_stop の行を足し、比べるための文を、マシンの中のファイルに置く。
- after：hooks/record_event.py が、操作の終わりに呼ぶ。止めた操作の送り直しなら、kind = hook_after の行を足し、ファイルを消す。止めた操作が無ければ、フォルダを見るだけで終わる。
- report・details：保存した行を読み、hook ごとの件数と、1 件ずつの前後を返す。
- progress：操作を止めない案内（進捗の連絡を促す文）の、1 回ずつの結果を返す。連絡したかと、プロジェクトの会話に表示したかは、ログの操作の行から求める。

内容が変わったかだけを保存し、直し方の良し悪しは判断しない。ファイルを書くツール、公開するページ、シェルのヒアドキュメントの本文は保存せず、変わったかだけをハッシュで比べる。読み書きの失敗では、作業を止めない。
"""
import difflib
import hashlib
import json
import os
import re
import time

import events

HOOKS = {
    "check_claims": "担当の保存", "check_notices": "届いたコメントの確認", "check_handoff": "PC への指摘と担当の引き渡し",
    "check_agent_call": "コーディネーターの Agent の呼び出し", "check_artifact_read": "コーディネーターの Artifact の読み取り",
    "check_write": "書き込み先の制限", "check_git_write": "git とシェルの書き込みの制限", "check_reply_shape": "承認を頼む返信の形",
}
PAST = {"check_remarks": "過去の指摘との照合", "check_pending": "確認待ちの一覧の照合"}  # 0.60.0 で、操作を止めなくなった hook。前の版のログにだけある
ASKED = {"check_claims": "%\\_\\_claim", "check_notices": "%comments"}  # 内容の修正ではなく、先に別の操作を求める hook と、その操作
WINDOW = 3600  # 止めてからこの秒数の間の操作を、送り直しとみなす
TEXT_MAX, PART_MAX = 1000, 200
FILES = ("Write", "Edit", "MultiEdit", "NotebookEdit")
MAIN = ("question", "text", "instructions", "message", "prompt")  # 送る操作の本文。選択肢などの同じ部分で、別の送信を似ていると見なさないように、本文だけを比べる
HEREDOC = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*\n).*?(\n[ \t]*\3[ \t]*(?=\n|$)|\Z)", re.S)
BODIES = ("content", "html", "edits", "files")  # 公開するページの本文。保存しない


def main_text(data):
    """送り直しかを見分けるための文。"""
    given = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    return next((given[k] for k in MAIN if isinstance(given.get(k), str) and given[k].strip()), None) or content(data)[1]


def flat(value, name=""):
    if isinstance(value, dict):
        return " ／ ".join(filter(None, (flat(v, k) for k, v in value.items())))
    if isinstance(value, list):
        return " ／ ".join(filter(None, (flat(v, name) for v in value)))
    return "" if value in (None, "") else f"{name}：{value}" if name else str(value)


def digest(text):
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def content(data):
    """操作の内容。戻り値: (全文のハッシュ, 保存する文)"""
    if data.get("hook_event_name") == "Stop":
        return digest(text := str(data.get("last_assistant_message") or "")), text
    given = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    full = digest(json.dumps(given, ensure_ascii=False, sort_keys=True))
    if data.get("tool_name") in FILES and "command" not in given:
        return full, str(given.get("file_path") or given.get("notebook_path") or "")
    if set(given) <= {"command", "description", "timeout", "run_in_background"} and "command" in given:
        return digest(str(given["command"])), HEREDOC.sub(r"\1（本文）\4", str(given["command"]))
    return full, flat({k: v for k, v in given.items() if k not in BODIES})


def folder(session):
    return events.local_path().parent / "stops" / re.sub(r"[^\w-]", "_", str(session))


def operation(data):
    return "Stop" if data.get("hook_event_name") == "Stop" else str(data.get("tool_name"))


def keep(data, kind, hook, summary, **extra):
    events.record_here(repo=events.repo_root(data.get("cwd") or os.getcwd()), session=data.get("session_id"), agent_id=data.get("agent_id"),
                       thread=os.environ.get("AGENT_COORDINATOR_THREAD"), kind=kind, tool=hook, summary=json.dumps(summary, ensure_ascii=False), **extra)


def stopped(data, hook):
    """hook が操作を止めたことを保存する。"""
    try:
        now = time.time()
        full, text = content(data)
        key = f"{int(now * 1000)}-{hook}"
        place = folder(data.get("session_id"))
        for old in place.parent.glob("*/*"):  # 終わった会話が残した物
            if now - old.stat().st_mtime > WINDOW:
                old.unlink(missing_ok=True)
        place.mkdir(parents=True, exist_ok=True)
        (place / key).write_text(json.dumps(dict(operation=operation(data), hook=hook, ts=now, full=full, main=main_text(data), text=text), ensure_ascii=False), encoding="utf-8")
        keep(data, "hook_stop", hook, dict(key=key, operation=operation(data), text=events.clip(text, TEXT_MAX)))
    except Exception:
        pass


def resent(was, data, full):
    """止めた操作 was の、送り直しか。"""
    if was["operation"] == "Stop" or was["full"] == full:
        return True
    if was["operation"] in FILES:
        return was["text"] == content(data)[1]
    a, b = was["main"], main_text(data)
    if len(a) >= 10 and a in b:
        return True
    return difflib.SequenceMatcher(None, a[:1000], b[:1000], autojunk=False).ratio() >= 0.6


def changes(before, after):
    """変わった箇所 [(前, 後)]。長い文でも時間がかからないように、語と記号の単位で比べる。"""
    a, b = (re.findall(r"\w+|\W", t)[:5000] for t in (before, after))
    found = [("".join(a[i:j]), "".join(b[k:l])) for op, i, j, k, l in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op != "equal"]
    return [[events.clip(x, PART_MAX), events.clip(y, PART_MAX)] for x, y in found[:5]]


def after(data):
    """終わった操作が、止めた操作の送り直しなら、内容を変えたかを保存する。"""
    if data.get("hook_event_name") not in ("PostToolUse", "PostToolUseFailure") and not (data.get("hook_event_name") == "Stop" and data.get("stop_hook_active")):
        return
    place, now = folder(data.get("session_id")), time.time()
    if not place.is_dir():
        return
    full, text = content(data)
    for path in sorted(place.iterdir()):
        try:
            was = json.loads(path.read_text(encoding="utf-8"))
            if now - was["ts"] <= WINDOW and (was["operation"] != operation(data) or not resent(was, data, full)):
                continue
            path.unlink()  # 同時に終わった操作が先に消していれば、例外になり、二重に保存しない
            if now - was["ts"] <= WINDOW:
                same = was["full"] == full
                keep(data, "hook_after", was["hook"], dict(key=path.name, same=same, text=events.clip(text, TEXT_MAX), changes=[] if same else changes(was["text"], text)),
                     duration_ms=int((now - was["ts"]) * 1000))
        except (OSError, ValueError, KeyError):
            continue
    try:
        place.rmdir()  # 空のときだけ消える
    except OSError:
        pass


def details(path, hook=None):
    """止めた 1 件ずつの前後。新しい順。戻り値: ([{hook, ts, name, operation, before, result, ms, after, changes, asked}], 読めなかったスレッドの id)

    result は changed（内容を直した）・ same（同じ内容で送り直した）・ none（1 時間以内に送り直していない）・ waiting（止めてから 1 時間以内で、まだ送り直していない）。
    asked は、求めた操作を、送り直す前にしたか。操作を求めない hook では None。"""
    likes = " OR ".join("tool LIKE ? ESCAPE '\\'" for _ in ASKED)
    rows = events.read(path, f"WHERE kind IN ('hook_stop', 'hook_after', 'prompt') OR kind = 'tool' AND success = 1 AND ({likes})", list(ASKED.values()), unread=(unread := []))
    names, done, asked, out, now = events.thread_names(rows), {}, [], [], time.time()
    where = lambda r: (r["source"], r["session"])
    for r in rows:
        if r["kind"] == "hook_after":
            done[(*where(r), json.loads(r["summary"])["key"])] = r
        elif r["kind"] == "tool":
            asked.append((where(r), r["tool"], r["ts"]))
    for r in rows:
        if r["kind"] != "hook_stop" or hook and r["tool"] != hook:
            continue
        s, end = json.loads(r["summary"]), done.get((*where(r), json.loads(r["summary"])["key"]))
        e = json.loads(end["summary"]) if end else {}
        until = end["ts"] if end else r["ts"] + WINDOW
        ending = ASKED.get(r["tool"], "").replace("\\", "").lstrip("%")
        out.append(dict(
            hook=r["tool"], ts=r["ts"], name=events.name_of(r, names), operation=s["operation"], before=s["text"], after=e.get("text"), changes=e.get("changes") or [],
            result=("same" if e["same"] else "changed") if end else "waiting" if now - r["ts"] < WINDOW else "none", ms=end and end["duration_ms"],
            asked=any(w == where(r) and t.endswith(ending) and r["ts"] <= ts <= until for w, t, ts in asked) if ending else None))
    return out[::-1], unread


def report(path):
    """hook ごとの件数。止めていない hook も 0 件で含む。戻り値: ([{hook, stops, changed, same, none, waiting, asked, ms}], 読めなかったスレッドの id)"""
    found, unread = details(path)
    out = []
    for hook in [*HOOKS, *sorted({d["hook"] for d in found} - set(HOOKS))]:
        mine = [d for d in found if d["hook"] == hook]
        times = sorted(d["ms"] for d in mine if d["ms"] is not None)
        out.append(dict(hook=hook, stops=len(mine), **{k: sum(d["result"] == k for d in mine) for k in ("changed", "same", "none", "waiting")},
                        asked=sum(bool(d["asked"]) for d in mine) if hook in ASKED else None, ms=sum(times), middle=times[len(times) // 2] if times else None))
    return sorted(out, key=lambda r: -r["stops"]), unread


PROGRESS = "progress"  # 一覧と詳細での、進捗の案内の名前
SENT, POSTED = "%\\_\\_message\\_coordinator", "%\\_\\_post\\_message"


def progress(path):
    """進捗の連絡を促した 1 回ずつの結果。新しい順。戻り値: ([{ts, name, minutes, result, sent, shown}], 読めなかったスレッドの id)

    result は sent（連絡した）・ failed（連絡に失敗した）・ none（次の案内か 1 時間後までに、連絡していない）・ waiting（まだ 1 時間以内）。sent は連絡した時刻。
    shown は、プロジェクトの会話に表示した時刻。その連絡で始まったコーディネーターの応答の中で、進捗を投稿したか。応答の始まりは、連絡の後の最初の、そのスレッドからの知らせ。"""
    rows = events.read(path, "WHERE kind IN ('progress_ask', 'prompt', 'stop') OR kind = 'tool' AND summary = 'progress' AND (tool LIKE ? ESCAPE '\\' OR tool LIKE ? ESCAPE '\\')", [SENT, POSTED], unread=(unread := []))
    names, now, out = events.thread_names(rows), time.time(), []
    where = lambda r: (r["source"], r["session"], r["agent_id"])
    is_tool = lambda r, name: r["kind"] == "tool" and r["tool"].endswith(name)
    for i, r in enumerate(rows):
        if r["kind"] != "progress_ask":
            continue
        later = [x for x in rows[i + 1:] if where(x) == where(r) and x["ts"] <= r["ts"] + WINDOW]
        ended = next((k for k, x in enumerate(later) if x["kind"] == "progress_ask"), None)
        tries = [x for x in later[:ended] if is_tool(x, "__message_coordinator")]
        sent = next((x for x in tries if x["success"] == 1), None)
        out.append(dict(ts=r["ts"], name=(name := events.name_of(r, names)), minutes=int(r["summary"]), sent=sent and sent["ts"], shown=sent and shown(rows, sent["ts"], name),
                        result="sent" if sent else "failed" if tries else "waiting" if ended is None and now - r["ts"] < WINDOW else "none"))
    return out[::-1], unread


def shown(rows, sent, thread):
    """thread が sent に送った連絡を、コーディネーターがプロジェクトの会話に投稿した時刻。投稿していなければ None。"""
    for i, r in enumerate(rows):
        if sent - 5 <= r["ts"] <= sent + WINDOW and r["kind"] == "prompt" and str(r["summary"]).lstrip().startswith('<wake reason="thread-message"') and f'<thread ts="{thread}"' in r["summary"]:
            turn = [x for x in rows[i + 1:] if (x["source"], x["session"]) == (r["source"], r["session"])]
            end = next((k for k, x in enumerate(turn) if x["kind"] == "stop"), None)
            return next((x["ts"] for x in turn[:end] if x["kind"] == "tool" and x["tool"].endswith("__post_message") and x["success"] == 1), None)
    return None
