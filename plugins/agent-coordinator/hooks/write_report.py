#!/usr/bin/env python3
"""PreToolUse（SendMessage）のフック。スレッドが SendMessage で返す報告を、$CLAUDE_JOB_DIR/tmp/report.md に上書きで書く。

thread.py list の「報告」の欄が、このファイルを指す。スレッドだけ（agent_type が agent-coordinator:thread か、AGENT_COORDINATOR_ROLE=thread）。
止めない（deny は返さない）。書けなくても何も返さず、終了コード 0 で終わる。
"""
import json
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import role
import os
import pathlib
import sys


def write(env, raw_input):
    try:
        data = json.loads(raw_input)
        if not isinstance(data, dict) or data.get("tool_name") != "SendMessage":
            return
        if role.of(data, env) != "thread":
            return
        tool_input = data.get("tool_input")
        message = tool_input.get("message") if isinstance(tool_input, dict) else None
        job_dir = env.get("CLAUDE_JOB_DIR")
        if not isinstance(message, str) or not job_dir:
            return
        path = pathlib.Path(job_dir) / "tmp" / "report.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(message, encoding="utf-8")
    except Exception:
        return


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    write(os.environ, raw_input)
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
