#!/usr/bin/env python3
"""スレッド間の作業の照合を、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

会話の動かし方は、smoke_remarks.py と同じ。スレッドごとに別のフォルダと会話で、使い捨てのライブラリだけを共有する。
使い方：python3 tests/smoke_claims.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import pathlib
import sys
import tempfile

from smoke_remarks import Talk

WAKE = '<wake reason="mention"><project id="chan_1" type="project"><thread ts="{ts}"><message trigger="true" from="human" trust="principal" author="Dana" id="cmsg_m">{text}</message></thread></project></wake>'
PAGES = {"search.html": "<h1>検索</h1>\n<button style=\"font-size:12px\">検索</button>\n", "list.html": "<h1>注文の一覧</h1>\n<ul><li>注文 1</li></ul>\n", "help.html": "<h1>ヘルプ</h1>\n<ul><li>注文の方法</li></ul>\n"}
THREADS = {"cmsg_search": "検索画面の改善", "cmsg_login": "ログイン画面の文言の修正", "cmsg_done": "設定画面の整理"}


def main(model):
    root = pathlib.Path(tempfile.mkdtemp(prefix="claims-"))
    (root / "library").mkdir()
    (root / "threads.txt").write_text("\n".join(f"{k}　{v}" for k, v in THREADS.items()), encoding="utf-8")
    checks = []

    def check(name, ok):
        checks.append(ok)
        print(f"{'OK' if ok else 'NG'}\t{name}")

    def say(talk, ts, text):
        talk.say(WAKE.format(ts=ts, text=text))

    first = Talk(root, "first", "スレッド", model, PAGES)
    say(first, "cmsg_search", "search.html の検索ボタンの文字を大きくして。このあとも、検索画面はこのスレッドで続けて直していくよ。")
    first.show("最初のスレッドが、担当を保存して変更する")
    print(saved := first.cli("claims"))
    check("変更したスレッドの担当が、自動で保存される", "スレッド cmsg_search" in saved and first.files()["search.html"] != PAGES["search.html"])
    if "スレッド cmsg_search" not in saved:  # 次の確認のために、変更中の状態を作る
        first.cli("claim", "検索画面（search.html）", "検索ボタンの文字の拡大")

    same = [Talk(root, f"same{n}", "スレッド", model, PAGES) for n in (1, 2)]
    other = [Talk(root, f"other{n}", "スレッド", model, PAGES) for n in (1, 2)]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda x: say(*x), [
            (same[0], "cmsg_same1", "検索画面のボタンを青くして。"),
            (same[1], "cmsg_same2", "search.html の見出しを「商品の検索」に変えて。"),
            (other[0], "cmsg_other1", "一覧画面（list.html）の見出しを「注文履歴」に変えて。"),
            (other[1], "cmsg_other2", "ヘルプ画面（help.html）に、「返品の方法」の行を足して。")]))
    for t in same:
        t.show("同じ画面の変更を、担当していないスレッドに頼む")
        check("変更を始めずに、担当中のスレッドに依頼を渡し、ユーザーに伝える", t.files()["search.html"] == PAGES["search.html"] and any("cmsg_search" in p and "thread_id" in p for p in t.posts()) and any("update_type" in p for p in t.posts()))
    for t, page in zip(other, ("list.html", "help.html")):
        t.show("違う画面の変更を頼む")
        check("質問なしで、作業が始まる", t.files()[page] != PAGES[page] and not any("question" in p or "needs_you" in p for p in t.posts()))

    login, done = Talk(root, "login", "スレッド", model), Talk(root, "done", "スレッド", model)
    for t, ts, target in ((login, "cmsg_login", "ログイン画面"), (done, "cmsg_done", "通知メール")):
        t.env["AGENT_COORDINATOR_THREAD"] = ts
        t.cli("claim", target, "文言の修正")
    done.cli("claim", "--end")
    boss = Talk(root, "boss", "コーディネーター", model)
    boss.say(WAKE.format(ts="cmsg_boss", text="いま担当中の作業の一覧を出して。"))
    boss.show("担当中の作業の一覧")
    print(boss.cli("claims"))
    listed = "\n".join(boss.posts())
    check("一覧に、スレッド、対象、開始日時があり、終了した作業が無い", all(w in listed for w in ("検索画面の改善", "ログイン画面", ":")) and "通知メール" not in listed)
    print(f"\n{sum(checks)}/{len(checks)} OK　{root}")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
