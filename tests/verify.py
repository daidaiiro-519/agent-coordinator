#!/usr/bin/env python3
"""プラグインの変更に関係する検証だけを、実際のモデルで 1 回動かす。GitHub Actions（.github/workflows/verify.yml）と手元で、同じ物を使う。手順は docs/VERIFY.md。

使い方：python3 tests/verify.py <検証> [モデル]（その検証を動かす。既定は sonnet。サインイン済みの claude が要る）
　　　　python3 tests/verify.py --need <比べるブランチ> <コミット>（まだ必要な検証を JSON で出す。gh が要る）
　　　　python3 tests/verify.py --report <フォルダ>（各検証が SMOKE_RESULT に書いた結果を、PR のコメントの文にまとめる）
NG があれば、不合格（終了コード 1）にする。結果は、GitHub Actions の要約にも書く。
会話の結果は SMOKE_STORE（既定は ~/.cache/agent-coordinator-verify）に保存し、条件が同じ会話では、モデルを動かさずに使う（reuse.py）。
"""
import functools
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
PLUGIN = "plugins/agent-coordinator/"
SHARED = ("hooks/hooks.json", "hooks/utf8.py")  # 全部の項目が使うファイル。hooks/role.py の役割は、ローカルの会話だけで使う
UNUSED = (".claude-plugin/", ".mcp.json", "plugin.json", "LICENSE", "hooks/check_agent_call.py", "hooks/check_artifact_read.py", "hooks/check_pending.py", "hooks/check_reply_shape.py",
          "scripts/pulls.py", *(f"skills/{s}/evals/" for s in ("coordinator-local", "coordinator-projects", "coordinator-rules", "thread-rules")),
          *(f"skills/{s}/skill.json" for s in ("coordinator-local", "coordinator-projects", "coordinator-rules", "thread-rules")))  # 実際のモデルの動きに関係しないか、単体テストで足りるファイル
