#!/usr/bin/env python3
"""PreToolUse（Write・Edit・MultiEdit・NotebookEdit）のフック。役割ごとに、書いてはいけない場所への書き込みを止める。

スレッド（入力の agent_type が agent-coordinator:thread か、環境変数 AGENT_COORDINATOR_ROLE=thread）：memory（~/.claude/projects/<プロジェクト>/memory/ の下）に書くのを止める。
プロジェクトの要点は memory の MEMORY.md に置き、書き換えるのはコーディネーターだけ。スレッドは、返事に「要点の変更」を書く。
コーディネーター（agent_type が agent-coordinator:coordinator）：memory と /tmp（一時ファイル）のほかに書くのを止める。ファイルを書くことは作業なので、スレッドに渡す。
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
COORDINATOR_MESSAGE = (
    "コーディネーターが書くのは、memory の要点と、/tmp の下の一時ファイルだけです。"
    "ほかのファイルを書くことは作業なので、スレッドに渡してください。"
)
MESSAGE = (
    "スレッドは memory に書きません。プロジェクトの要点は、コーディネーターだけが書き換えます。"
    "要点を直したいときは、返信に「要点の変更：〈前の行〉→〈後の行〉」と書いてください。"
)


PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$", re.M)


def targets(data):
    """書き込む先のファイル。Claude Code は file_path、Codex の apply_patch は、パッチの文（tool_input.command）の中のファイルの行。"""
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        return []
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    if isinstance(target, str):
        return [target]
    patch = tool_input.get("command")
    if not isinstance(patch, str):
        return []
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else ""
    return [os.path.join(cwd, (a or b).strip()) for a, b in PATCH_FILE.findall(patch)]


def decide(raw_input, env=None):
    """止めるときは、PreToolUse の deny を表す辞書を返す。止めないときは None。"""
    env = os.environ if env is None else env
    try:
        data = json.loads(raw_input)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    who = role.of(data, env)
    if not who:
        return None
    for target in targets(data):
        path = os.path.normpath(target).replace("\\", "/")
        memory = bool(MEMORY_PATH.search(path))
        if who == "coordinator":
            if not (memory or path == "/tmp" or path.startswith("/tmp/")):
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": COORDINATOR_MESSAGE}}
        elif memory:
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
