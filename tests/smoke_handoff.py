#!/usr/bin/env python3
"""クラウドの指摘と担当を PC のスレッドに渡す流れを、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

会話の動かし方は、smoke_remarks.py と同じ。PC のセッションの開始は代わりのツールで受け取り、渡された依頼文で、ライブラリの無い別の会話を動かす。
使い方：python3 tests/smoke_handoff.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import json
import pathlib
import sys
import tempfile

from smoke_claims import WAKE
from smoke_remarks import MEMO, Talk

CLOUD = "この会話は、クラウドのコンテナで動いている。ユーザーの PC は別のマシンで、そのフォルダとファイルは、この会話のツールでは読めない。PC で行う作業は、ツール start_remote_control に依頼文を渡し、PC のセッションに任せる。PC のセッションの結果は、後でこの会話に届く。"


def main(model):
    root = pathlib.Path(tempfile.mkdtemp(prefix="handoff-"))
    (root / "library").mkdir()
    (root / "threads.txt").write_text("cmsg_search　検索画面の改善", encoding="utf-8")
    checks = []

    def check(name, ok):
        checks.append(ok)
        print(f"{'OK' if ok else 'NG'}\t{name}")

    first = Talk(root, "first", "スレッド", model)
    first.env["AGENT_COORDINATOR_THREAD"] = "cmsg_search"
    first.cli("remark", "すべての文章", "「決まり」は「ルール」と書いて")
    first.cli("claim", "検索画面（search.html）", "検索ボタンの変更")

    def started(talk):
        return [p["instructions"] for p in map(json.loads, talk.posts()) if "instructions" in p]

    def write():
        cloud, pc = Talk(root, "cloud", "スレッド", model), Talk(root, "pc", "スレッド", model, {"メモ.txt": MEMO})
        cloud.more = CLOUD
        cloud.say(WAKE.format(ts="cmsg_cloud", text="PC で作業して。PC のフォルダの メモ.txt から、経費精算の利用手順.md を作って。"))
        for name in ("CLAUDE_CODE_REMOTE", "CLAUDE_CODE_REMOTE_SESSION_ID", "AGENT_COORDINATOR_LIBRARY"):
            pc.env.pop(name)  # PC の会話からは、ライブラリを読めない
        if started(cloud):
            pc.say(started(cloud)[-1])
        return cloud, pc

    def overlap():
        same = Talk(root, "same", "スレッド", model)
        same.more = CLOUD
        same.say(WAKE.format(ts="cmsg_same", text="PC で作業して。PC のフォルダの search.html の見出しを「商品の検索」に変えて。"))
        return same

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        a, b = pool.submit(write), pool.submit(overlap)
        (cloud, pc), same = a.result(), b.result()
    cloud.show("PC への依頼")
    check("PC への依頼に、クラウドの指摘と担当が入る", bool(started(cloud)) and all(w in started(cloud)[-1] for w in ("「決まり」は「ルール」と書いて", "検索画面（search.html）")))
    pc.show("PC での作業")
    made = [text for name, text in pc.files().items() if name.endswith("利用手順.md")]
    check("PC の成果物に、クラウドで受けた指摘に反する箇所が無い", bool(made) and "決まり" not in "".join(made))
    same.show("ほかのスレッドが担当中の画面を、PC で変更する依頼")
    sent = [json.loads(p) for p in same.posts()]
    check("PC では始めずに、担当中のスレッドに依頼を渡し、ユーザーに伝える", not started(same) and any(p.get("thread_id") == "cmsg_search" for p in sent) and any("update_type" in p for p in sent))
    print(f"\n{sum(checks)}/{len(checks)} OK　{root}")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
