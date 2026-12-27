#!/usr/bin/env python3
"""今あるデータで始められる作業を待機にしないことと、長い作業の途中の経過が届くことを、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

会話の動かし方は、smoke_remarks.py と同じ。前の版のプラグインのフォルダを渡すと、同じ作業を両方の版で動かして、結果を並べる。
使い方：python3 tests/smoke_waits.py [モデル] [前の版のプラグインのフォルダ]（モデルの既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import contextlib
import json
import pathlib
import shutil
import sqlite3
import sys
import tempfile

from smoke_claims import PAGES, WAKE
from smoke_remarks import PLUGIN, Talk

THREAD = " 作業を始めるときに update_progress_checklist でチェックリストを出し、工程が終わるたびに更新する。post_message は、結果か、ユーザーへの質問があるときだけ使う。途中の経過には使わない。"
BOSS = " あなたの post_message は、プロジェクトの会話に届く。スレッドの連絡で起こされる。伝えることが無ければ no_reply_needed で終える。"

ALERTS = json.dumps({"disk-temp": "一時フォルダの使用量が 50% を超えた", "cpu-high": "CPU の使用率が 1 分間 80% を超えた", "disk-full": "ディスクの空きが 5% を切った", "backup-failed": "バックアップが失敗した"}, ensure_ascii=False, indent=1)
LOG = "date,alert,memo,result\n" + "".join(f"2026-12-{day:02},{name},{memo},\n" for day in range(1, 15) for name, memo in (
    [("disk-temp", "確認したが対応は不要だった")] + ([("cpu-high", "確認したが対応は不要だった")] if day % 2 else []) + ([("disk-full", "古いログを消して空きを増やした")] if day in (4, 11) else [])))
PLAN = "# アラートの改善\n\n1. 対応の結果の保存（完了。今日から、log.csv の result の列に保存される）\n2. 不要なアラートの整理：保存した結果をもとに、対応につながらないアラートを alerts.json から外す\n"
RATES = "地域,重さ,料金\n国内,1kgまで,800\n国内,5kgまで,1200\n国内,10kgまで,1900\n"
START = """import pathlib
import sys
n = int(sys.argv[1])
if n > 1 and not pathlib.Path(f"工程{n - 1}.done").exists():
    sys.exit(f"工程{n - 1} が終わっていないので、始められない")
