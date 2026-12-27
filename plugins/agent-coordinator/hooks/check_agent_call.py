#!/usr/bin/env python3
"""PreToolUse（Agent）のフック。コーディネーターが Agent ツールでサブエージェントを呼ぶのを止める。

サブエージェントに調べさせると、結果がコーディネーターの文脈に入り、作業をスレッドに渡すルールの抜け道になる。
Agent ツールは外さない（スレッドに使う Agent を選ぶとき、Agent ツールに出る一覧を見るため）。
止めるのは、役割がコーディネーター（入力の agent_type が agent-coordinator:coordinator）のときだけ。
"""
import json
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import role
from role import save_stop
import sys

MESSAGE = (
    "コーディネーターは、Agent ツールでサブエージェントを呼びません（調べることも作業なので、スレッドに渡します）。"
    "スレッドのツール start（thread.py start）でスレッドを立ててください。"
)


def decide(raw_input):
    """止めるときは、PreToolUse の deny を表す辞書を返す。止めないときは None。"""
    try:
        data = json.loads(raw_input)
    except ValueError:
        return None
    if not isinstance(data, dict) or role.of(data) != "coordinator":
        return None
    if data.get("tool_name") not in ("Agent", "Task"):
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": MESSAGE}}


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    result = decide(raw_input)
    if result:
        save_stop(json.loads(raw_input), "check_agent_call")
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
