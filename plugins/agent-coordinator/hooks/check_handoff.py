#!/usr/bin/env python3
"""PreToolUse（PC でセッションを始める start_remote_control）のフック。保存した指摘と、ほかのスレッドが担当中の作業を、PC への依頼に入れさせる。

PC で動くスレッドは、ライブラリの指摘と担当を読めない。そこで、依頼文（instructions）にすべて入るまで止め、入れる文を理由に書く。
依頼と重なる作業があるかは、Claude が判断する。重なれば、PC では始めずに、担当中のスレッドに渡す。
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

STOPPED = """この操作は止めたので、PC のセッションはまだ始まっていない。{overlap}次の文を、変えずに instructions の最後に加えて、もう一度呼ぶ。

{text}"""
OVERLAP = "PC で変更する対象が、下の「担当中の作業」と重なるなら、PC では始めずに、担当中のスレッドに依頼を渡し（ツール message_thread。無ければ返信先に伝える）、渡したことをユーザーに伝える。重ならなければ、"
REMARKS = "過去の指摘（ユーザーの発言の原文）。作業の前に読み、適用範囲が当てはまる指摘に反しないようにする。終える前に、成果物をもう一度照合する。"
CLAIMS = "ほかのスレッドが担当中の作業。同じ対象は変更しない。変更が必要になったら、変更せずに、そのことを報告する。"


def handed(path, repo, session):
    """渡す物。戻り値: (指摘 [(原文, 行)], 担当 [(対象, 行)])。長すぎるときは、古い指摘を省く。"""
    size, remarks = 0, []
    claims = [(c["target"], f"- 対象「{c['target']}」、内容「{c['work']}」、スレッド {c['name']}") for c in events.claims(path, repo, session)[0] if not c["mine"]]
    for r in events.remarks(path, repo)[0]:
        line = f"- 適用範囲「{r['scope']}」：{r['text']}"
        size += len(line)
        if size > TEXT_MAX - sum(len(c) for _, c in claims):
            break
        remarks.append((r["text"], line))
    return remarks, claims


def reason(data, env, now):
    """止める理由。止めないときは None。"""
    if not in_thread(data, env):
        return None
    path, repo, session = events.db_path(), events.repo_root(data.get("cwd") or os.getcwd()), data.get("session_id")
    remarks, claims = handed(path, repo, session)
    given = " ".join(str((data.get("tool_input") or {}).get("instructions") or "").split())
    if all(text in given for text, _ in remarks + claims):
        return None
    if len(events.read(path, "WHERE kind = 'handoff_check' AND session = ? AND ts > ?", [session, now - STOP_SECONDS])) >= STOP_MAX:
        return None
    events.record(path, repo=repo, session=session, kind="handoff_check", summary=f"指摘 {len(remarks)} 件、担当 {len(claims)} 件を提示")
    parts = ["\n".join([lead, *(line for _, line in found)]) for lead, found in ((REMARKS, remarks), (CLAIMS, claims)) if found]
    return STOPPED.format(overlap=OVERLAP if claims else "", text="\n\n".join(parts))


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
