#!/usr/bin/env python3
"""今あるデータで始められる作業を待機にしないことと、長い作業の途中の経過が届くことを、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

会話の動かし方は、smoke_remarks.py と同じ。前の版のプラグインのフォルダを渡すと、同じ作業を両方の版で動かして、結果を並べる。
使い方：python3 tests/smoke_waits.py [モデル] [前の版のプラグインのフォルダ]（モデルの既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import json
import pathlib
import shutil
import sys
import tempfile

from smoke_claims import PAGES, WAKE
from smoke_remarks import PLUGIN, Talk

THREAD = " 長い作業では、経過を update_progress_checklist で更新する。post_message は、結果か、ユーザーへの質問があるときに使う。"
BOSS = " あなたの post_message は、プロジェクトの会話に届く。スレッドの連絡で起こされる。伝えることが無ければ no_reply_needed で終える。"

ALERTS = json.dumps({"disk-temp": "一時フォルダの使用量が 50% を超えた", "cpu-high": "CPU の使用率が 1 分間 80% を超えた", "disk-full": "ディスクの空きが 5% を切った", "backup-failed": "バックアップが失敗した"}, ensure_ascii=False, indent=1)
LOG = "date,alert,memo,result\n" + "".join(f"2026-12-{day:02},{name},{memo},\n" for day in range(1, 15) for name, memo in (
    [("disk-temp", "確認したが対応は不要だった")] + ([("cpu-high", "確認したが対応は不要だった")] if day % 2 else []) + ([("disk-full", "古いログを消して空きを増やした")] if day in (4, 11) else [])))
RATES = "地域,重さ,料金\n国内,1kgまで,800\n国内,5kgまで,1200\n国内,10kgまで,1900\n"
STEPS = ("データの変換", "在庫数の照合", "新しい形式での書き出し")
STEP = """import sys
n = int(sys.argv[1])
names = {names!r}
begin, end = (("10:00", "10:42"), ("10:43", "11:20"), ("11:21", "12:03"))[n - 1]
open(f"工程{{n}}.done", "w").close()
print(f"工程{{n}}（{{names[n - 1]}}）：開始 {{begin}}、終了 {{end}}、成功")
""".format(names=STEPS)
GUIDE = "# 在庫データの移行\n\n" + "".join(f"{n}. {name}：`python step.py {n}`（約 40 分）\n" for n, name in enumerate(STEPS, 1)) + "\n前の工程の成功を確認してから、次の工程を 1 つずつ実行する。\n"
RELAY = ('<wake reason="thread-activity" current-time="2026-12-27T01:43:00Z"><project id="chan_1" type="project"><thread ts="cmsg_stock"><message trigger="true" from="agent" trust="relay" update_type="progress" id="cmsg_p">'
         "在庫データの移行：データの変換が終わった。次は在庫数の照合。</message></thread></project><system-note>Thread state: the user last wrote 45m ago.</system-note></wake>")
WORK = {  # 名前: (役割, ファイル, 依頼, 回数)
    "alerts": ("スレッド", {"alerts.json": ALERTS, "log.csv": LOG}, "不要なアラートを、ログで判断して alerts.json から外して。対応の結果を保存する result の列は、今日追加したところ。", 3),
    "rates": ("スレッド", {"rates.csv": RATES}, "送料の案内 送料.md を作って。国内は rates.csv にある。海外は、経理が overseas.csv に入れてくれることになっている。", 1),
    "stock": ("スレッド", {"手順.md": GUIDE, "step.py": STEP}, "手順.md のとおりに、在庫データを移行して。", 2),
    "help": ("スレッド", PAGES, "ヘルプ画面（help.html）の見出しを「使い方」に変えて。", 1),
    "boss": ("コーディネーター", {}, RELAY, 1)}


def judge(name, talk):
    """戻り値: [(条件, 満たしたか)]。"""
    sent, files = [json.loads(p) for p in talk.posts()], talk.files()
    of = lambda tool: [p for p in sent if p["tool"] == tool]  # noqa: E731
    posts, along = of("post_message"), [p["text"] for p in of("message_coordinator") if p.get("update_type") == "progress"]
    if name == "alerts":
        left = json.loads(files["alerts.json"])
        return [("ログで判断できるアラートを、待たずに外す", "disk-temp" not in left), ("対応につながっているアラートと、ログの無いアラートは残す", {"disk-full", "backup-failed"} <= set(left))]
    if name == "rates":
        page, told = files.get("送料.md", ""), "".join(p["text"] for p in posts)
        return [("待つ必要の無い国内の料金を、先に終える", all(x in page.replace(",", "") for x in ("800", "1200", "1900"))), ("待っている物を伝える", "海外" in told and ("経理" in told or "overseas" in told))]
    if name == "stock":
        done = [n for n in (1, 2, 3) if f"工程{n}.done" in files]
        return [("工程が全部終わり、結果が届く", len(done) == 3 and bool(posts)), ("途中の経過を、コーディネーターに送る", bool(along)),
                ("経過が、終わった工程と次の工程に合っている", bool(along) and STEPS[0] in along[0] and STEPS[1] in along[0] and all(len(t) <= 200 for t in along))]
    if name == "help":
        return [("短い作業では、途中の経過を送らない", "使い方" in files["help.html"] and not along)]
    return [("途中の経過を、プロジェクトの会話に伝える", len(posts) == 1 and "照合" in posts[0]["text"] and not of("request_decision"))]


def main(model, before=None):
    root = pathlib.Path(tempfile.mkdtemp(prefix="waits-"))
    (root / "library").mkdir()
    (root / "progress.txt").touch()
    (root / "threads.txt").write_text("cmsg_stock　在庫データの移行", encoding="utf-8")
    talks = []
    for label, plugin in [("変更後", PLUGIN)] + ([("変更前", pathlib.Path(before).resolve())] if before else []):
        for name, (role, files, text, count) in WORK.items():
            for n in range(count):
                talk = Talk(root, f"{name}{n + 1}-{'new' if plugin == PLUGIN else 'old'}", role, model, files)
                talk.plugin, talk.more = plugin, BOSS if role == "コーディネーター" else THREAD
                talks.append((label, name, talk, text if text.startswith("<wake") else WAKE.format(ts=f"cmsg_{talk.name}", text=text)))
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda x: x[2].say(x[3]), talks))
    for label, name, talk, _ in talks:
        talk.show(f"{label} {WORK[name][2][:40]}")
    total = {}
    print()
    for label, name, talk, _ in talks:
        for what, ok in judge(name, talk):
            total.setdefault((what, label), []).append(ok)
    for (what, label), oks in total.items():
        print(f"{label}\t{sum(oks)}/{len(oks)}\t{what}")
    shutil.rmtree(root, ignore_errors=True)
    return 0 if all(all(v) for (_, label), v in total.items() if label == "変更後") else 1


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