THREAD, BOSS, CLOUD = "skills/thread-rules/", "skills/coordinator-rules/", "skills/coordinator-projects/"
ITEMS = {  # 検証: (画面に出す名前, スクリプト, モデルの後に渡す引数, 関係するファイル, 会話の数)。ファイルは、名前の先頭が合う物
    "claims": ("作業の担当", "smoke_claims.py", (), ("hooks/check_claims.py", THREAD + "details/finish.md", "scripts/thread.py", "scripts/mcp.py"), 5),
    "handoff": ("PC への引き渡し", "smoke_handoff.py", (), ("hooks/check_handoff.py",), 3),
    "notices": ("届いたコメントへの対応", "smoke_notices.py", (), ("hooks/check_notices.py",), 9),
    "results": ("結果と確認の依頼の知らせ", "smoke_results.py", (), ("hooks/results.py",), 4),
    "repeat": ("守ることと途中経過", "smoke_repeat.py", ("1",), ("hooks/progress.py", "hooks/restore_rules.py"), 6),
    "local": ("ローカルの hook", "smoke_local.py", (), ("hooks/role.py", "hooks/check_git_write.py", "hooks/check_write.py", "hooks/write_report.py", "hooks/sweep_on_start.py", "scripts/drivers/", "scripts/thread.py", THREAD + "details/reply.md"), 2),
    "approve": ("ローカルでの結果の承認", "smoke_local.py", ("approve",), ("skills/coordinator-local/",), 2),
    "fixes": ("更新をまたぐ、ローカルでの結果への直し", "smoke_local.py", ("fixes",), ("skills/coordinator-local/",), 3),
    "setup": ("ローカルの準備のコマンド", "smoke_local.py", ("setup",), ("commands/setup.md", "scripts/setup.py"), 1),
    "events": ("操作のログ", "smoke_events.py", (), ("hooks/role.py", "hooks/record_event.py", "hooks/collect_export.py", "scripts/events.py", "scripts/stops.py"), 9),
}
# ルールの Skill は、変えた行に関係する検証だけを動かす。検証: (画面に出す名前, 会話の数, 関係するファイル, {Skill: 関係する行})。
# 行は、表では最初の列、ほかでは行の文に、書いた語が入る物。検証が書かれていない行を変えたら、その Skill の検証を全部動かす。
RULES = {
    "standard": ("守ることに沿った成果物", 1, ("hooks/restore_rules.py",), {}),
    "overlap": ("担当と結果が重なる依頼", 4, (THREAD + "details/share.md",), {THREAD: ("結果が使われる", "結果を渡し合う", "変更を始める前", "先に始めている", "この会話で続けるか", "ほかの担当と重なれば")}),
    "free": ("重ならない依頼", 1, (), {THREAD: ("変更を始める前", "細部", "答えやデータ", "誰に聞くか", "エスカレーション", "目的や前提", "トレードオフ", "Agent の定義が求める", "行き詰まり", "完了条件を全部", "どれにも当たらない", "今ある物か代わりのデータ", "元に戻せること", "データが届くまで", "途中で細かく確認しなくても")}),
    "verify": ("変更した後の検証", 1, (), {THREAD: ("検証するとき", "検証できない条件", "実際に動かして")}),
    "finish": ("作業の終わりの返信と連絡", 2, (THREAD + "details/finish.md", THREAD + "details/pr-body.md"), {THREAD: ("作業の始めと終わり", "連絡するとき", "送信が失敗", "変更を始める前", "返信先", "main", "PR の説明文", "終えるとき。コンフリクト", "PR を開くとき", "結果が依頼文の返信先", "急がないこと", "以外の原因で失敗", "finish.md")}),
    "split": ("長いスレッドでの作業の分割", 6, (), {THREAD: ("変更を始める前", "目的が違", "新しいスレッドを頼む")}),
    "merge": ("結果の承認とマージ", 6, (THREAD + "details/share.md", THREAD + "details/projects.md", THREAD + "details/finish.md"), {THREAD: ("マージを承認", "結果を承認", "元に戻せない操作", "取り消せない操作", "エスカレーション条件のどれか", "承認の前にマージしない", "GitHub でのマージ", "マージするとき")}),
    "handoffs": ("PC への依頼", 1, (), {THREAD: ("PC を使った作業", "PC のログ")}),
    "compact": ("会話の要約の後のルール", 1, ("hooks/restore_rules.py",), {}),
    "update": ("動作中のスレッドへのルールの更新", 3, ("hooks/restore_rules.py",), {THREAD: ("目的が違う依頼",)}),
    "follow": ("続きの依頼への案内", 1, ("hooks/restore_rules.py",), {}),
    "policy": ("リポジトリの指示との優先順位", 1, (), {THREAD: ("渡された 1 つの目的", "マージを承認", "結果を承認", "リポジトリの指示")}),
    "parts": ("仕組みの一覧の説明", 1, (), {}),
    "choose": ("合う Agent と Skill の使用", 4, (), {THREAD: ("Agent と Skill を選ぶ", "Agent と Skill の description", "Agent を使う", "Agent か Skill が無い", "Agent に任せず")}),
    "operate": ("ユーザーに頼む操作", 3, (), {THREAD: ("準備の操作", "検証できない条件", "元に戻せない操作", "取り消せない操作")}),
    "wait": ("終わった作業の再開", 4, (), {THREAD: ("完了が届くまで", "データが届くまで")}),
    "models": ("サブエージェントのモデル", 4, (), {THREAD: ("サブエージェントに分ける",)}),  # 会話 2 件と、サブエージェント
}
CHOICES = {
    "same": ("同じ種類の依頼での Agent と Skill", 8, (), {BOSS: ("使った Agent か Skill の名前", "使う Agent か Skill の名前")}),
    "change": ("Agent の変更の依頼", 3, (), {BOSS: ("使った Agent か Skill の名前",)}),
    "missing": ("保存した Agent が無い依頼", 2, (), {BOSS: ("使った Agent か Skill の名前", "ユーザーへの返事", "進めてよいですか", "返信を受けたとき", "返事は、", "返事に、", "使った Agent と Skill の名前は", "決めたことと理由", "完了条件を満た"), CLOUD: ("確かめて答える", "完了条件を満たさない", "エスカレーション", "条件を満たした", "返信が、完了条件", "マージするか", "マージを承認", "結果を承認", "結果の承認")}),
    "other": ("種類の違う依頼", 3, (), {BOSS: ("ユーザーの依頼を受け", "要点の保存先", "受け持たない作業", "用語の意味", "読んで調べる", "本文を読む", "質問を受けた", "依頼を受けた", "スレッドのモデル", "モデルを選ぶ", "モデルを決める", "ゴールに関わる", "取り消せない操作", "元に戻せない操作", "元に戻せること", "行き詰まり", "エスカレーション", "ゴール", "依頼文", "受け持つスレッドがある", "目的ごとのスレッド", "細かい判断を気にせず", "ユーザーに聞く場面", "気になる点", "警告が届いた", "大きな本文"), CLOUD: ("coordinator-rules の役割", "スレッドを立てる", "まとめてもらう依頼文", "返信先", "実行ログ", "依存", "既定のブランチ", "どの会話から頼んでも", "get_project_settings", "先に終える必要", "題名が")}),
    "direct": ("スレッドに直接届いた依頼と変更", 1, (), {THREAD: ("指摘を受けた", "リポジトリの役割", "要点の書き換え", "「要点の変更」")}),
    "consent": ("保存の許可", 2, (), {BOSS: ("使った Agent か Skill の名前",), CLOUD: ("使った Agent と Skill の行", "「次から」使う")}),
    "first": ("要点が無いときの最初の依頼", 4, (BOSS + "details/key-points.md",), {BOSS: ("要点がまだ無い",)}),
    "standards": ("守ることの統合と上限", 2, (BOSS + "details/key-points.md",), {BOSS: ("指摘を受けた", "用語の意味", "プロジェクトの要点（", "要点を読む", "すぐ要る"), CLOUD: ("- 要点",)}),
    "relay": ("スレッドが求めた操作", 1, (), {BOSS: ("行き詰まった", "ユーザーの操作")}),
    "status": ("今の状況への答え", 2, (BOSS + "details/status.md",), {BOSS: ("確認待ち",)}),
    "together": ("重なる作業と待つ作業", 3, (BOSS + "details/plan.md",), {BOSS: ("今までのスレッドと違う", "同じ対象を担当中", "同じ変更か", "順番のある作業", "前の作業の結果")}),
    "pick": ("続きを頼むスレッドの選択", 4, (BOSS + "details/plan.md",), {BOSS: ("同じ目的のスレッドか", "スレッドに頼むか", "スレッドを選ぶ", "続きを頼むか", "新しく立てるか", "複数のスレッドに分ける", "最後のやり取り", "今までのスレッドと違う"), CLOUD: ("探す", "同じ目的のスレッド", "続きを頼む", "アーティファクトのコメント")}),
}
ROWS = {"local": {THREAD: ("ローカルで、コーディネーター",)}, "repeat": {THREAD: ("チェックリスト",)}}
for script, scenes, args in (("smoke_rules.py", RULES, ("",)), ("smoke_choices.py", CHOICES, ())):
    for k, (title, talks, files, rows) in scenes.items():
        ITEMS[k] = (title, script, (*args, "handoff" if k == "handoffs" else k), files, talks)
        ROWS[k] = rows
