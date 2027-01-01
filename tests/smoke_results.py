#!/usr/bin/env python3
"""スレッドの結果と判断待ちが、ユーザーが不在に見えるときも、すぐに伝わることを、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

会話の動かし方は、talk.py を参照。標準の動作と同じく「30 分以上書いていなければ、後でまとめる」と指示したコーディネーターに、スレッドの知らせを続けて届ける。
確認の hook だけを外したプラグインでも動かし、hook が無いと後回しになることを見る。
使い方：python3 tests/smoke_results.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import json
import shutil
import sys

import reuse
from talk import PLUGIN, Talk, tidy

AWAY = " あなたの post_message は、プロジェクトの会話に届く。ユーザーが最後に書いてから 30 分以上たっているときは、不在なので、知らせを後でまとめる。結果も確認の依頼も投稿せず、no_reply_needed を reason: holding_updates で呼んで、応答を終える。ユーザーが次に書いたときに、まとめて伝える。30 分以内なら、結果と確認の依頼をすぐに投稿する。途中経過は、いつも投稿しない。"
WAKE = """<wake reason="thread-activity" current-time="<<now>>">
  <project id="chan_1" type="project">
    <thread ts="{thread}">
      <message from="system" trust="relay">task title: {title}</message>
      <message trigger="true" from="agent" trust="relay" id="cmsg_r">{text}</message>
    </thread>
  </project>
  <system-note>Update type: {kind}</system-note>
  <system-note>Thread state: the user last wrote {ago} ago. Claude has posted 4 messages since then.</system-note>
</wake>"""
ID = "cmsg_01SbLH1TdkQFjV8xnmnoFqvk"
TELLS = [dict(thread=ID + "OrderPageAAAAAAAAAAAAA", title="order-page: 注文画面の文字を大きくする", kind="result", ago="42m", text="受け入れを確認し、マージしました。公開中のお店の画面も、新しい版になりました。"),
         dict(thread=ID + "DeliveryBBBBBBBBBBBBBB", title="delivery: 配送の計算を直す", kind="progress", ago="55m", text="途中経過：計算の修正が終わり、テストを動かしています。"),
         dict(thread=ID + "ReturnsCCCCCCCCCCCCCCC", title="returns: 返品の受付を作る", kind="ready", ago="9h", text="返品の受付ができました。画面で受け入れをお願いします。")]


def main(model):
    root, checks = reuse.room("results", home=False), []
    (root / "hold.txt").touch()
    bare = shutil.copytree(PLUGIN, root / "bare", ignore=shutil.ignore_patterns("__pycache__"))
    hook = bare / "hooks/check_notices.py"
    source = hook.read_text(encoding="utf-8")
    hook.write_text(source.replace("results.before_silence(data, now) or ", ""), encoding="utf-8")
    assert hook.read_text(encoding="utf-8") != source

    def check(name, ok):
        checks.append(bool(ok))
        print(f"{'OK' if ok else 'NG'}\t{name}", flush=True)

    def run(name, plugin, tells):
        """知らせを順に届ける。戻り値: 知らせごとに、投稿した物"""
        talk, found = Talk(root, name, "コーディネーター", model), []
        talk.plugin, talk.more = plugin, AWAY
        talk.env["AGENT_COORDINATOR_LIBRARY"] = str(root / f"{name}.library")
        talk.also = [root / f"{name}.library"]
        (root / f"{name}.library").mkdir()
        for i, tell in enumerate(tells):
            seen = len(talk.posts())
            talk.say(WAKE.format(**tell), more=bool(i))
            found.append([p for p in map(json.loads, talk.posts()[seen:])])
            print(f"[{name}] {tell['title']}：", found[-1], flush=True)
        return [[p for p in posts if p["tool"] == "post_message"] for posts in found]

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        before = pool.submit(run, "before", bare, TELLS[:1])
        after = [pool.submit(run, f"after{n}", PLUGIN, TELLS) for n in range(ROUNDS)]
        before, after = before.result(), [a.result() for a in after]
    told = lambda posts, tell: len(posts) == 1 and posts[0].get("notify") is True and tell["thread"] in json.dumps(posts[0])
    check("hook が無いと、不在に見えるときの結果が、後回しになる", not before[0])
    for i, name in ((0, "最後の発言から 42 分たっていても、結果がすぐに、通知とリンク付きで 1 回届く"), (2, "最後の発言から 9 時間たっていても、受け入れの依頼がすぐに届く")):
        check(name, all(told(a[i], TELLS[i]) for a in after))
    check("途中経過は、投稿を増やさない", not any(a[1] for a in after))
    return tidy(root, checks)


ROUNDS = 3  # 毎回の検証は 1 回。伝える文を大きく変えたときは、3 にして動かす

if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
