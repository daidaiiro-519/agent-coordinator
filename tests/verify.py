#!/usr/bin/env python3
"""プラグインの変更に関係する項目だけを、実際のモデルで 1 回検証する。GitHub Actions（.github/workflows/verify.yml）と手元で、同じ物を使う。手順は docs/VERIFY.md。

使い方：python3 tests/verify.py <項目> [モデル]（その項目を動かす。既定は sonnet。サインイン済みの claude が要る）
　　　　python3 tests/verify.py --need <比べるブランチ> <コミット>（まだ検証が必要な項目を JSON で出す。gh が要る）
NG があれば、不合格（終了コード 1）にする。結果は、GitHub Actions の要約にも書く。
"""
import json
import os
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
PLUGIN = "plugins/agent-coordinator/"
SHARED = ("hooks/hooks.json", "hooks/role.py", "hooks/utf8.py")  # 全部の項目が使うファイル
UNUSED = (".claude-plugin/", ".mcp.json", "LICENSE", "agents/coordinator/evals/", "agents/thread/evals/", "hooks/check_artifact_read.py", "hooks/check_pending.py", "hooks/check_reply_shape.py",
          "scripts/pulls.py", *(f"skills/{s}/evals/" for s in ("coordinator-local", "coordinator-projects", "coordinator-rules", "thread-rules")))  # 実際のモデルの動きに関係しないか、単体テストで足りるファイル
ITEMS = {  # 項目: (画面に出す名前, スクリプト, モデルの後に渡す引数, 関係するファイル)。ファイルは、名前の先頭が合う物
    "rules": ("依頼の割り振りとルール", "smoke_rules.py", (), ("skills/thread-rules/", "agents/thread", "hooks/restore_rules.py")),
    "claims": ("作業の担当", "smoke_claims.py", (), ("hooks/check_claims.py", "scripts/thread.py", "scripts/mcp.py")),
    "handoff": ("PC への引き渡し", "smoke_handoff.py", (), ("hooks/check_handoff.py", "scripts/thread.py")),
    "notices": ("届いたコメントへの対応", "smoke_notices.py", (), ("hooks/check_notices.py",)),
    "repeat": ("守ることと途中経過", "smoke_repeat.py", ("1",), ("hooks/progress.py", "hooks/restore_rules.py")),
    "choices": ("Agent と Skill の選択", "smoke_choices.py", (), ("skills/coordinator-rules/", "skills/coordinator-projects/", "agents/coordinator")),
    "local": ("ローカルの hook", "smoke_local.py", (), ("hooks/check_agent_call.py", "hooks/check_git_write.py", "hooks/check_write.py", "hooks/write_report.py", "hooks/sweep_on_start.py", "scripts/drivers/", "scripts/thread.py", "skills/coordinator-local/")),
    "events": ("操作のログ", "smoke_events.py", (), ("hooks/record_event.py", "hooks/collect_export.py", "scripts/events.py", "scripts/stops.py")),
}


def out(*args):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


def related(files):
    """変えたファイルに関係する項目"""
    names = [f.removeprefix(PLUGIN) for f in files if f.startswith(PLUGIN) and not f.removeprefix(PLUGIN).startswith(UNUSED)]
    return {k for k, v in ITEMS.items() if any(n.startswith((*v[3], *SHARED)) for n in names)}


def need(base, head, passed):
    """まだ検証が必要な項目。passed(コミット, 名前) は、そのコミットで、その項目が合格したか。合格した後に、関係するファイルが変わっていなければ、除く。"""
    def changed(since):
        return related(out("git", "diff", "--name-only", "--no-renames", since, head, "--", PLUGIN).splitlines())

    items = changed(out("git", "merge-base", base, head))
    commits = out("git", "rev-list", f"{base}..{head}").split() if items else []
    return [k for k in ITEMS if k in items and not any(k not in changed(c) and passed(c, ITEMS[k][0]) for c in commits)]


def passed(commit, title):
    runs = out("gh", "api", "-X", "GET", f"repos/{os.environ['GITHUB_REPOSITORY']}/commits/{commit}/check-runs", "-f", f"check_name={title}", "-f", "filter=all")
    return any(r["conclusion"] == "success" for r in json.loads(runs)["check_runs"])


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
    title, script, more, _ = ITEMS[item]
    began = time.time()
    r = subprocess.run([sys.executable, str(HERE / script), model, *more], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    print(r.stdout, flush=True)
    lines = [x for x in r.stdout.splitlines() if x.startswith("NG\t") or x.endswith("\tNG") or x.startswith("変更後\t0/")] or r.stdout.splitlines()[-3:]
    talks, *used = tokens(began)
    text = f"### {title}：{'不合格' if r.returncode else '合格'}\n\n" + "".join(f"- {x}\n".replace("\t", " ") for x in lines if r.returncode)
    text += f"\n{(time.time() - began) / 60:.1f} 分、会話 {talks} 件、入力 {used[0]:,}、キャッシュの読み込み {used[1]:,}、キャッシュの書き込み {used[2]:,}、出力 {used[3]:,} トークン\n"
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")
    return r.returncode


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["--need"] and len(sys.argv) == 4:
        print(json.dumps([{"item": k, "title": ITEMS[k][0]} for k in need(*sys.argv[2:], passed)], ensure_ascii=False))
    elif len(sys.argv) > 1 and sys.argv[1] in ITEMS:
        sys.exit(main(*sys.argv[1:]))
    else:
        sys.exit(__doc__)
