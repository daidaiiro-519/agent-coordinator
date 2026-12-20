"""CLI の共通の部分。結果は JSON を標準出力に出し、失敗の理由は標準エラーへ出す。"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Callable

from skill_outputs.entries import use_utf8
from skill_outputs.usecases.errors import UsecaseError


def run(args: argparse.Namespace, action: Callable[[argparse.Namespace], dict]) -> int:
    """action の結果を JSON で出す。失敗は終了コード 1、違反があるとき（ok が false）も 1。"""
    use_utf8()  # Windows でも、UTF-8 で出す
    try:
        result = action(args)
    except UsecaseError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok", True) is not False else 1
