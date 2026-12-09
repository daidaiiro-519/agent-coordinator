#!/usr/bin/env python3
"""TaskCreated フック。共有のタスク一覧にある作業の題名が「子の名前: 目的」の形かを確かめる。"""
import json
import os
import re
import sys

SUBJECT_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*: \S.*$")

MESSAGE = (
    "作業の題名は『子の名前: 目的』の形にしてください"
    "（例：fix-warning: ビルドの警告が無害か調べる）。"
    "子の名前は小文字の英数字をハイフンでつなぎます。"
)


def check(env, raw_input, stderr):
    """終了コードを返す。2 のときだけ作業の作成を取り消す。"""
    if not env.get("CLAUDE_CODE_TASK_LIST_ID"):
        return 0
    try:
        subject = json.loads(raw_input).get("task_subject")
    except (ValueError, AttributeError):
        return 0
    if not isinstance(subject, str):
        return 0
    if SUBJECT_PATTERN.match(subject):
        return 0
    print(MESSAGE, file=stderr)
    return 1


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    return check(os.environ, raw_input, sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
