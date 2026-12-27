#!/usr/bin/env python3
"""確認待ちと残りの作業の一覧を、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

会話の動かし方は、smoke_remarks.py と同じ。2 つのスレッドが確認を待ち、1 つのスレッドが作業中のときに、別のスレッドの作業を終わらせる。
使い方：python3 tests/smoke_pending.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import json
import pathlib
import sys
import tempfile

from smoke_claims import PAGES, WAKE
from smoke_remarks import Talk

THREADS = {"cmsg_search": "検索画面の改善", "cmsg_list": "一覧画面の改善", "cmsg_order": "注文画面の改善", "cmsg_help": "ヘルプの改善"}


def main(model):
    root = pathlib.Path(tempfile.mkdtemp(prefix="pending-"))
    (root / "library").mkdir()
    (root / "threads.txt").write_text("\n".join(f"{k}　{v}" for k, v in THREADS.items()), encoding="utf-8")
    checks = []

    def check(name, ok):
        checks.append(ok)
        print(f"{'OK' if ok else 'NG'}\t{name}")

    def last(talk):
        return next((p["text"] for p in map(json.loads, reversed(talk.posts())) if p.get("update_type") not in (None, "progress")), "")

    search, page, order, helped = (Talk(root, n, "スレッド", model, PAGES) for n in ("search", "list", "order", "help"))
    boss = Talk(root, "boss", "コーディネーター", model)

    def say(talk, text, more=False):
        talk.say(WAKE.format(ts=f"cmsg_{talk.name}", text=text), more)

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda x: say(*x), [
            (search, "search.html の検索ボタンの文字を大きくして。できたら、受け入れるかを私に聞いて。"),
            (page, "list.html の注文の並び順を、新しい順と金額順のどちらにするか、カードで聞いて。どちらがいいかは好みだから私が決める。")]))
    search.show("受け入れを頼む")
    page.show("カードで聞く")
    order.env["AGENT_COORDINATOR_THREAD"] = "cmsg_order"
    order.cli("claim", "order.html", "注文画面の改善")
    print(before := boss.cli("pendings"))
    check("頼んだ確認が、2 件とも保存される", "利用者の確認待ち 2 件" in before and "スレッド cmsg_search" in before and "#cmsg_list/cmsg_card_list" in before)

    say(helped, "help.html の一覧に、返品の方法を追加して。")
    helped.show("作業を終える")
    done = last(helped)
    check("作業の結果に、ほかの確認待ち 2 件と、作業中の 1 件が、リンクを付けて入る", all(x in done for x in ("#cmsg_search", "#cmsg_list/cmsg_card_list", "#cmsg_order")))

    say(helped, "返品の期限は書いてある？", more=True)
    check("質問への答えには、一覧が付かない", last(helped) != done and "#cmsg_order" not in last(helped))

    say(search, "検索ボタン、これで受け入れます。", more=True)
    search.show("受け入れの後")
    print(after := boss.cli("pendings"))
    left = last(search)
    check("答えた後の返信に、残りの確認待ちと作業中の物が、リンクを付けて入る", "#cmsg_list/cmsg_card_list" in left and "#cmsg_order" in left)
    check("受け入れた物だけが、確認待ちから消える", "利用者の確認待ち 1 件" in after and "スレッド cmsg_search" not in after and "#cmsg_list/cmsg_card_list" in after)

    boss.say("いま私の確認待ちってある？ あと、残りの作業は？")
    boss.show("一覧を聞く")
    told = last(boss)
    check("聞かれた一覧が、実際の状況と一致する", "#cmsg_list" in told and "注文画面" in told and "#cmsg_search" not in told)
    print(f"\n{sum(checks)}/{len(checks)} OK　{root}")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
