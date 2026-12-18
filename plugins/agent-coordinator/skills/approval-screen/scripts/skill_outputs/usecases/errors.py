"""ユースケースが利用者へ返す失敗。メッセージに、利用者が次にすべきことを書く。"""

from __future__ import annotations


class UsecaseError(Exception):
    """ユースケースを進められなかった。"""
