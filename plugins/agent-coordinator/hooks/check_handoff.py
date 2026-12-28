#!/usr/bin/env python3
"""PreToolUse（PC でセッションを始める start_remote_control）のフック。保存した指摘と、ほかのスレッドが担当中の作業を、PC への依頼に入れさせる。

PC で動くスレッドは、ライブラリの指摘と担当を読めない。そこで、一度止めて、両方の一覧を理由に書く。
- 指摘：どれが依頼に当てはまるかは、Claude が選ぶ。1 件でも入っているか、一覧を示した後（STOP_SECONDS の間）なら、止めない。
- 担当：重複を防ぐために、全部が入るまで止める。依頼と重なるかは、Claude が判断する。重なれば、PC では始めずに、担当中のスレッドに渡す。
渡す物が無いとき、読めないとき、STOP_MAX 回止めたときは、止めない。
"""
import json
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import effects  # noqa: E402
import events  # noqa: E402
from check_claims import in_thread  # noqa: E402

STOP_MAX, STOP_SECONDS = 3, 600
TEXT_MAX = 7000  # hook が返す文は、10,000 文字で切られる

STOPPED = """この操作は止めたので、PC のセッションはまだ始まっていない。{overlap}次の{what}を instructions の最後に加えて、もう一度呼ぶ。

{text}"""
OVERLAP = "PC で変更する対象が、下の「担当中の作業」と重なるなら、PC では始めずに、担当中のスレッドに依頼を渡す。重ならなければ、"
REMARKS = "過去の指摘（ユーザーの発言の原文）。作業の前に読み、反しないようにする。終える前に、成果物をもう一度照合する。"
CLAIMS = "ほかのスレッドが担当中の作業。同じ対象は変更しない。変更が必要になったら、変更せずに、そのことを報告する。"


def reason(data, env, now):
    """止める理由。止めないときは None。"""
    if not in_thread(data, env):
        return None
    path, repo, session = events.db_path(), events.repo_root(data.get("cwd") or os.getcwd()), data.get("session_id")
    given = " ".join(str((data.get("tool_input") or {}).get("instructions") or "").split())
    claims = [c for c in events.claims(path, repo, session)[0] if not c["mine"]]
    remarks = events.remarks(path, repo)[0]
    stops = len(events.read(path, "WHERE kind = 'handoff_check' AND session = ? AND ts > ?", [session, now - STOP_SECONDS], own=True))
    if stops or any(r["text"] in given for r in remarks):
        remarks = []
    if stops >= STOP_MAX or not remarks and all(c["target"] in given for c in claims):
        return None
    events.record(path, repo=repo, session=session, kind="handoff_check", summary=f"指摘 {len(remarks)} 件、担当 {len(claims)} 件を提示")
    lines = [f"- 対象「{c['target']}」、内容「{c['work']}」、スレッド {c['name']}" for c in claims]
    parts = ["\n".join([CLAIMS, *lines])] * bool(claims) + ["\n".join([REMARKS, *events.remark_lines(remarks, TEXT_MAX - sum(map(len, lines)))])] * bool(remarks)
    what = "、".join(["担当中の作業の全部"] * bool(claims) + ["過去の指摘のうち、この依頼に当てはまる物（無ければ加えない）"] * bool(remarks))
    return STOPPED.format(overlap=OVERLAP if claims else "", what=what, text="\n\n".join(parts))


def main():
    now = time.time()
    try:
        data = json.loads(sys.stdin.read())
        why = reason(data, os.environ, now) if isinstance(data, dict) else None
    except Exception:
        return 0
    if why:
        effects.stopped(data, "check_handoff")
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
