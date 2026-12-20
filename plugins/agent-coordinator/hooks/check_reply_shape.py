#!/usr/bin/env python3
"""Stop フック。コーディネーターの、承認を頼む返事の形を確かめる。

次のどちらかのとき、標準エラーに文を出して終了コード 2 で終わる（モデルは返事を言い直す）。
1. 承認待ちの印（thread.py merge が「人の承認が要る」で止まったときに置く）があるのに、返事の先頭の 1 行に承認画面の場所が無い。
   先頭の 1 行に場所がある返事が出たら、印を「頼んだ」に変え、それ以降の返事は確かめない。
2. 返事に、承認画面の場所と「承認」の語があるのに、先頭の 1 行に場所が無い。
承認画面の場所は、Artifact の URL か、approval を含む .html のファイルの場所。空行は行に数えない。
言い直しの最中（stop_hook_active が true）と、コーディネーター以外では、何もしない。
"""
import json
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import role
import os
import pathlib
import re
import subprocess
import sys

LOCATION = re.compile(r"https://claude\.ai/(?:code/)?artifact/[^\s`'\"()<>]+|[^\s`'\"()<>]*approval[^\s`'\"()<>]*\.html")

MESSAGE = (
    "承認を頼む返事は、承認画面の場所（URL か HTML のファイルの場所）を、先頭の 1 行にしてください。"
    "説明は 2 行目からにします。"
)
PENDING_MESSAGE = (
    "人の承認が要る PR があります（スレッド：{names}）。Skill approval-screen で承認画面を作り、"
    "その場所（Artifact の URL か HTML のファイルの場所）を返事の先頭の 1 行にして、利用者に承認を頼んでください。"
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
        if not isinstance(data, dict) or data.get("stop_hook_active") or role.of(data, env) != "coordinator":
            return 0
        message = data.get("last_assistant_message")
        if not isinstance(message, str):
            return 0
        lines = [line for line in message.splitlines() if line.strip()]
        first_ok = bool(lines and LOCATION.search(lines[0]))
        marks = pending(data.get("cwd") if isinstance(data.get("cwd"), str) else None)
        if marks:
            if first_ok:
                for f in marks:
                    f.rename(f.with_name(f.name + ".asked"))
                return 0
            print(PENDING_MESSAGE.format(names="、".join(f.name for f in marks)), file=stderr)
            return 2
        if first_ok or "承認" not in message or not LOCATION.search(message):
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
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
