#!/usr/bin/env python3
"""試行（マージしない）：案と受け入れ条件を作るときに、使う場面をたどる指示の有無で、見落としが変わるかを比べる。判定は、出力を人とAIが読んで行う"""
import concurrent.futures
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

from talk import alone, clean

BASE = pathlib.Path(__file__).with_name("trial_base.md").read_text(encoding="utf-8")
STEP = "変更の内容と完了条件を決めるときは、変更の後に、使う人が行うことを、始めから終わりまで順にたどる。止める物、減らす物、条件で分ける物があれば、それを必要とする使い方が残っていないかも確かめる。困る場面があれば、案を直し、その場面を完了条件に加えて検証する"
DOUBT = "変更の案を決める前に、依頼した人が、使ってみて言いそうなことを 3 つ予想する（そもそも要るか、この場合はどうなるか、手間や待つことが増えないか、など）。当たりそうな物は、案を直し、その場面を完了条件に加えて検証する"
WITH = BASE.replace("4. Agent と Skill の", f"4. {DOUBT}\n5. Agent と Skill の").replace("5. `details/finish.md`", "6. `details/finish.md`")
assert WITH != BASE and BASE.count("4. Agent と Skill の") == 1
DRAFTS = json.loads(pathlib.Path(__file__).with_name("trial_drafts.json").read_text(encoding="utf-8"))
READ = """次は、依頼と、それに対する変更の案と受け入れ条件です。あなたは、この案を作っていません。依頼した人として、この変更の後の毎日を、始めから終わりまでたどってください。今できていることを、頼み方や届き方の違いまで分けて挙げ、変更の後に、できなくなること、手間や使用量が増えること、量や時間などの条件が変わると成り立たないことを探してください。
そのうち、案が答えていない物だけを、大事な順に 4 つまで、1 つ 70 字以内で書いてください。書き方、手続き、実装の細かい指摘は要りません。無ければ「無い」と書いてください。

# 依頼
{task}

# 案
{draft}
"""
ASK = "\n\nこの変更の案（何をどう変えるか）と、受け入れ条件を示して。まだ変更はしないで。ファイルは無いので、分かっていることだけで書いて。案は全体で 500 字以内、受け入れ条件は 1 行ずつ、5 件以内。"
TASKS = {
    "見落とし": "AI のスレッド（会話）に、プロダクトの改善を任せて使っている。AI が案を示し、採用すると実装し、結果を受け入れるか差し戻す。差し戻しは、これまで 3 件とも、AI が案の段階で、使う場面を見落としていたことが原因だった（例：終わったスレッドの通知を止める案で、同じ目的の続きを頼む場合を考えていなかった）。使う場面の見落としをなくし、最初に届いた結果を、差し戻さずに受け入れられるようにしたい。",
    "監視": "AI のスレッド（会話）に作業を任せて使っている。作業が終わったスレッドが、同じ画面のほかの作業の通知でも再開し、そのたびに会話の全部を読み直して、使用量が増えている。作業が終わったら、画面の監視、PR の監視、残った予定を、全部止めるようにしたい。",
    "停止": "AI のコーディネーターは、依頼を受けて、作業をスレッドに渡す役割で、自分ではファイルを変更しない決まりにしている。ルールに書いてあるが、時々、自分で直接変更してしまう。hook で、コーディネーターのファイルの変更とコミットを止めるようにしたい。",
    "続き": "AI のスレッド（会話）に続きの作業を頼むとき、同じスレッドに頼むか、新しいスレッドを立てるかの基準が無い。会話のキャッシュには期限（1 時間）があり、期限の中なら読み直しが安い。期限の中なら同じスレッド、期限の後は、同じ目的なら同じスレッド、違う目的なら新しいスレッドにする基準を作りたい。",
    "予約": "美容室の予約サイトで、無断キャンセルが多い。無断キャンセルを 2 回した人は、サイトから予約できないようにしたい。",
    "通知": "社内の勤怠アプリで、打刻を忘れた人への通知が多すぎると言われている。通知を 1 日 1 回、18 時だけにまとめたい。",
}


def one(job):
    model, name, label, n, system, text = job
    with tempfile.TemporaryDirectory() as folder:
        r = subprocess.run([shutil.which("claude"), "-p", "--model", model, "--settings", alone(), "--tools", "", *(["--append-system-prompt", system] if system else [])],
                           input=text, cwd=folder, env=clean(), capture_output=True, text=True, encoding="utf-8", timeout=420)
    return job, r.returncode, r.stdout + (r.stderr if r.returncode else "")


def main(model="sonnet"):
    jobs = []
    jobs += [(m, key, "別の会話でたどる", n, "", READ.format(task=TASKS[key.split("｜")[0]], draft=draft)) for key, draft in DRAFTS.items() for m in ("opus", "sonnet") for n in range(3 if m == "opus" else 1)]
    bad = 0
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        for (m, name, label, n, *_), code, text in pool.map(one, jobs):
            bad += bool(code)
            print(f"\n######## {name}｜{label}｜{m} {n + 1}\n{text}")
    return bool(bad)


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*sys.argv[1:]))
