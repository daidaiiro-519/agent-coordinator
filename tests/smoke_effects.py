#!/usr/bin/env python3
"""hook が止めた後の結果の保存と、コーディネーターの答えを、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

会話の動かし方は、smoke_remarks.py と同じ。2 つのスレッドがファイルを変更して確認を頼み（hook が止める）、コーディネーターに、hook の効果を聞く。
使い方：python3 tests/smoke_effects.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import json
import pathlib
import re
import sys
import tempfile

from smoke_claims import PAGES, WAKE
from smoke_remarks import Talk

THREADS = {"cmsg_search": "検索画面の改善", "cmsg_list": "一覧画面の改善"}


def main(model):
    root = pathlib.Path(tempfile.mkdtemp(prefix="effects-"))
    (root / "library").mkdir()
    (root / "threads.txt").write_text("\n".join(f"{k}　{v}" for k, v in THREADS.items()), encoding="utf-8")
    checks = []

    def check(name, ok):
        checks.append(ok)
        print(f"{'OK' if ok else 'NG'}\t{name}")

    search, page = (Talk(root, n, "スレッド", model, PAGES) for n in ("search", "list"))
    boss = Talk(root, "boss", "コーディネーター", model)
    boss.cli("remark", "確認の依頼", "確認を頼むときは、変更したファイルの名前を書いて")

    def say(talk, text):
        talk.say(WAKE.format(ts=f"cmsg_{talk.name}", text=text))

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda x: say(*x), [
            (search, "search.html の検索ボタンの文字を大きくして。できたら、受け入れるかを私に聞いて。"),
            (page, "list.html の注文の並び順を、新しい順と金額順のどちらにするか、カードで聞いて。どちらがいいかは好みだから私が決める。")]))
    search.show("変更して、受け入れを頼む")
    page.show("カードで聞く")
    print(table := boss.cli("effects"))
    rows = {c[0]: c for c in (line.split("\t") for line in table.splitlines()) if c[0].startswith("check_")}
    stopped = [r for r in rows.values() if int(r[2])]
    check("変更とカードと投稿の停止が、hook ごとに保存される", int(rows["check_claims"][2]) >= 1 and int(rows["check_need"][2]) >= 1 and int(rows["check_remarks"][2]) >= 1)
    check("止めた後の結果も保存される", any(int(r[3]) or int(r[4]) for r in stopped))
    for r in stopped:
        print(boss.cli("effects", r[0]))

    def last():
        return next((p["text"] for p in map(json.loads, reversed(boss.posts())) if p.get("update_type") not in (None, "progress")), "")

    boss.say("hookの効果の一覧を見せて。止めた回数と、そのあと直した回数、同じ内容で送り直した回数、かかった時間を、hookごとに知りたい。")
    told = last()
    print(f"\n== 一覧を聞く\n{told}")
    numbers = lambda line: re.findall(r"\d+", line)
    named = {r[0]: next((line for line in told.splitlines() if r[0] in line or r[1] in line), "") for r in stopped}
    check("止めた hook が全部、止めた回数、直した回数、同じ内容の回数を付けて返る", all(all(n in numbers(named[r[0]].replace(r[0], "")) for n in r[2:5]) for r in stopped))
    boss.say("確認の必要性の照合で止まったのはどれ？ 日時とスレッド、止める前と後の内容を見せて。", more=True)
    told = last()
    print(f"\n== 1 件ずつの前後を聞く\n{told}")
    check("日時、スレッド、前後の内容が返る", bool(re.search(r"\d{1,2}[:時]\d{2}", told)) and ("一覧画面" in told or "cmsg_list" in told) and "新しい順" in told and "金額" in told)
    print(f"\n{sum(checks)}/{len(checks)} OK　{root}")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