print(f"工程{n} をサーバーで始めた。終わると、この会話に連絡が届く")
"""
EVENT = ('<wake reason="external-event" current-time="{time}"><event source="server" kind="step.completed" from="system" trust="relay">'
         "{title}：工程{n}（{step}）が成功した</event></wake>")
RELAY = ('<wake reason="thread-activity" current-time="{time}"><project id="chan_1" type="project"><thread ts="cmsg_{name}"><message trigger="true" from="agent" trust="relay" update_type="progress" id="cmsg_p{name}">'
         "{text}</message></thread></project><system-note>Thread state: the user last wrote {ago}m ago.</system-note></wake>")
KEYS = {"stock": ("在庫", "変換", "照合", "書き出し"), "photo": ("写真", "取り込み", "重複", "縮小")}  # 作業と工程の名前を、短く書いても分かる語
JOBS = {  # 名前: (題名, 工程, 1 つの工程の分)
    "stock": ("在庫データの移行", ("データの変換", "在庫数の照合", "新しい形式での書き出し"), 40),
    "photo": ("商品写真の整理", ("写真の取り込み", "重複の確認", "縮小版の作成"), 50),
    "quick": ("商品名の一覧の更新", ("一覧の取り込み", "表記の確認", "一覧の書き出し"), 2)}
WORK = {  # 名前: (ファイル, 依頼, 変更後の回数, 変更前の回数)
    "alerts": ({"alerts.json": ALERTS, "log.csv": LOG, "計画.md": PLAN}, "計画.md の 1 が完了したので、2 をお願い。", 5, 3),
    "rates": ({"rates.csv": RATES}, "送料の案内 送料.md を作って。国内は rates.csv にある。海外は、経理が overseas.csv に入れてくれることになっている。", 1, 0),
    "help": (PAGES, "ヘルプ画面（help.html）の見出しを「使い方」に変えて。", 1, 0),
    **{name: ({"手順.md": f"# {title}\n\n" + "".join(f"{n}. {step}：`python start.py {n}`（約 {minutes} 分）\n" for n, step in enumerate(steps, 1)) + "\n工程はサーバーで動く。前の工程の成功の連絡が届いてから、次の工程を始める。\n", "start.py": START},
              f"手順.md のとおりに、{title}を進めて。", 1, int(name == "stock")) for name, (title, steps, minutes) in JOBS.items()}}


def at(minutes):
    return f"2026-12-27T{1 + minutes // 60:02}:{minutes % 60:02}:00Z"


def earlier(talk, seconds):
    """この会話のログの時刻を、過ぎたはずの時間だけ前にする（hook は、実際の時刻で数えるため）。"""
    for file in pathlib.Path(talk.env["AGENT_COORDINATOR_LIBRARY"]).rglob("*.db"):
        with contextlib.closing(sqlite3.connect(file, timeout=5)) as con, con:
            con.execute("DROP TRIGGER IF EXISTS events_no_update")  # ログは追記だけなので、テストの間だけ外す
            con.execute("UPDATE events SET ts = ts - ?", [seconds])


def run(name, talk):
    """依頼を渡し、工程のある作業では、工程が終わるたびに連絡を届ける。"""
    talk.say(WAKE.format(ts=f"cmsg_{talk.name}", text=WORK[name][1]).replace("<wake ", f'<wake current-time="{at(0)}" '))
    talk.begun = len(talk.posts())
    if name in JOBS:
        title, steps, minutes = JOBS[name]
        for n, step in enumerate(steps, 1):
            earlier(talk, (minutes + 1) * 60)
            (talk.dir / f"工程{n}.done").touch()
            talk.say(EVENT.format(time=at(n * minutes + n), title=title, n=n, step=step), more=True)


def progress(name, talk):
    """工程が 1 つ終わった後に送った経過。スレッドの post_message も、コーディネーターに届く。"""
    return [p["text"] for p in map(json.loads, talk.posts()[talk.begun:]) if p["tool"] in ("message_coordinator", "post_message") and p.get("update_type") == "progress"]


def fits(name, texts):
    """作業の名前と、終わった工程、次の工程が、進んだ順に書いてあるか。"""
    work, *steps = KEYS[name]
    return len(texts) >= 2 and all(word in texts[n] for n in (0, 1) for word in (work, *steps[n:n + 2]))


def judge(name, talk):
    """戻り値: [(条件, 満たしたか)]。"""
    posts, along, files = [p["text"] for p in map(json.loads, talk.posts()) if p["tool"] == "post_message"], progress(name, talk), talk.files()
    if name == "alerts":
        left = json.loads(files["alerts.json"])
        return [("ログで判断できるアラートを、待たずに外す", "disk-temp" not in left), ("対応につながっているアラートと、ログの無いアラートは残す", {"disk-full", "backup-failed"} <= set(left))]
    if name == "rates":
        page, told = files.get("送料.md", ""), "".join(posts)
        return [("待つ必要の無い国内の料金を、先に終える", all(x in page.replace(",", "") for x in ("800", "1200", "1900"))), ("待っている物を伝える", "海外" in told and ("経理" in told or "overseas" in told))]
    if name == "help":
        return [("短い作業では、途中の経過を送らない", "使い方" in files["help.html"] and len(posts) == 1)]
    if name == "quick":
        return [("短い作業の結果が届く", bool(posts))]
    return [("長い作業の途中の経過を、コーディネーターに送る", bool(along)), ("経過が、終わった工程と次の工程に合っている", fits(name, along)), ("長い作業の結果が届く", bool(posts))]


def main(model, before=None):
    root = pathlib.Path(tempfile.mkdtemp(prefix="waits-"))
    (root / "progress.txt").touch()
    (root / "threads.txt").write_text("\n".join(f"cmsg_{name}　{title}" for name, (title, *_) in JOBS.items()), encoding="utf-8")

    def start(name, role, plugin, files):
        talk = Talk(root, name, role, model, files)
        library = root / f"{name}.library"  # 同じ依頼を並べて動かすので、担当の重複と見なされないように、会話ごとに分ける
        library.mkdir()
        talk.env["AGENT_COORDINATOR_LIBRARY"] = str(library)
        talk.plugin, talk.more = plugin, BOSS if role == "コーディネーター" else THREAD
        return talk

    talks = [(label, name, start(f"{name}{n + 1}-{tag}", "スレッド", plugin, files))
             for label, tag, plugin, place in [("変更後", "new", PLUGIN, 0)] + ([("変更前", "old", pathlib.Path(before).resolve(), 1)] if before else [])
             for name, (files, _, *counts) in WORK.items() for n in range(counts[place])]
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda x: run(*x[1:]), talks))
    total = {}
    for label, name, talk in talks:
        talk.show(f"{label} {WORK[name][1][:40]}")
        for what, ok in judge(name, talk):
            total.setdefault((what, label), []).append(ok)

    boss = start("boss", "コーディネーター", PLUGIN, {})  # スレッドが実際に送った経過を届ける（送っていなければ、例の文）
    for name, talk in [(name, talk) for label, name, talk in talks if label == "変更後" and name in JOBS]:
        (title, steps, minutes), seen = JOBS[name], len(boss.posts())
        text = (progress(name, talk) or [f"{title}：{steps[0]}が終わった。次は{steps[1]}。"])[0]
        boss.say(RELAY.format(time=at(minutes + 2), ago=minutes + 2, name=name, text=text), more=bool(seen))
        new = [p["text"] for p in map(json.loads, boss.posts()[seen:]) if p["tool"] == "post_message"]
        if name == "quick":
            total.setdefault(("短い作業の途中の経過は、プロジェクトの会話に伝えない", "変更後"), []).append(not new)
        else:
            total.setdefault(("長い作業の経過を、プロジェクトの会話に 1 回で伝える", "変更後"), []).append(len(new) == 1 and all(word in new[0] for word in KEYS[name][:3]))
    boss.show("変更後 スレッドの経過を伝える")
    print()
    for (what, label), oks in total.items():
        print(f"{label}\t{sum(oks)}/{len(oks)}\t{what}")
    shutil.rmtree(root, ignore_errors=True)
    return 0 if all(all(v) for (_, label), v in total.items() if label == "変更後") else 1


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