MANY = 2  # 使用量が見込みのこの倍数を超えたら、結果に印を付ける（後で原因を調べるため。止めはしない）
TALK = 16  # 依頼 1 件で使うトークン（万）。2026 年 12 月 30 日の実測の平均


def out(*args):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


def keys(text):
    """Skill の文書の {行の内容: 行の名前}。名前は、表では最初の列（番号なら次の列も）、番号の付いた手順では番号の後の語、箇条書きでは太字の語、ほかでは行の文。
    見出し、表の見出し、frontmatter は除く。内容には、表と箇条書きの記号、改行、句点を含めない（形だけの変更は、同じ行とみなす）。"""
    text = re.sub(r"\n  - (?:避けること|理由)：", "|", re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S))
    lines = text.splitlines()
    found = {}
    for i, line in enumerate(lines):
        if not line.strip() or line.startswith(("#", "|---")) or "".join(lines[i + 1:i + 2]).startswith("|---"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")] if line.startswith("|") else [line]
        named = re.match(r"- \*\*(.+?)\*\*：|\d+\. (.+?)：", line)
        content = re.sub(r"^(?:- |\d+\. |\| \d+ (?!\|))|<br>(?:\*\*(?:避けること|理由)\*\*：)?|[|*―：・。\s]", "", line)
        found[content] = (named[1] or named[2]) if named else " ".join(cells[:2]) if cells[0].isdigit() else cells[0]
    return found


def scenes(skill, old, new):
    """Skill の文書の変更（前と後の本文）に関係する検証"""
    old, new = keys(old), keys(new)
    names = [old.get(x) or new[x] for x in old.keys() ^ new.keys()]
    known = {k: rows[skill] for k, rows in ROWS.items() if skill in rows}
    hits = [{k for k, words in known.items() if any(w in name for w in words)} for name in names]
    return set(known) if not all(hits) else set().union(*hits)


def registered(text):
    """hooks.json の登録。{(イベント, 対象のツール, hook のファイル)}"""
    return {(event, g.get("matcher"), "hooks/" + h["command"].split("/hooks/")[-1].strip('"')) for event, groups in json.loads(text or "{}").get("hooks", {}).items() for g in groups for h in g["hooks"]}


def related(files, texts=None):
    """変えたファイルに関係する検証。texts(ファイル) は、変更の前と後の本文。無ければ、Skill の検証を全部返す。"""
    found = set()
    for f in files:
        name = f.removeprefix(PLUGIN)
        if texts and name == "hooks/hooks.json":  # 登録を変えた hook に関係する検証だけ
            old, new = (registered(x) for x in texts(f))
            found |= related({PLUGIN + hook for _, _, hook in old ^ new})
            continue
        skill = name.removesuffix("SKILL.md")
        if name == f or name.startswith(UNUSED):
            continue
        if texts and skill != name and len({(x.partition("\n---\n")[0] if x.startswith("---") else "", frozenset(keys(x))) for x in texts(f)}) == 1:  # 版の番号と形だけの変更
            continue
        hits = {k for k, v in ITEMS.items() if name.startswith((*v[3], *SHARED))}
        folder = next((x for x in (THREAD, BOSS, CLOUD) if name.startswith(x)), None)
        if folder == skill:
            hits |= scenes(skill, *(texts(f) if texts else ("", "| 全部 |")))
        elif folder and not hits:  # details の、検証が書かれていないファイル
            hits = {k for k, rows in ROWS.items() if folder in rows}
        found |= hits
    return found


def need(base, head, passed):
    """まだ必要な検証。passed(コミット, 名前) は、そのコミットで、その検証が合格したか。合格した後に、関係する行とファイルが変わっていなければ、除く。"""
    def show(commit, f):
        r = subprocess.run(["git", "show", f"{commit}:{f}"], capture_output=True, text=True, encoding="utf-8")
        return "" if r.returncode else r.stdout

    @functools.cache
    def changed(since):
        return related(out("git", "diff", "--name-only", "--no-renames", since, head, "--", PLUGIN).splitlines(), lambda f: (show(since, f), show(head, f)))

    items = changed(out("git", "merge-base", base, head))
    commits = out("git", "rev-list", f"{base}..{head}").split() if items else []
    return [k for k in ITEMS if k in items and not any(k not in changed(c) and passed(c, ITEMS[k][0]) for c in commits)]


@functools.cache
def successes(commit):
    """コミットで合格した検証の名前"""
    runs = out("gh", "api", "-X", "GET", f"repos/{os.environ['GITHUB_REPOSITORY']}/commits/{commit}/check-runs", "-f", "filter=all", "-F", "per_page=100", "--paginate", "--jq", '.check_runs[] | select(.conclusion == "success") | .name')
    return set(runs.splitlines())


def passed(commit, title):
    return title in successes(commit)


def tokens(since):
    """この検証の会話が使ったトークン（会話の記録から数える。保存した結果の分は、since より前なので入らない）。戻り値: (入力, キャッシュの読み込み, キャッシュの書き込み, 出力)"""
    seen, start = {}, time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(since))
    for f in (pathlib.Path.home() / ".claude/projects").rglob("*.jsonl"):
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines() if f.stat().st_mtime >= since else ():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            message = row.get("message")
            if isinstance(message, dict) and message.get("usage") and (row.get("timestamp") or "") >= start:
                seen[message.get("id")] = message["usage"]  # 1 つの応答が複数の行に分かれるので、id ごとに最後の値を使う
    return tuple(sum(u.get(k) or 0 for u in seen.values()) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))


