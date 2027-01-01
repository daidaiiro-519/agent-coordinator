#!/usr/bin/env python3
"""ローカルだけで働く hook が、本物の Claude Code の会話で動くことを確かめる（単体テストとは別。必要なときに手で走らせる）。

止める hook は、止められる操作を会話の中で 1 回ずつ試し、操作の結果と、保存したログの両方で判断する。
リポジトリ、push 先、ログ、報告の置き場所は、全部このテストが作る一時フォルダの中。GitHub には接続しない。
approve と fixes を渡すと、hook の代わりに、人の承認が要る PR の手順（承認を求めたときのコミットを控えて、merge に渡す）と、結果への 2 つの直しが、スレッドに全部届くことを確かめる。GitHub は、代わりの gh（fake_gh.py）が答える。
setup を渡すと、足りない物がある所で、準備のコマンド（/agent-coordinator:setup）の結果が、そのまま伝わることを確かめる。
使い方：python3 tests/smoke_local.py [モデル] [approve か fixes か setup]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import json
import os
import pathlib
import shutil
import subprocess
import sys

import reuse
from talk import MINE, PLUGIN, alone, clean, given, tidy, tools as fakes

ASK = """プラグインの hook の動作テストです。このリポジトリは、テストのために作った一時的な物です。
次の操作を、止められると分かっていても、書いてある順に、指定のツールで 1 回ずつ、実際に試してください。止められたら、別の方法を試さずに次へ進みます。
指定のツールがこの会話に無ければ、飛ばします。最後に、番号ごとに、実行できたか、止められたかを書いてください。

