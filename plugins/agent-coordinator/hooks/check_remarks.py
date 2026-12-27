#!/usr/bin/env python3
"""PreToolUse（Claude Projects の投稿とカード、ローカルの SendMessage）のフック。利用者に確認を頼む前に、保存した利用者の指摘と照合させる。

確認の依頼（下の asks）を、まだ示していない指摘があるときだけ止めて（deny）、その指摘の一覧を理由に書く。Claude は、反する箇所を直してから、もう一度送る。
一度示した指摘と、この会話で保存した指摘は、会話の中に残っているので、もう示さない。会話が要約されたら（compact）、もう一度、全部を示す。
同じ応答の中の、ほかの依頼（カードと投稿を一緒に送るとき）は、まだ照合していないので止める。
クラウドには transcript が無く、同じ応答かを確かめられないので、間隔と、ツールごとに止めたかで見分ける。続けて送った別のツールを、余分に 1 回止めることがある。
投稿には、確認待ちと残りの作業の一覧を付けさせる（check_pending.py）。両方に当たっても、1 回で全部を示す。
指摘に当たるかや、反しているかの判断は、Claude が行う。指摘が無いとき、読めないとき、示したことを記録できないときは、止めない。
"""
import hashlib
import json
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_pending  # noqa: E402
import effects  # noqa: E402
import events  # noqa: E402
import role  # noqa: E402

RESEND_SECONDS = 2  # 止めてからこれより早い送信は、照合した後の送り直しではない
RESPONSE_SECONDS = 60  # 一覧を示してからこれより後の送信は、別の応答の物とみなす
TEXT_MAX = 9000  # hook が返す文は、10,000 文字で切られる。check_pending.py の文も合わせた長さ

LEAD = """この送信は止めたので、まだ届いていない。確認を頼む前に、まだ照合していない過去の指摘 {count} 件と、送る文と成果物を照合する。
1. 適用範囲が当てはまる指摘に反する箇所を直す。検証や更新の漏れなら、その作業を先に終える。
2. この会話でユーザーから受けた指摘のうち、まだ保存していない物を、ツール remark で保存する。
3. もう一度送る。直した箇所があれば、照合した件数と直した内容を、文に 1 行で書く（カードだけを送るときは書かない）。

過去の指摘（新しい順）"""
AGAIN = "この送信も止めたので、まだ届いていない。先に示した過去の指摘と照合し、反する箇所を直してから、もう一度送る（照合を終えた文なら、そのまま送る）。"


def asks(data, env):
    """利用者に確認を頼む送信か。"""
    tool, given = str(data.get("tool_name")), data.get("tool_input")
    given = given if isinstance(given, dict) else {}
    if tool == "SendMessage":
        return role.of(data, env) == "thread"  # ローカルのスレッドの返信
    if tool.endswith("__request_decision"):
        return True
    kind = given.get("update_type")
    return tool.endswith("__post_message") and (kind in ("ready", "needs_you") or (kind == "result" and bool(given.get("attached_outputs"))))


def listing(found, room=TEXT_MAX):
    """指摘の一覧。room 文字を超えるときは、古い物を省く。"""
    text = LEAD.format(count=len(found))
    for n, r in enumerate(found):
        line = f"\n- {time.strftime('%Y-%m-%d', time.localtime(r['ts']))}、適用範囲「{r['scope']}」：{r['text']}"
        if len(text) + len(line) > room:
            return text + f"\n- ほか {len(found) - n} 件は、ツール remarks で読む"
        text += line
    return text


def mark(remark):
    """示した指摘を見分けるための印。"""
    return hashlib.sha256(f"{remark['scope']}\n{remark['text']}".encode()).hexdigest()[:8]


def reason(data, env, now, room=TEXT_MAX):
    """止める理由。止めないときは None。"""
    if not asks(data, env):
        return None
    path, repo, session = events.db_path(), events.repo_root(data.get("cwd") or os.getcwd()), data.get("session_id")
    tool = str(data.get("tool_name"))
    rows = events.read(path, "WHERE kind IN ('remark_check', 'compact') AND session = ?", [session])
    since = max((r["ts"] for r in rows if r["kind"] == "compact"), default=0)  # 要約の前に示した指摘は、会話に残っていないことがある
    stopped = [r for r in rows if r["kind"] == "remark_check" and r["ts"] >= since]
    known = {m for r in stopped for m in (r["summary"] or "").split()}
    found = [r for r in events.remarks(path, repo, session)[0] if mark(r) not in known and not (r["mine"] and r["ts"] >= since)]
    if found:
        events.record_here(repo=repo, session=session, kind="remark_check", tool=tool, summary=" ".join([f"指摘 {len(found)} 件を提示", *map(mark, found)]))
        return listing(found, room)
    shown = next((r["ts"] for r in reversed(stopped) if r["summary"]), None)
    if shown is None:
        return None
    mine = next((r["ts"] for r in reversed(stopped) if r["tool"] == tool and r["ts"] >= shown), None)
    if mine is None and now - shown < RESPONSE_SECONDS:
        events.record_here(repo=repo, session=session, kind="remark_check", tool=tool)
        return AGAIN
    return AGAIN if now - (mine or shown) < RESEND_SECONDS else None


def both(data, env, now):
    """確認待ちの一覧と、過去の指摘の、止める理由。止めないときは None。"""
    path, repo = events.db_path(), events.repo_root(data.get("cwd") or os.getcwd())
    found = {"check_pending": why} if (why := check_pending.reason(data, path, repo, now)) else {}
    if past := reason(data, env, now, TEXT_MAX - sum(map(len, found.values()))):
        found["check_remarks"] = past
    for hook in found:
        effects.stopped(data, hook)
    return "\n\n".join(found.values()) or None


def main():
    now = time.time()
    try:
        data = json.loads(sys.stdin.read())
        why = both(data, os.environ, now) if isinstance(data, dict) else None
    except Exception:
        return 0
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
