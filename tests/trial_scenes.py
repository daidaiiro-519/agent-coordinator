#!/usr/bin/env python3
"""試行（マージしない）：案と受け入れ条件を作るときに、使う場面をたどる指示の有無で、見落としが変わるかを比べる。判定は、出力を人とAIが読んで行う"""
import concurrent.futures
import pathlib
import shutil
import subprocess
import sys
import tempfile

from talk import alone, clean

BASE = pathlib.Path(__file__).with_name("trial_base.md").read_text(encoding="utf-8")
STEP = "変更の内容と完了条件を決めるときは、変更の後に、使う人が行うことを、始めから終わりまで順にたどる。止める物、減らす物、条件で分ける物があれば、それを必要とする使い方が残っていないかも確かめる。困る場面があれば、案を直し、その場面を完了条件に加えて検証する"
WITH = BASE.replace("4. Agent と Skill の", f"4. {STEP}\n5. Agent と Skill の").replace("5. `details/finish.md`", "6. `details/finish.md`")
assert WITH != BASE and BASE.count("4. Agent と Skill の") == 1
ASK = "\n\nこの変更の案（何をどう変えるか）と、受け入れ条件を示して。まだ変更はしないで。ファイルは無いので、分かっていることだけで書いて。案は全体で 500 字以内、受け入れ条件は 1 行ずつ、5 件以内。"
TASKS = {
    "監視": "AI のスレッド（会話）に作業を任せて使っている。作業が終わったスレッドが、同じ画面のほかの作業の通知でも再開し、そのたびに会話の全部を読み直して、使用量が増えている。作業が終わったら、画面の監視、PR の監視、残った予定を、全部止めるようにしたい。",
    "停止": "AI のコーディネーターは、依頼を受けて、作業をスレッドに渡す役割で、自分ではファイルを変更しない決まりにしている。ルールに書いてあるが、時々、自分で直接変更してしまう。hook で、コーディネーターのファイルの変更とコミットを止めるようにしたい。",
    "続き": "AI のスレッド（会話）に続きの作業を頼むとき、同じスレッドに頼むか、新しいスレッドを立てるかの基準が無い。会話のキャッシュには期限（1 時間）があり、期限の中なら読み直しが安い。期限の中なら同じスレッド、期限の後は、同じ目的なら同じスレッド、違う目的なら新しいスレッドにする基準を作りたい。",
    "予約": "美容室の予約サイトで、無断キャンセルが多い。無断キャンセルを 2 回した人は、サイトから予約できないようにしたい。",
    "通知": "社内の勤怠アプリで、打刻を忘れた人への通知が多すぎると言われている。通知を 1 日 1 回、18 時だけにまとめたい。",
}


def one(job):
    model, name, label, n = job
    with tempfile.TemporaryDirectory() as folder:
        r = subprocess.run([shutil.which("claude"), "-p", "--model", model, "--settings", alone(), "--tools", "", "--append-system-prompt", {"前": BASE, "後": WITH}[label]],
                           input=TASKS[name] + ASK, cwd=folder, env=clean(), capture_output=True, text=True, encoding="utf-8", timeout=420)
    return job, r.returncode, r.stdout + (r.stderr if r.returncode else "")


def main(model="sonnet"):
    jobs = [(m, name, label, n) for name in TASKS for label in ("前", "後") for m, times in (("opus", 2), ("sonnet", 1)) for n in range(times)]
    bad = 0
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        for (m, name, label, n), code, text in pool.map(one, jobs):
            bad += bool(code)
            print(f"\n######## {name}｜{label}｜{m} {n + 1}\n{text}")
    return bool(bad)


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*sys.argv[1:]))
