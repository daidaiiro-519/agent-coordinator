"""jsonschema の読み込み：skill_outputs と builder_evaluate が同じ規則を読むための共有の場所。ほかのパッケージを読まない。"""

from __future__ import annotations


class Unavailable(Exception):
    """jsonschema が使えない。メッセージに、利用者が次にすべきことを書く。"""


def load_jsonschema():
    """jsonschema を返す。入っていない ・ 4.24 未満（unevaluatedProperties と $ref の組を誤って弾く）なら Unavailable。"""
    try:
        import jsonschema
    except ImportError as error:
        raise Unavailable("jsonschema が入っていない。`uv run scripts/cli.py …` で動かすか、`pip install \"jsonschema>=4.24\" jinja2` で入れて、やり直す") from error
    from importlib.metadata import version

    installed = tuple(int(part) for part in version("jsonschema").split(".")[:2] if part.isdigit())
    if installed < (4, 24):
        raise Unavailable("jsonschema を 4.24 以上にする（uv run で動かすか、pip で上げる）。いまは " + version("jsonschema") + " で、unevaluatedProperties を誤って弾く")
    return jsonschema
