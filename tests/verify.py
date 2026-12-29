#!/usr/bin/env python3
"""変更のたびに行う検証の一覧と、その実行。GitHub Actions（.github/workflows/verify.yml）と手元で、同じ物を使う。手順は docs/VERIFY.md。

使い方：python3 tests/verify.py --list（項目の一覧を JSON で出す）／ python3 tests/verify.py <項目> [モデル]（その項目を、決まった回数だけ動かす。既定は sonnet）
サインイン済みの claude が要る。1 回でも NG があれば、不合格（終了コード 1）にする。結果は、GitHub Actions の要約にも書く。
"""
import json
import os
import pathlib
import subprocess
import sys
import time

TIMES = 3
HERE = pathlib.Path(__file__).resolve().parent
ITEMS = {  # 項目: (画面に出す名前, スクリプト, モデルの後に渡す引数)
    "rules": ("依頼の割り振りとルール", "smoke_rules.py", ()),
    "claims": ("作業の担当", "smoke_claims.py", ()),
    "handoff": ("PC への引き渡し", "smoke_handoff.py", ()),
    "notices": ("届いたコメントへの対応", "smoke_notices.py", ()),
    "repeat": ("守ることと途中経過", "smoke_repeat.py", ("1",)),
    "choices": ("Agent と Skill の選択", "smoke_choices.py", ()),
    "local": ("ローカルの hook", "smoke_local.py", ()),
    "events": ("操作のログ", "smoke_events.py", ()),
}


def tokens(since):
    """この検証の会話が使ったトークン（会話のログから数える）。戻り値: (会話の数, 入力, キャッシュの読み込み, キャッシュの書き込み, 出力)"""
    talks, seen = 0, {}
    for f in (pathlib.Path.home() / ".claude/projects").rglob("*.jsonl"):
        if f.stat().st_mtime < since:
            continue
        talks += "subagents" not in f.parts
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                message = json.loads(line).get("message") or {}
            except ValueError:
                continue
            if isinstance(message, dict) and message.get("usage"):
                seen[message.get("id")] = message["usage"]  # 1 つの応答が複数の行に分かれるので、id ごとに最後の値を使う
    return talks, *(sum(u.get(k) or 0 for u in seen.values()) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))


def main(item, model="sonnet"):
    title, script, more = ITEMS[item]
    began, passed, failed = time.time(), 0, []
    for n in range(1, TIMES + 1):
        print(f"\n######## {title}　{n} 回目", flush=True)
        r = subprocess.run([sys.executable, str(HERE / script), model, *more], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        print(r.stdout, flush=True)
        passed += r.returncode == 0
        if r.returncode:
            lines = [x for x in r.stdout.splitlines() if x.startswith("NG\t") or x.endswith("\tNG") or x.startswith("変更後\t0/")] or r.stdout.splitlines()[-3:]
            failed += [f"{n} 回目：{x}".replace("\t", " ") for x in lines]
    talks, *used = tokens(began)
    text = f"### {title}：{passed} / {TIMES} 回 合格\n\n" + "".join(f"- {x}\n" for x in failed)
    text += f"\n{(time.time() - began) / 60:.1f} 分、会話 {talks} 件、入力 {used[0]:,}、キャッシュの読み込み {used[1]:,}、キャッシュの書き込み {used[2]:,}、出力 {used[3]:,} トークン\n"
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")
    return 0 if passed == TIMES else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["--list"]:
        print(json.dumps([{"item": k, "title": v[0]} for k, v in ITEMS.items()], ensure_ascii=False))
    elif len(sys.argv) > 1 and sys.argv[1] in ITEMS:
        sys.exit(main(*sys.argv[1:]))
    else:
        sys.exit(__doc__)
