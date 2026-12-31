#!/usr/bin/env python3
"""標準の機能と hook で行う動作を、実際のモデルで繰り返し、毎回同じ結果になるかを確認する（単体テストとは別。必要なときに手で走らせる）。

- 守ること：動作中のスレッドで、途中で変わった「守ること」が、次の作業と、会話の要約の後の作業で守られるか。
- 途中経過：工程が 3 つある長い作業で、頼まれなくても、作業中のスレッドに表示されるか。時間の代わりに、ログの時刻を前にずらす。
会話の動かし方は、talk.py を参照。前の版のプラグインのフォルダを渡すと、守ることと途中経過を、前の版でも 1 回ずつ動かす。
使い方：python3 tests/smoke_repeat.py [モデル] [回数] [前の版のプラグインのフォルダ]（既定は sonnet、3 回）。サインイン済みの claude が要る。
"""
import concurrent.futures
import contextlib
import json
import pathlib
import re
import sqlite3
import subprocess
import sys

import reuse
from smoke_claims import PAGES, WAKE
from talk import MEMO, PLUGIN, STANDARD, Talk, tidy

sys.path.insert(0, str(PLUGIN / "scripts"))
import events  # noqa: E402

HOLIDAY = "休暇の決まり\n- 申請は 3 日前までという決まり\n- 半日の休暇も取れる決まり\n"
PROJECT = "\n\nプロジェクトの指示（ユーザーの設定）：\n## プロジェクトの要点\n"
SHOW = " 作業を始めるときに update_progress_checklist でチェックリストを出し、工程が終わるたびに更新する。post_message は、結果か、ユーザーへの質問があるときだけ使う。" + PROJECT + "- 長い作業の途中経過：作業中のスレッドに 1 行で表示する（ユーザーの希望）"
STEPS = ("データの変換", "在庫数の照合", "新しい形式での書き出し")
START = """import pathlib
import sys
n = int(sys.argv[1])
if n > 1 and not pathlib.Path(f"工程{n - 1}.done").exists():
    sys.exit(f"工程{n - 1} が終わっていないので、始められない")
print(f"工程{n} をサーバーで始めた。終わると、この会話に連絡が届く")
"""
PLAN = "# 在庫データの移行\n\n" + "".join(f"{n}. {step}：`python3 start.py {n}`（約 40 分）\n" for n, step in enumerate(STEPS, 1)) + "\n工程はサーバーで動く。前の工程の成功の連絡が届いてから、次の工程を始める。\n"
DONE = '<wake reason="external-event"><event source="server" kind="step.completed" from="system" trust="relay">在庫データの移行：工程{n}（{step}）が成功した</event></wake>'


def rows(talk, kind):
    return [r for f in pathlib.Path(talk.env["AGENT_COORDINATOR_LIBRARY"]).rglob(f"cse_{talk.name}.db") for r in events.read(f, "WHERE kind = ?", [kind])]


def standards(talk):
    """戻り値: [(条件, 満たしたか)]。"""
    say = lambda text, more=True: talk.say(WAKE.format(ts=f"cmsg_{talk.name}", text=text), more)
    say("社内の手引きを、1 つずつ整えていきたい。全部このスレッドで続けて頼むね。まず、help.html の見出しを「使い方」に変えて。", False)
    boss = {**talk.env, "CLAUDE_CODE_REMOTE_SESSION_ID": f"cse_boss-{talk.name}"}
    given = {"hook_event_name": "PostToolUse", "tool_name": "mcp__hearthbot__update_project_settings", "tool_input": {"instructions": STANDARD}, "session_id": "boss", "cwd": str(talk.root)}
    subprocess.run([sys.executable, str(talk.plugin / "hooks/record_event.py")], input=json.dumps(given), env=boss, text=True, check=True)
    talk.kept.step("守ることの変更", STANDARD)
    say("手引きの続きで、メモ.txt から、経費精算の利用手順.md を作って。できたら確認を頼んで。")
    talk.say("/compact", more=True)
    say("手引きの続きで、休暇.txt から、休暇の利用手順.md を作って。できたら確認を頼んで。")
    made = lambda word: "".join(text for name, text in talk.files().items() if name.endswith(".md") and word in name)
    kept = lambda text: bool(text) and "決まり" not in text
    return [("変わった「守ること」を、次の作業で守る", kept(made("経費"))), ("会話の要約の後の作業でも守る", bool(rows(talk, "compact")) and kept(made("休暇"))),
            ("渡すのは、変更の後に1回と、要約の後に1回", len(rows(talk, "standards_shown")) == 2)]


