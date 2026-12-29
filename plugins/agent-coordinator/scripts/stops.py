"""hook が操作を止めたことの保存。操作を止める hook が、止めるときに stopped を呼び、ログに kind = hook_stop の行を足す。

止めた回数の集計や、効果の判断はしない（ツール events で行を取り出して、AI が行う）。ファイルを書くツール、公開するページ、シェルのヒアドキュメントの本文は保存しない。保存の失敗では、作業を止めない。
"""
import json
import os
import re

import events

TEXT_MAX = 1000
FILES = ("Write", "Edit", "MultiEdit", "NotebookEdit")
HEREDOC = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*\n).*?(\n[ \t]*\3[ \t]*(?=\n|$)|\Z)", re.S)
BODIES = ("content", "html", "edits", "files")  # 公開するページの本文。保存しない


def flat(value, name=""):
    if isinstance(value, dict):
        return " ／ ".join(filter(None, (flat(v, k) for k, v in value.items())))
    if isinstance(value, list):
        return " ／ ".join(filter(None, (flat(v, name) for v in value)))
    return "" if value in (None, "") else f"{name}：{value}" if name else str(value)


def content(data):
    """止めた操作の、保存する内容。"""
    given = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    if data.get("tool_name") in FILES and "command" not in given:
        return str(given.get("file_path") or given.get("notebook_path") or "")
    if set(given) <= {"command", "description", "timeout", "run_in_background"} and "command" in given:
        return HEREDOC.sub(r"\1（本文）\4", str(given["command"]))
    return flat({k: v for k, v in given.items() if k not in BODIES})


def stopped(data, hook):
    """hook が操作を止めたことを保存する。tool 列は hook の名前。"""
    try:
        summary = dict(operation=str(data.get("tool_name")), text=events.clip(content(data), TEXT_MAX))
        events.record_here(repo=events.repo_root(data.get("cwd") or os.getcwd()), session=data.get("session_id"), agent_id=data.get("agent_id"),
                           thread=os.environ.get("AGENT_COORDINATOR_THREAD"), kind="hook_stop", tool=hook, summary=json.dumps(summary, ensure_ascii=False))
    except Exception:
        pass
