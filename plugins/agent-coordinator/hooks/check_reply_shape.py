#!/usr/bin/env python3
"""Stop フック。コーディネーターの、承認を頼む返事の形を確かめる。

返事に、承認画面の場所（Artifact の URL か、approval を含む .html のファイルの場所）と「承認」の語があるのに、
空行を除いた先頭の 1 行に場所が無いとき、標準エラーに文を出して終了コード 2 で終わる（モデルは返事を言い直す）。
言い直しの最中（stop_hook_active が true）と、コーディネーター以外では、何もしない。
"""
import json
import os
import re
import sys

LOCATION = re.compile(r"https://claude\.ai/(?:code/)?artifact/[^\s`'\"()<>]+|[^\s`'\"()<>]*approval[^\s`'\"()<>]*\.html")

MESSAGE = (
    "承認を頼む返事は、承認画面の場所（URL か HTML のファイルの場所）を、先頭の 1 行にしてください。"
    "説明は 2 行目からにします。"
)


def check(env, raw_input, stderr):
    """終了コードを返す。2 のときだけ、返事の言い直しを求める。"""
    try:
        data = json.loads(raw_input)
        if not isinstance(data, dict) or data.get("stop_hook_active") or data.get("agent_type") != "agent-coordinator:coordinator":
            return 0
        message = data.get("last_assistant_message")
        if not isinstance(message, str) or "承認" not in message or not LOCATION.search(message):
            return 0
        lines = [line for line in message.splitlines() if line.strip()]
        if lines and LOCATION.search(lines[0]):
            return 0
        print(MESSAGE, file=stderr)
        return 2
    except Exception:
        return 0


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    return check(os.environ, raw_input, sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
