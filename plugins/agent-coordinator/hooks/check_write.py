#!/usr/bin/env python3
"""PreToolUse（Write・Edit・MultiEdit・NotebookEdit）のフック。スレッドが memory（~/.claude/projects/<プロジェクト>/memory/ の下）に書くのを止める。

プロジェクトの要点は memory の MEMORY.md に置き、書き換えるのはコーディネーターだけ。スレッドは、返事に「要点の変更」を書く。
memory の場所を設定で変えている場合（autoMemoryDirectory）と、Bash で書く場合は、止められない。
"""
import json
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import role
from role import save_stop
import os
import re
import sys

MEMORY_PATH = re.compile(r"(^|/)\.claude/projects/[^/]+/memory(/|$)")
MESSAGE = (
    "スレッドは memory に書きません。プロジェクトの要点は、コーディネーターだけが書き換えます。"
    "要点を直したいときは、返信に「要点の変更：〈前の行〉→〈後の行〉」と書いてください。"
)


def decide(raw_input, env=None):
    """止めるときは、PreToolUse の deny を表す辞書を返す。止めないときは None。"""
    env = os.environ if env is None else env
    try:
        data = json.loads(raw_input)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    if role.of(data, env) != "thread":
        return None
    tool_input = data.get("tool_input")
    target = (tool_input.get("file_path") or tool_input.get("notebook_path")) if isinstance(tool_input, dict) else None
    if isinstance(target, str) and MEMORY_PATH.search(os.path.normpath(target).replace("\\", "/")):
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": MESSAGE}}
    return None


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    result = decide(raw_input)
    if result:
        save_stop(json.loads(raw_input), "check_write")
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
