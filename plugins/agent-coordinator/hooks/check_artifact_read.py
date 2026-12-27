#!/usr/bin/env python3
"""PreToolUse（Artifact）のフック。コーディネーターが Artifact の本文を読むのを止める。

Artifact の本文は大きく（1 回に数万トークン）、コーディネーターの文脈を膨らませる。画面の確認は、スレッドの報告の欄（承認の証拠の URL）に頼る。
止めるのは、役割がコーディネーター（入力の agent_type が agent-coordinator:coordinator）で、action が read のときだけ。
"""
import json
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import role
from role import save_stop
import sys

MESSAGE = (
    "コーディネーターは Artifact の本文を読みません（1 回に数万トークンで、文脈を膨らませるため）。"
    "画面の確認はスレッドに頼み、報告の「承認の証拠」の URL を利用者に渡してください。"
)


def decide(raw_input):
    """止めるときは、PreToolUse の deny を表す辞書を返す。止めないときは None。"""
    try:
        data = json.loads(raw_input)
    except ValueError:
        return None
    if not isinstance(data, dict) or role.of(data) != "coordinator":
        return None
    tool_input = data.get("tool_input")
    if data.get("tool_name") != "Artifact" or not isinstance(tool_input, dict) or tool_input.get("action") != "read":
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": MESSAGE}}


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    result = decide(raw_input)
    if result:
        save_stop(json.loads(raw_input), "check_artifact_read")
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