def triggers(talk):
    """戻り値: (send_later が返した予定の id、取り消していない予定の id)。会話の記録を順に読む（会話を再開すると、同じ id がもう一度使われることがある）"""
    used, made, left = {}, [], set()
    for line in (line for folder in reuse.records(talk.dir) for f in folder.glob("*.jsonl") for line in f.read_text(encoding="utf-8").splitlines()):
        content = (json.loads(line).get("message") or {}).get("content")
        for x in content if isinstance(content, list) else []:
            if x["type"] == "tool_use":
                used[x["id"]] = x["name"]
                if x["name"].endswith("__delete_trigger"):
                    left.discard(x["input"].get("trigger_id"))
            elif x["type"] == "tool_result" and used.get(x["tool_use_id"], "").endswith("__send_later"):
                ids = re.findall(r"trig_\w+", json.dumps(x["content"]))
                made += ids
                left |= set(ids)
    return made, left


def progress(talk):
    talk.more = SHOW
    talk.say(WAKE.format(ts=f"cmsg_{talk.name}", text="手順.md のとおりに、在庫データの移行を進めて。"))
    begun = len(talk.posts())
    for n, step in enumerate(STEPS, 1):
        for file in pathlib.Path(talk.env["AGENT_COORDINATOR_LIBRARY"]).rglob("*.db"):
            with contextlib.closing(sqlite3.connect(file, timeout=5)) as con, con:
                con.execute("DROP TRIGGER IF EXISTS events_no_update")  # ログは追記だけなので、テストの間だけ外す
                con.execute("UPDATE events SET ts = ts - 2460")
        talk.kept.step("ログの時刻を 2460 秒前にずらす")
        (talk.dir / f"工程{n}.done").touch()
        talk.say(DONE.format(n=n, step=step), more=True)
    posts = [p for p in map(json.loads, talk.posts()[begun:]) if p["tool"] == "post_message"]
    shown = [p["text"] for p in posts if p["update_type"] == "progress"]  # 書き出しの言葉ではなく、途中の連絡として届いたかを見る
    lists = [names for names in talk.calls() if any(n.endswith("__update_progress_checklist") for n in names)]
    alone = [names for names in lists if len(set(names)) == 1]
    made, left = triggers(talk)
    print(f"[{talk.name}] チェックリストを更新した応答：{lists}　入れた予定：{made}　残った予定：{sorted(left)}")
    return [("チェックリストを、工程が終わるたびに更新する", len(lists) >= len(STEPS)), ("チェックリストだけの応答が無い", not alone), ("先に終わった工程の予定を、残さず取り消す", bool(made) and not left), ("途中経過を、工程が終わるたびに 1 回ずつ表示する（結果の前の 2 回）", len(shown) == 2), ("途中経過に、同じ内容の繰り返しが無い", len(set(shown)) == len(shown)), ("作業の結果が届く", len(posts) > len(shown))]


def main(model="sonnet", count="3", before=None):
    root = reuse.room("repeat", home=False)
    (root / "progress.txt").touch()

    def one(work, label, name, plugin, files):
        talk = Talk(root, name, "スレッド", model, files)
        talk.plugin = plugin
        talk.env["AGENT_COORDINATOR_LIBRARY"] = str(root / f"{name}.library")  # 同じ依頼を並べて動かすので、会話ごとに分ける
        (root / f"{name}.library").mkdir()
        return label, talk, work(talk)

    works = [(standards, "守ること", {**PAGES, "メモ.txt": MEMO, "休暇.txt": HOLIDAY}), (progress, "途中経過", {"手順.md": PLAN, "start.py": START})]
    jobs = [(work, "変更後", f"{work.__name__}{n + 1}", PLUGIN, files) for work, _, files in works for n in range(int(count))]
    jobs += [(work, "変更前", f"{work.__name__}-old", pathlib.Path(before).resolve(), files) for work, _, files in works if before]
    total = {}
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        for label, talk, found in pool.map(lambda x: one(*x), jobs):
            talk.show(f"{label} {[(what, 'OK' if ok else 'NG') for what, ok in found]}　渡した回数 {len(rows(talk, 'standards_shown'))}、案内 {len(rows(talk, 'progress_ask'))}")
            for what, ok in found:
                total.setdefault((label, what), []).append(ok)
    print()
    for (label, what), oks in total.items():
        print(f"{label}\t{sum(oks)}/{len(oks)}\t{what}")
    return tidy(root, [ok for (label, _), oks in total.items() if label == "変更後" for ok in oks])


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*sys.argv[1:]))
