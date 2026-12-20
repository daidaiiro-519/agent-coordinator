"""入口（CLI と MCP サーバー）の共通の部分。"""

from __future__ import annotations

import io
import sys


def use_utf8() -> None:
    """標準入出力を UTF-8 にする（出力の改行は \\n）。入口の最初に呼ぶ。

    Windows では、パイプにつないだ標準入出力の既定が cp932 などになる。UTF-8 で読み書きする相手（Claude Code、Codex）と日本語が合わず、
    道具の説明も引数も化けるので、OS によらず UTF-8 にそろえる。Linux（UTF-8 の環境）では、何も変わらない。
    """
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):  # テストが差し替えた StringIO などは、そのまま
            # errors は元のまま（encoding だけを渡すと strict に戻り、stderr の backslashreplace などが外れる）
            stream.reconfigure(encoding="utf-8", errors=stream.errors, **({} if stream is sys.stdin else {"newline": "\n"}))