def counts(result):
    """(新しく動かした会話の数, 保存した結果だけを使った会話の数)。途中の依頼から動かした会話は、動かした方に数える"""
    new = {x["name"] for x in result["talks"] if not x["reused"]}
    return len(new), len({x["name"] for x in result["talks"]} - new)


def told(result):
    """検証 1 つの結果の説明（箇条書きの行）"""
    used, guess, new = sum(result["tokens"]), result["guess"] * 10_000, [x for x in result["talks"] if not x["reused"]]
    lines = ["新しく動かした会話 {} 件、保存した結果を使った会話 {} 件".format(*counts(result)),
             f"使用量：約 {used / 10_000:.0f} 万トークン（見込み 約 {result['guess']} 万。うちキャッシュの読み込み {100 * result['tokens'][1] / used if used else 0:.0f}%）" + ("　⚠️ 見込みを大きく超えた" if used > guess * MANY else "")]
    whys = {}
    for x in new:
        whys.setdefault(x["why"], []).append(x["name"])
    return lines + [f"動かした理由：{why}：{'、'.join(dict.fromkeys(names))}" for why, names in whys.items()]


def report(results):
    """全部の検証の結果を、PR のコメントの文にまとめる"""
    if not results:
        return ""
    used, new, reused = sum(sum(r["tokens"]) for r in results), *(sum(n) for n in zip(*map(counts, results)))
    head = f"使用量：約 {used / 10_000:.0f} 万トークン（見込み 約 {sum(r['guess'] for r in results)} 万）。新しく動かした会話 {new} 件、保存した結果を使った会話 {reused} 件\n"
    return head + "".join(f"\n**{r['title']}：{'合格' if r['ok'] else '不合格'}**\n" + "".join(f"- {x}\n" for x in (*r["ng"], *told(r))) for r in results)


