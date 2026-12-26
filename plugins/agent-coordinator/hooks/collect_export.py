#!/usr/bin/env python3
"""PC のログの回収のフック（PostToolUse、ツール export）。

クラウドの会話が、PC の agent-coordinator のツール export を呼んだとき、結果の中の行をライブラリに保存し、会話には件数だけを渡す。
export の結果でないとき、ライブラリが無いとき（PC の会話）は、何もしない。
"""
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import events  # noqa: E402

FOUND = re.compile(re.escape(events.PACK) + r"[A-Za-z0-9+/=]+")


def save(found):
    try:
        got, new = events.collect(found.group(0))
        return f"ライブラリに保存した（受け取った {got} 件のうち、新しい分は {new} 件）"
    except Exception as problem:
        return f"ライブラリに保存できなかった（{type(problem).__name__}: {problem}）"


def replace(value):
    """結果の形（文、またはその入れ子）を変えずに、ログの文だけを件数に置き換える。"""
    if isinstance(value, str):
        return FOUND.sub(save, value)
    if isinstance(value, list):
        return [replace(v) for v in value]
    if isinstance(value, dict):
        return {k: replace(v) for k, v in value.items()}
    return value


def main():
    data = json.loads(sys.stdin.read())
    before = data.get("tool_response")
    if not events.library():
        return 0
    after = replace(before)
    if after != before:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": after}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
