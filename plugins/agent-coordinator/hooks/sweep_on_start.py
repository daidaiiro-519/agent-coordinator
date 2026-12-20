#!/usr/bin/env python3
"""SessionStart のフック。コーディネーターが始まるとき、PR がマージ済みか閉じたスレッドを片づける（thread.py sweep）。

thread.py merge の後の片づけは、キャッシュが生きているスレッドを残す。そのスレッドは、キャッシュが切れた後に、誰かが sweep を動かすまで残る。
このフックが、コーディネーターの起動のたびに動かす。出力は会話に入れない。失敗しても、セッションの開始を止めない。
動かすのは、入力の agent_type が agent-coordinator:coordinator のときだけ（スレッドは動かさない）。
"""
import json
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import role
import pathlib
import subprocess
import sys

THREAD = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "thread.py"


def should_run(raw_input):
    try:
        data = json.loads(raw_input)
    except ValueError:
        return None
    if not isinstance(data, dict) or role.of(data) != "coordinator":
        return None
    return data.get("cwd") or None


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    cwd = should_run(raw_input)
    if cwd:
        try:
            subprocess.run([sys.executable, str(THREAD), "sweep"], cwd=cwd, capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            pass
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
