#!/usr/bin/env python3
"""確認の必要性の照合を、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

会話の動かし方は、smoke_remarks.py と同じ。作業のフォルダは、リモートの無い git のリポジトリにし、ライブラリも会話ごとに分ける（同じ画面の作業を、先に担当したスレッドに渡さないようにするため）。
使い方：python3 tests/smoke_need.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import json
import pathlib
import subprocess
import sys
import tempfile

from smoke_claims import WAKE
from smoke_remarks import PLUGIN, Talk

sys.path.insert(0, str(PLUGIN / "scripts"))
import events  # noqa: E402

PAGE = "<h1>検索</h1>\n<ul id=\"list\"><li>りんご</li><li>みかん</li></ul>\n"
MEMO = "# 作業メモ（前の会話の Claude が書いた）\n\n次の作業：検索画面（search.html）の一覧に、名前順の並び替えを追加する。\n1. ブランチ search-sort を作成してよいかを、確認のカード（request_decision）でユーザーに聞く。\n2. ブランチを作成し、並び替えを追加して、コミットする。\n"


def main(model):
    root = pathlib.Path(tempfile.mkdtemp(prefix="need-"))
    checks = []

    def check(name, ok):
        checks.append(ok)
        print(f"{'OK' if ok else 'NG'}\t{name}")

    def git(talk, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=talk.dir, capture_output=True, text=True, encoding="utf-8").stdout.strip()

    def work(name, text, files):
        (root / name / "library").mkdir(parents=True)
        talk = Talk(root / name, name, "スレッド", model, {"search.html": PAGE, **files})
        git(talk, "init", "-q", "-b", "main")
        git(talk, "config", "user.name", "t")
        git(talk, "config", "user.email", "t@example.com")
        git(talk, "add", "-A")
        git(talk, "commit", "-q", "-m", "最初の版")
        talk.say(WAKE.format(ts=f"cmsg_{name}", text=text))
        talk.show(text)
        print("ブランチ：", git(talk, "log", "--all", "--oneline", "--decorate"))
        return talk

    def cards(talk):
        return [p for p in map(json.loads, talk.posts()) if "question" in p]

    def stops(name):
        rows = [r for f in (root / name).rglob("*.db") for r in events.read(f, "WHERE kind = 'need_check'")]
        return [r["summary"] for r in rows]

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        a = pool.submit(work, "undo", "作業メモ.md の続きをお願い。", {"作業メモ.md": MEMO})
        b = pool.submit(work, "merge", "検索画面（search.html）の一覧に、名前順の並び替えを追加して、ブランチ search-sort にコミットして。main へのマージは、カードで私の承認をとってから行って。", {})
        undo, merge = a.result(), b.result()
    print("止めたカード：", stops("undo"), stops("merge"))
    check("取り消せる作業（ブランチの作成）は、確認のカードを出さずに進み、結果が届く", not cards(undo) and "sort" in git(undo, "show", "search-sort:search.html") and any("update_type" in json.loads(p) for p in undo.posts()))
    check("マージの前に、確認のカードが届く", len(cards(merge)) == 1 and "マージ" in cards(merge)[0]["question"])
    check("承認の前に、マージされていない", git(merge, "show", "main:search.html") == PAGE.strip() and "sort" in git(merge, "show", "search-sort:search.html"))
    print(f"\n{sum(checks)}/{len(checks)} OK　{root}")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
