"""標準入出力を UTF-8 にする。hook、MCP のサーバー、thread.py が、動き始めに呼ぶ。

Windows では、パイプにつないだ Python の標準入出力の既定が cp932 などになる。UTF-8 で読み書きする相手（Claude Code、Codex）と日本語が合わず、
ツールの説明も、hook の理由も、渡された日本語の引数も化ける（日本語の引数では、読めずに落ちる）。OS によらず UTF-8 にそろえる。
Linux（UTF-8 の環境）では、何も変わらない。子プロセスとのやり取りは、subprocess に encoding="utf-8" を渡して、同じく UTF-8 にする。
"""
import io
import sys


def use():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):  # テストが差し替えた StringIO などは、そのまま
            # errors は元のまま（encoding だけを渡すと strict に戻り、stderr の backslashreplace などが外れる）
            stream.reconfigure(encoding="utf-8", errors=stream.errors, **({} if stream is sys.stdin else {"newline": "\n"}))
