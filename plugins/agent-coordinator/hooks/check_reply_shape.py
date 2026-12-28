#!/usr/bin/env python3
"""Stop フック。コーディネーターの、承認を頼む返事の形を確かめる。

承認待ちの印（thread.py merge が「人の承認が要る」で止まったときに置く）があるのに、返事の先頭の 1 行に PR の URL が無いとき、
標準エラーに文を出して終了コード 2 で終わる（モデルは返事を言い直す）。空行は行に数えない。
先頭の 1 行に PR の URL がある返事が出たら、印を「頼んだ」に変え、それ以降の返事は確かめない。
言い直しの最中（stop_hook_active が true）は、印だけを変え、もう一度の言い直しは求めない。コーディネーター以外では、何もしない。
"""
import json
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import role
from role import save_stop
import os
import pathlib
import re
import subprocess
import sys

PULL = re.compile(r"https://[^\s/]+/[^\s/]+/[^\s/]+/pull/\d+")

PENDING_MESSAGE = (
    "人の承認が要る PR があります（スレッド：{names}）。PR の URL を返事の先頭の 1 行に書き、"
    "続けて変更の要点と検証結果を書いて、利用者に承認を頼んでください。"
)


def pending(cwd):
    """承認待ちの印（まだ頼んでいない物）のファイルの一覧を返す。"""
    try:
        r = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=cwd or None, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
        if r.returncode or not r.stdout.strip():
            return []
        d = pathlib.Path(cwd or ".") / r.stdout.strip() / "agent-coordinator" / "approval-pending"
        return sorted(f for f in d.iterdir() if f.is_file() and not f.name.endswith(".asked"))
    except Exception:
        return []


def check(env, raw_input, stderr):
    """終了コードを返す。2 のときだけ、返事の言い直しを求める。"""
    try:
        data = json.loads(raw_input)
        if not isinstance(data, dict) or role.of(data, env) != "coordinator":
            return 0
        message = data.get("last_assistant_message")
        if not isinstance(message, str):
            return 0
        lines = [line for line in message.splitlines() if line.strip()]
        marks = pending(data.get("cwd") if isinstance(data.get("cwd"), str) else None)
        if not marks:
            return 0
        if lines and PULL.search(lines[0]):
            for f in marks:
                f.rename(f.with_name(f.name + ".asked"))
            return 0
        if data.get("stop_hook_active"):
            return 0
        print(PENDING_MESSAGE.format(names="、".join(f.name for f in marks)), file=stderr)
        return 2
    except Exception:
        return 0


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    code = check(os.environ, raw_input, sys.stderr)
    if code == 2:
        save_stop(json.loads(raw_input), "check_reply_shape")
    return code


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
