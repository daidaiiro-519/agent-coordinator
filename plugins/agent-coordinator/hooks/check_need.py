"""確認のカードを送る前に、利用者の判断が必要かを照合させる。check_remarks.py が使う。

カードを、質問ごとに一度だけ止める。Claude は、判断が不要ならカードを送らずに作業を進め、必要なら同じ質問でもう一度送る。
必要かどうかの判断は、Claude が行う。止めたことを記録できないときは、止めない（check_remarks.py の main が例外を受ける）。
"""
import difflib

import events

PASS_SECONDS = 600  # 同じ質問の送り直しは、この間は止めない
REWORD_SECONDS = 120  # 言い回しを直した送り直しは、この間は止めない。長くすると、別の作業の似た質問を照合せずに通す
REWORD_RATIO = 0.6
RESEND_SECONDS = 2  # 止めてからこれより早い送信は、照合した後の送り直しではない

LEAD = """このカードは止めたので、まだ届いていない。送る前に、ユーザーの判断が必要かを照合する。
判断が必要：
- 取り消せない操作か、ほかの人やプロジェクトの外に影響する操作（main へのマージ、公開、本番の変更、データの削除、外部への送信、購入）
- 目的や成果物がユーザーの希望で変わり、これまでの発言と資料からは決まらない選択
- ユーザー、プロジェクトの指示、実行環境の制限が、ユーザーの承認を求めている操作
判断が不要：
- 取り消せる作業（ブランチの作成、ファイルの編集、テスト、PR を開くこと）
- 推奨する案で進めて、後から変えられる選択
- ユーザーが、これまでの発言で承認を済ませた操作と、確認は要らないと伝えた種類の操作
不要なら、カードを送らずに推奨する案で進める。別のツールで同じことを聞かない。確認せずに決めたことは、結果の返信に 1 行で書く。
必要なら、同じ質問でもう一度送る。必要な部分と不要な部分が混ざっているときは、必要な部分だけを聞く。"""


def question(data):
    """確認のカードの質問。カードでないときと、質問が無いときは None。"""
    given = data.get("tool_input")
    if not str(data.get("tool_name")).endswith("__request_decision") or not isinstance(given, dict):
        return None
    return events.clip(given.get("question")) or None  # 保存する形に合わせる


def same(asked, row, now):
    """止めたことのある質問の、送り直しか。"""
    past, age = row["summary"] or "", now - row["ts"]
    return asked == past or age < REWORD_SECONDS and difflib.SequenceMatcher(None, asked, past).ratio() >= REWORD_RATIO


def reason(data, path, repo, now):
    """止める理由。止めないときは None。"""
    asked, session = question(data), data.get("session_id")
    if not asked:
        return None
    where, args = "WHERE kind = 'need_check' AND session = ? AND ts > ?", [session, now - PASS_SECONDS]
    again = [r for r in events.read(path, where, args) if same(asked, r, now)]
    if again:
        return LEAD if now - min(r["ts"] for r in again) < RESEND_SECONDS else None
    events.record_here(repo=repo, session=session, kind="need_check", tool=data.get("tool_name"), summary=asked)
    return LEAD if events.read(path, where, args) else None  # 読めない場所に記録したときは、送り直しも止め続けるので、止めない
