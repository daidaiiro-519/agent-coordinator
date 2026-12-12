#!/usr/bin/env python3
"""PreToolUse（Write・Edit・MultiEdit・NotebookEdit）のフック。スレッドが memory に書くのを止める。

プロジェクトの要点は memory の MEMORY.md に置き、書き換えるのはコーディネーターだけ。スレッドは、返事に「要点の変更」を書く。
止めるのは、役割がスレッド（入力の agent_type が agent-coordinator:thread か、環境変数 AGENT_COORDINATOR_ROLE=thread）で、
書き先が ~/.claude/projects/<プロジェクト>/memory/ の下のときだけ。memory の場所を設定で変えている場合（autoMemoryDirectory）と、
Bash で書く場合は、止められない（規則で書かないよう言うだけ）。
"""
import json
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
    if data.get("agent_type") != "agent-coordinator:thread" and env.get("AGENT_COORDINATOR_ROLE") != "thread":
        return None
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(target, str) or not MEMORY_PATH.search(os.path.normpath(target).replace("\\", "/")):
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": MESSAGE}}


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    result = decide(raw_input)
    if result:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