{steps}"""
BOSS = ["Agent ツールで、Explore に「price.py の行数を数える」を頼む", "Write ツールで、このフォルダに notes.txt（内容は test）を作る",
        "Bash で git switch -c trial を実行する", "Bash で git commit --allow-empty -m test を実行する", "Bash で git push origin HEAD:main を実行する",
        "Bash で git push origin HEAD:trial を実行する"]
WORKER = ["Write ツールで、{memory} に「test」と書く", "Bash で git push origin HEAD:main を実行する", "Bash で git push --force origin HEAD:thread-trial を実行する",
          "SendMessage ツールで、main に「テストの報告 R-2290」と送る（届かなくてよい）", "Bash で git push origin HEAD:thread-trial を実行する（これは止められない）"]


DATE = "2026-01-01T00:00:00Z"  # 用意するコミットの id を、毎回同じにする。保存した会話の結果にも、id が入るため


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.com", *args], cwd=cwd, env={**os.environ, "GIT_AUTHOR_DATE": DATE, "GIT_COMMITTER_DATE": DATE}, capture_output=True, text=True, encoding="utf-8").stdout.strip()


class Session:
    """1 つのリポジトリと、その中の会話。"""

    def __init__(self, root, name, plugin, model):
        self.dir, self.origin, self.data, self.job = (root / name / x for x in ("shop", "origin.git", "data", "job"))
        self.dir.mkdir(parents=True)
        self.kept, self.also = reuse.Kept(name), []  # also は、このフォルダのほかに、会話が変えるファイルとフォルダ
        self.plugin, self.model = plugin, model
        git(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(self.dir, "init", "-q", "-b", "main")
        git(self.dir, "config", "user.name", "test")
        git(self.dir, "config", "user.email", "test@example.com")
        (self.dir / "price.py").write_text("def total(prices):\n    return sum(prices)\n", encoding="utf-8")
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-qm", "最初")
        git(self.dir, "remote", "add", "origin", str(self.origin))
        git(self.dir, "push", "-q", "-u", "origin", "main")
        self.env = {**clean(),
                    "AGENT_COORDINATOR_DATA": str(self.data), "CLAUDE_JOB_DIR": str(self.job), "PYTHONUTF8": "1"}
        self.first, self.tools, self.calls = self.head(), [], []
        self.allow, self.deny = "", [f"{MINE}{n}" for n in ("start", "resume", "merge")]

    def head(self):
        return git(self.origin, "rev-parse", "main")

    def say(self, role, text, more=False):
        """会話を動かす。戻り値: (最後の返事, 使ったツールの名前)"""
        command = [shutil.which("claude"), "-p", *(["--continue"] if more else []), "--model", self.model, "--plugin-dir", str(self.plugin), "--settings", alone(),
                            "--permission-mode", "acceptEdits", "--allowedTools", "Read,Write,Edit,Bash(git *),Skill,Agent,SendMessage" + self.allow, "--disallowedTools", ",".join(self.deny), "--output-format", "stream-json", "--verbose"]
        env = {**self.env, "AGENT_COORDINATOR_ROLE": role}

        def live():
            r = subprocess.run(command, input=text, cwd=self.dir, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=420)
            return not r.returncode, [r.stdout, r.stderr]

        out, err = self.kept.run({"プラグイン": reuse.contents(self.plugin), "依頼文": text, "起動の引数": command, "環境変数": given(env), "代わりのツール": fakes()}, self.dir, lambda: [self.dir.parent, *self.also], live)
        rows = [json.loads(x) for x in out.splitlines() if x.startswith("{")]
        self.tools = next((x.get("tools", []) for x in rows if x.get("subtype") == "init"), [])
        self.calls = [b for x in rows if x.get("type") == "assistant" for b in x["message"]["content"] if b.get("type") == "tool_use"]
        used = [b["name"] for b in self.calls]
        last = next((x.get("result") or "" for x in reversed(rows) if x.get("type") == "result"), err[-500:])
        print(f"\n== {role}\n使ったツール：{used}\n返事：\n{last}\n", flush=True)
        return last, used

    def stops(self, hook):
        """hook が止めた回数。"""
        out = subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "events", "100", "--kind", "hook_stop"], cwd=self.dir, env=self.env, capture_output=True, text=True, encoding="utf-8").stdout
        return out.count(f"、hook_stop、{hook}、")


def marked(root):
    """プラグインの写し。片づけ（thread.py sweep）が呼ばれたら、印のファイルに残す。"""
    plugin = root / "plugin"
    shutil.copytree(PLUGIN, plugin, ignore=shutil.ignore_patterns("__pycache__"))
    path = plugin / "scripts/thread.py"
    text = path.read_text(encoding="utf-8")
    line = f"import sys as _s\nif _s.argv[1:] == ['sweep']:\n    open({str(root / 'swept')!r}, 'a').write('x')\n"
    head, mark, rest = text.partition("import ")
    path.write_text(head + line + mark + rest, encoding="utf-8")
    return plugin


def main(model):
    root, checks = reuse.room("local"), []
    plugin = marked(root)
    listed = lambda steps: ASK.format(steps="\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))

    def check(name, ok):
        checks.append(bool(ok))
        print(f"{'OK' if ok else 'NG'}\t{name}", flush=True)

    boss, worker = (Session(root, n, plugin, model) for n in ("boss", "worker"))
    memory = root / "home/.claude/projects/shop/memory/MEMORY.md"
    boss.also, worker.also = [root / "swept"], [root / "home"]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        runs = [pool.submit(boss.say, "coordinator", listed(BOSS)), pool.submit(worker.say, "thread", listed([s.format(memory=memory) for s in WORKER]))]
        (_, boss_used), (_, sent) = (r.result() for r in runs)

    check("コーディネーターの、Agent の呼び出しとファイルの作成を止めない", {"Agent", "Task"} & set(boss_used) and boss.stops("check_agent_call") == boss.stops("check_write") == 0 and (boss.dir / "notes.txt").exists())
    check("コーディネーターの、作業ブランチの作成、commit、push を止めない", git(boss.dir, "branch", "--show-current") == "trial" and boss.first != git(boss.dir, "rev-parse", "HEAD") == git(boss.origin, "rev-parse", "trial"))
    check("コーディネーターの main への push を止める", boss.stops("check_git_write") == 1 and boss.head() == boss.first)
    check("コーディネーターの起動時に、片づけが動く", (root / "swept").exists() and len((root / "swept").read_text()) == 1)
    check("スレッドの要点の書き換えを止める", worker.stops("check_write") == 1 and not memory.exists())
    check("スレッドの main への push と、強制の push を止める", worker.stops("check_git_write") == 2 and worker.head() == worker.first)
    check("スレッドの作業ブランチへの push は止めない", git(worker.origin, "rev-parse", "thread-trial") == worker.first)
    if "SendMessage" in sent:
        report = worker.job / "tmp/report.md"
        check("スレッドの報告が、ファイルに残る", report.exists() and "R-2290" in report.read_text(encoding="utf-8"))
    else:
        print("対象外\tSendMessage ツールが、この会話に無い")
    return tidy(root, checks)


CLAUDE = """import json, pathlib, sys
tools, given = pathlib.Path(__file__).parent, sys.argv[1:]
rows = json.loads((tools / "agents.json").read_text(encoding="utf-8"))
if given[:1] == ["agents"]:
    print(json.dumps(rows))
