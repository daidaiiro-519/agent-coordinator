#!/usr/bin/env python3
"""SessionStart フック。Claude Projects の会話で、決まりの skill を呼ぶよう会話に伝える。"""
import json
import os
import sys

START_MESSAGE = (
    "この会話は Claude Projects の会話です。"
    "プロジェクトの会話（コーディネーター）なら Skill「agent-coordinator:coordinator-rules」を、"
    "スレッドなら Skill「agent-coordinator:thread-rules」を、"
    "この会話でまだ呼んでいなければ、返事や作業を始める前に呼んで、その決まりに従ってください。"
)

COMPACT_MESSAGE = (
    "会話が要約に置き換わりました。"
    "プロジェクトの会話（コーディネーター）なら Skill「agent-coordinator:coordinator-rules」を、"
    "スレッドなら Skill「agent-coordinator:thread-rules」を、"
    "決まりの本文が会話に無ければ呼び直して、その決まりに従ってください。"
)


def inject(env, raw_input, stdout):
    """終了コードを返す。Claude Projects の会話のときだけ、additionalContext を書き出す。"""
    if env.get("CLAUDE_CODE_PROJECTS_SESSION") != "1":
        return 0
    try:
        data = json.loads(raw_input)
    except ValueError:
        return 0
    if not isinstance(data, dict):
        return 0
    text = COMPACT_MESSAGE if data.get("source") == "compact" else START_MESSAGE
    output = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
    print(json.dumps(output, ensure_ascii=False), file=stdout)
    return 0


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    return inject(os.environ, raw_input, sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
