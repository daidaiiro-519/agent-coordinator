#!/usr/bin/env python3
"""SessionStart のフック。会話の始まりに、役割ごとの処理を 1 つ行う。

- コーディネーター（入力の agent_type が agent-coordinator:coordinator）：PR がマージ済みか閉じたスレッドを片づける（thread.py sweep）。
  thread.py merge の後の片づけは、キャッシュが生きているスレッドを残す。そのスレッドは、キャッシュが切れた後に、誰かが sweep を動かすまで残る。
  このフックが、コーディネーターの起動のたびに動かす。出力は会話に入れない。
- スレッド：会話が要約された直後（source が compact）に、保存した指摘の全部を会話に入れる。前に渡した指摘は、要約で失われることがあるため。
  ルールの本文は restore_rules.py が入れる。hook が 1 回に返せる文字数には上限があるので、指摘は、このフックが別の出力で返す。

失敗しても、セッションの開始を止めない。
"""
import json
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import role
import os
import pathlib
import subprocess
import sys

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"
THREAD = SCRIPTS / "thread.py"
LEAD = "会話が要約されたので、保存した指摘を渡し直す。"


def remarks_after_compact(data):
    """要約の直後のスレッドに渡す文。渡さないときは None。クラウドでは役割が入力に無いので、スレッドのルールを呼んだかを、ログで判断する。"""
    if data.get("source") != "compact" or data.get("agent_id"):
        return None
    sys.path.insert(0, str(SCRIPTS))
    import events
    session = data.get("session_id")
    if role.of(data) != "thread" and "thread-rules" not in events.rules_read(events.db_path(), session):
        return None
    found = events.new_remarks(events.repo_root(data.get("cwd") or os.getcwd()), session, again=True)
    return LEAD + events.remarks_text(found) if found else None


def main():
    try:
        data = json.loads(sys.stdin.read())
        if not isinstance(data, dict):
            return 0
        if role.of(data) == "coordinator":
            if data.get("cwd"):
                subprocess.run([sys.executable, str(THREAD), "sweep"], cwd=data["cwd"], capture_output=True, timeout=60)
        elif text := remarks_after_compact(data):
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}, ensure_ascii=False))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