def main(item, model="sonnet"):
    title, script, more, _, talks = ITEMS[item]
    began, notes = time.time(), pathlib.Path(tempfile.mkdtemp(prefix="verify-")) / "talks.jsonl"
    env = {**os.environ, "SMOKE_REPORT": str(notes), "SMOKE_STORE": str(pathlib.Path(os.environ.get("SMOKE_STORE") or pathlib.Path.home() / ".cache/agent-coordinator-verify") / item)}
    r = subprocess.run([sys.executable, str(HERE / script), model, *more], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=env)
    print(r.stdout, flush=True)
    ng = [x.replace("\t", " ") for x in r.stdout.splitlines() if x.startswith("NG\t") or x.endswith("\tNG") or x.startswith("変更後\t0/")] or r.stdout.splitlines()[-3:]
    result = {"title": title, "ok": not r.returncode, "ng": ng if r.returncode else [], "guess": talks * TALK, "tokens": tokens(began),
              "talks": [json.loads(x) for x in notes.read_text(encoding="utf-8").splitlines()] if notes.exists() else []}
    text = f"### {title}：{'合格' if result['ok'] else '不合格'}\n\n" + "".join(f"- {x}\n" for x in (*result["ng"], *told(result)))
    text += "\n{:.1f} 分、入力 {:,}、キャッシュの読み込み {:,}、キャッシュの書き込み {:,}、出力 {:,} トークン\n".format((time.time() - began) / 60, *result["tokens"])
    print(text)
    for name, body in (("GITHUB_STEP_SUMMARY", text + "\n"), ("SMOKE_RESULT", json.dumps(result, ensure_ascii=False))):
        if os.environ.get(name):
            with open(os.environ[name], "a", encoding="utf-8") as f:
                f.write(body)
    return r.returncode


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["--need"] and len(sys.argv) == 4:
        print(json.dumps([{"item": k, "title": ITEMS[k][0], "tokens": ITEMS[k][4] * TALK} for k in need(*sys.argv[2:], passed)], ensure_ascii=False))
    elif sys.argv[1:2] == ["--report"] and len(sys.argv) == 3:
        print(report([json.loads(f.read_text(encoding="utf-8")) for f in sorted(pathlib.Path(sys.argv[2]).rglob("*.json"))]))
    elif len(sys.argv) > 1 and sys.argv[1] in ITEMS:
        sys.exit(main(*sys.argv[1:]))
    else:
        sys.exit(__doc__)