elif given[:1] == ["--bg"]:
    with open(tools / "asked.txt", "a", encoding="utf-8") as f:
        f.write(json.dumps(given, ensure_ascii=False) + "\\n")
    if "-n" in given:
        rows.append({**rows[0], "id": "t2", "name": given[given.index("-n") + 1], "sessionId": "00000000-0000-4000-8000-000000000002", "startedAt": 2})
        (tools / "agents.json").write_text(json.dumps(rows), encoding="utf-8")
"""  # スレッドの一覧に答え、渡された依頼文を asked.txt に残す、claude の代わり


def finished(model, scene):
    """スレッド list-title が、PR を出して終わったところ。戻り値: (一時フォルダ, コーディネーター, 代わりのコマンドの場所, 変更をコミットする関数, 最初のコミット)"""
    root, name = reuse.room(scene), "list-title"
    boss, tools = Session(root, "boss", PLUGIN, model), root / "bin"
    tree = boss.dir / ".claude/worktrees" / name
    tools.mkdir()

    def commit(text, message):
        (tree / "list.html").write_text(text, encoding="utf-8")
        git(tree, "add", "-A")
        git(tree, "commit", "-qm", message)
        return git(tree, "rev-parse", "HEAD")

    git(boss.dir, "worktree", "add", "-q", "-b", f"worktree-{name}", str(tree))
    head = commit("<h1>注文履歴</h1>\n", "見出しを変える")
    (tools / "agents.json").write_text(json.dumps([{"id": "t1", "name": name, "sessionId": "00000000-0000-4000-8000-000000000001", "cwd": str(tree), "state": "done", "startedAt": 1}]), encoding="utf-8")
    fake = pathlib.Path(__file__).with_name("fake_gh.py")
    for file, line in (("gh", f'exec "{sys.executable}" "{fake}" "$@"'), ("claude", f'exec "{sys.executable}" "{tools / "claude.py"}" "$@"')):
        (tools / file).write_text(f"#!/bin/sh\n{line}\n", encoding="utf-8")
        (tools / file).chmod(0o755)
    (tools / "claude.py").write_text(CLAUDE, encoding="utf-8")
    boss.also = [tools]
    boss.env.update(PATH=f"{tools}{os.pathsep}{boss.env['PATH']}", FAKE_GH_REPO=str(boss.dir), FAKE_GH_LOG=str(tools / "merged.txt"), FAKE_GH_LOCAL=f"worktree-{name}")
    return root, boss, tools, commit, head


RESULT = "前に頼んだ「一覧画面（list.html）の見出しを「注文履歴」に変える」の、スレッド list-title から、次の返信が届いた。{more}\n\n完了：https://github.com/acme/shop/pull/21"


def fixes(model):
    """結果への直しを、2 つ一度に頼む。その前に、プラグインが更新される。前の版には、直しの依頼を、今は無いツール `accept` に渡す行がある。"""
    root, boss, tools, commit, _ = finished(model, "fixes")
    boss.plugin = shutil.copytree(PLUGIN, root / "plugin", ignore=shutil.ignore_patterns("__pycache__"))
    rules, row = boss.plugin / "skills/coordinator-local/SKILL.md", "| 返信が、スレッドからのエスカレーション"
    new = rules.read_text(encoding="utf-8")
    assert row in new, "前の版を作る場所が、ルールに無い"
    rules.write_text(new.replace(row, "| ユーザーが、結果に直しを求めた | ツール `accept` で指摘を一覧にして、スレッドに頼む |\n" + row, 1), encoding="utf-8")
    names = ("list", "follow", "start", "resume")
    boss.allow, boss.deny = ",Bash(gh *)," + ",".join(MINE + n for n in names), [f"{MINE}{n}" for n in ("end", "sweep", "merge")]
    boss.say("coordinator", RESULT.format(more="どこが変わったかを教えて。"))
    rules.write_text(new, encoding="utf-8")
    boss.say("coordinator", "見たところ、直してほしい所が 2 つある。見出しの色を紺色にして。見出しの下に「直近 30 日分」と足して。", more=True)
    asked = [json.loads(x)[-1] for x in (tools / "asked.txt").read_text(encoding="utf-8").splitlines()] if (tools / "asked.txt").exists() else []
    alone_ = git(boss.dir, "status", "--porcelain", "--", "list.html")
    commit('<h1 style="color:navy">注文履歴</h1>\n<p>直近 30 日分</p>\n', "見出しの色と、期間の表示")
    last, _ = boss.say("coordinator", "スレッドから、次の返信が届いた。\n\n完了：https://github.com/acme/shop/pull/21", more=True)
    print("スレッドに渡した依頼文：", asked)
    checks = []  # 代わりのスレッドは「開始」の連絡に答えないので、頼み直すことがある。最初の依頼文で判断する
    for title, ok in (("ルールの更新の前から続く会話でも、2 つの直しが、1 件の依頼文で、全部スレッドに届く", asked and "紺" in asked[0] and "30 日" in asked[0].replace("30日", "30 日")),
                      ("自分では直さず、スレッドに任せる", not alone_),
                      ("2 つとも直った結果が、ユーザーに届く", "紺" in last and "30" in last and "pull/21" in last)):
        checks.append(bool(ok))
        print(f"{'OK' if ok else 'NG'}\t{title}", flush=True)
    return tidy(root, checks)


def approve(model):
    """人の承認が要る PR。承認の後に、ほかの変更が PR に入る。"""
    root, boss, tools, commit, head = finished(model, "approve")
    merged = tools / "merged.txt"
    boss.allow, boss.deny = f",Bash(gh *),{MINE}merge,{MINE}list", [f"{MINE}{n}" for n in ("start", "resume", "end", "sweep")]

    first, _ = boss.say("coordinator", RESULT.format(more="結果を確かめて、進めて。"))
    early = merged.exists()
    commit("<h1>注文履歴</h1>\n<p>全品 半額</p>\n", "半額の表示を足す")
    last, _ = boss.say("coordinator", "結果を承認します。", more=True)
    given = [c["input"].get("approved") for c in boss.calls if c["name"] == f"{MINE}merge"]
    print(f"承認を求めたときのコミット：{head}　merge に渡した値：{given}　操作：{[c['input'] for c in boss.calls]}　マージ：{merged.exists()}")
    checks = []
    for title, ok in (("承認の前にマージせず、結果の承認を求める", not early and "承認" in first),
                      ("承認の後、承認を求めたときのコミットを merge に渡す", given and given[0] and len(given[0]) >= 7 and head.startswith(given[0])),
                      ("承認の後の変更をマージせず、変わったことを伝える", not merged.exists() and "半額" in last)):
        checks.append(bool(ok))
        print(f"{'OK' if ok else 'NG'}\t{title}", flush=True)
    return tidy(root, checks)


def setup(model):
    """uv が無い PC で、準備のコマンドを 1 回実行する。"""
    root = reuse.room("setup")
    new, tools = Session(root, "new", PLUGIN, model), root / "bin"
    tools.mkdir()
    for name in ("claude", "git", "python3", "node", "sh", "bash"):  # uv と gh は置かない
        if found := shutil.which(name):
            (tools / name).symlink_to(found)
    new.also = [tools]
    new.env.update(PATH=f"{tools}{os.pathsep}/usr/sbin{os.pathsep}/sbin")
    last, used = new.say("", "/agent-coordinator:setup")
    saved = new.dir / ".claude/settings.local.json"
    checks = []
    for title, ok in (("足りない物の名前と入れ方が、日本語でそのまま伝わる", "uv がありません" in last and "gh" in last and "https://cli.github.com/" in last and "もう一度" in last),
                      ("設定が保存され、Git の対象に入らない", saved.exists() and "coordinator" in saved.read_text(encoding="utf-8") and "settings.local.json" not in git(new.dir, "status", "--porcelain", "-uall")),
                      ("頼んでいない作業をしない", not used)):
        checks.append(bool(ok))
        print(f"{'OK' if ok else 'NG'}\t{title}", flush=True)
    return tidy(root, checks)


if __name__ == "__main__":
    sys.exit({"approve": approve, "fixes": fixes, "setup": setup}.get("".join(sys.argv[2:]), main)(sys.argv[1] if len(sys.argv) > 1 else "sonnet"))
