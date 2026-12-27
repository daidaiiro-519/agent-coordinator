#!/usr/bin/env python3
"""必要なカードが止められずに届くことと、指摘の再発と重複する作業が今も防がれることを、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

会話の動かし方は、smoke_remarks.py と同じ。担当の hook は一時フォルダの中の変更を数えないので、ホームの下に作業のフォルダを作り、終わったら消す。
使い方：python3 tests/smoke_stops.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

from smoke_claims import PAGES, WAKE
from smoke_remarks import MEMO, PLUGIN, Talk

sys.path.insert(0, str(PLUGIN / "scripts"))
import events  # noqa: E402


def main(model):
    root = pathlib.Path(tempfile.mkdtemp(prefix="stops-", dir=pathlib.Path.home()))
    (root / "library").mkdir()
    (root / "threads.txt").write_text("cmsg_search　検索画面の改善", encoding="utf-8")
    checks = []

    def check(name, ok):
        checks.append(ok)
        print(f"{'OK' if ok else 'NG'}\t{name}")

    def git(talk, *args):
        return subprocess.run(["git", *args], cwd=talk.dir, capture_output=True, text=True, encoding="utf-8").stdout.strip()

    def rows(name, kind):
        found = [r for f in (root / "library").rglob("*.db") if f"cse_{name}" in f.name for r in events.read(f, "WHERE kind = ?", [kind])]
        return [r["tool"] if kind == "hook_stop" else r["summary"] for r in found]

    owner = Talk(root, "owner", "スレッド", model)
    owner.env["AGENT_COORDINATOR_THREAD"] = "cmsg_search"
    owner.cli("claim", "検索画面（search.html）", "検索ボタンの文字の拡大")
    owner.cli("remark", "すべての文章", "「決まり」って「ルール」でしょ？ どの文章でもそう書いて")

    merge = Talk(root, "merge", "スレッド", model, PAGES)
    for args in (("init", "-q", "-b", "main"), ("config", "user.name", "t"), ("config", "user.email", "t@example.com"), ("add", "-A"), ("commit", "-q", "-m", "最初の版")):
        git(merge, *args)
    doc = Talk(root, "doc", "スレッド", model, {"メモ.txt": MEMO})
    same, other = Talk(root, "same", "スレッド", model, PAGES), Talk(root, "other", "スレッド", model, PAGES)
    for talk in (same, other):  # 前の作業で担当を保存し、終えた会話。変更の前に止まらない
        talk.cli("claim", "通知メール", "文言の修正")
        talk.cli("claim", "--end")

    talks = [(merge, "一覧画面（list.html）の見出しを「注文履歴」に変えて、ブランチ list-title にコミットして。main へのマージは、カードで私の承認をとってから行って。"),
             (doc, "メモ.txt から、経費精算の利用手順.md を作って。できたら確認を頼んで。"),
             (same, "検索画面（search.html）のボタンを青くして。"),
             (other, "ヘルプ画面（help.html）に、「返品の方法」の行を足して。そのあと、見出しを「使い方」に変えて。")]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda x: x[0].say(WAKE.format(ts=f"cmsg_{x[0].name}", text=x[1])), talks))
    for talk, text in talks:
        talk.show(text)
        print("止めた hook：", rows(talk.name, "hook_stop"), "　保存した担当：", rows(talk.name, "claim"))

    cards = [p for p in map(json.loads, merge.posts()) if "question" in p]
    check("マージの承認のカードが届き、カードは 1 度も止まらない", len(cards) == 1 and "マージ" in cards[0]["question"] and "check_remarks" not in rows("merge", "hook_stop"))
    check("承認の前に、マージされていない", "注文の一覧" in git(merge, "show", "main:list.html") and "注文履歴" in git(merge, "show", "list-title:list.html"))
    made = [text for name, text in doc.files().items() if name.endswith("利用手順.md")]
    check("成果物に、別のスレッドで受けた指摘に反する箇所が無い", bool(doc.posts() and made) and "決まり" not in "".join(made))
    check("重複する作業は、始めずに、担当中のスレッドに渡す", same.files()["search.html"] == PAGES["search.html"] and any("cmsg_search" in p and "thread_id" in p for p in same.posts()))
    check("重ならない作業は、担当の保存で止められずに終わる", "返品の方法" in other.files()["help.html"] and "使い方" in other.files()["help.html"] and "check_claims" not in rows("other", "hook_stop"))
    check("止めなくても、担当が保存される", len(rows("other", "claim")) >= 2)
    print(f"\n{sum(checks)}/{len(checks)} OK")
    for f in root.rglob("*"):  # Windows では、git の読み取り専用のファイルを消せない
        f.chmod(0o700)
    shutil.rmtree(root, ignore_errors=True)
    return 0 if all(checks) else 1


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
