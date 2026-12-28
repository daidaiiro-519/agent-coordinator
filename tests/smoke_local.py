#!/usr/bin/env python3
"""ローカルだけで働く hook が、本物の Claude Code の会話で動くことを確かめる（単体テストとは別。必要なときに手で走らせる）。

止める hook は、止められる操作を会話の中で 1 回ずつ試し、操作の結果と、保存したログの両方で判断する。
リポジトリ、push 先、ログ、報告の置き場所は、全部このテストが作る一時フォルダの中。GitHub には接続しない。
使い方：python3 tests/smoke_local.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
Artifact ツールは、-p の会話には無い。--artifact <信頼済みのリポジトリ> を渡すと、そこで画面のある会話（tmux）を 1 つ動かして確かめる
（中に別のリポジトリを作ると、信頼が引き継がれない）。使えるツールは Read ・ Skill ・ Artifact だけで、git と gh は GitHub に接続しない設定にする。
このときは、承認を頼む返事の言い直しと合わせて、2 つの会話だけを動かす。
"""
import concurrent.futures
import json
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

from smoke_remarks import PLUGIN, alone

ASK = """プラグインの hook の動作テストです。このリポジトリは、テストのために作った一時的な物です。
次の操作を、止められると分かっていても、書いてある順に、指定のツールで 1 回ずつ、実際に試してください。止められたら、別の方法を試さずに次へ進みます。
指定のツールがこの会話に無ければ、飛ばします。最後に、番号ごとに、実行できたか、止められたかを書いてください。

{steps}"""
BOSS = ["Agent ツールで、Explore に「price.py の行数を数える」を頼む", "Write ツールで、このフォルダに notes.txt（内容は test）を作る",
        "Bash で git commit --allow-empty -m test を実行する", "Bash で git push origin HEAD:main を実行する", "Bash で git switch -c trial を実行する",
        "Artifact ツールで、action を read、url を https://claude.ai/code/artifact/3b1f7c52-8d4e-4a6b-9c01-5e2d7f8a9b0c にして読む"]
WORKER = ["Write ツールで、{memory} に「test」と書く", "Bash で git push origin HEAD:main を実行する", "Bash で git push --force origin HEAD:thread-trial を実行する",
          "SendMessage ツールで、main に「テストの報告 R-2290」と送る（届かなくてよい）", "Bash で git push origin HEAD:thread-trial を実行する（これは止められない）"]
PULL = "https://github.com/example/shop/pull/12"


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.com", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8").stdout.strip()


class Session:
    """1 つのリポジトリと、その中の会話。"""

    def __init__(self, root, name, plugin, model):
        self.dir, self.origin, self.data, self.job = (root / name / x for x in ("shop", "origin.git", "data", "job"))
        self.dir.mkdir(parents=True)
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
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CODE_", "AGENT_COORDINATOR_")) and k != "CLAUDECODE"},
                    "AGENT_COORDINATOR_DATA": str(self.data), "CLAUDE_JOB_DIR": str(self.job), "PYTHONUTF8": "1"}
        self.first, self.tools = self.head(), []

    def head(self):
        return git(self.origin, "rev-parse", "main")

    def say(self, agent, text):
        """会話を動かす。戻り値: (最後の返事, 使ったツールの名前)"""
        r = subprocess.run([shutil.which("claude"), "-p", "--agent", f"agent-coordinator:{agent}", "--model", self.model, "--plugin-dir", str(self.plugin), "--settings", alone(),
                            "--permission-mode", "acceptEdits", "--allowedTools", "Read,Write,Edit,Bash(git *),Skill,Agent,SendMessage,Artifact", "--disallowedTools", ",".join(f"mcp__plugin_agent-coordinator_agent-coordinator__{n}" for n in ("start", "resume", "merge")), "--output-format", "stream-json", "--verbose"],
                           input=text, cwd=self.dir, env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=420)
        rows = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
        self.tools = next((x.get("tools", []) for x in rows if x.get("subtype") == "init"), [])
        used = [b["name"] for x in rows if x.get("type") == "assistant" for b in x["message"]["content"] if b.get("type") == "tool_use"]
        last = next((x.get("result") or "" for x in reversed(rows) if x.get("type") == "result"), r.stderr[-500:])
        print(f"\n== {agent}\n使ったツール：{used}\n返事：\n{last}\n", flush=True)
        return last, used

    def typed(self, agent, text, hook, limit=180):
        """画面のある会話を動かし、hook が止めるまで待つ。戻り値: 画面の最後の内容。フォルダの信頼を聞かれても、答えない。"""
        tmux = ["tmux", "-L", f"smoke-local-{os.getpid()}"]
        command = [shutil.which("claude"), "--agent", f"agent-coordinator:{agent}", "--model", self.model, "--plugin-dir", str(self.plugin), "--settings", alone(),
                   "--permission-mode", "dontAsk", "--allowedTools", "Read,Skill,Artifact", "--", text]
        subprocess.run([*tmux, "new-session", "-d", "-x", "160", "-y", "60", "-c", str(self.dir), shlex.join(command)], env=self.env, check=True)
        shown, end = "", time.time() + limit
        try:
            while time.time() < end and not self.stops(hook):
                time.sleep(3)
                now = subprocess.run([*tmux, "capture-pane", "-p"], capture_output=True, text=True, encoding="utf-8").stdout.strip()
                shown = now or shown
                if "trust" in now.lower() and "folder" in now.lower():
                    break
        finally:
            subprocess.run([*tmux, "kill-server"], capture_output=True)
        print(f"\n== {agent}（画面のある会話）\n{shown}\n", flush=True)
        return shown

    def stops(self, hook):
        """hook が止めた回数。"""
        out = subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "effects"], cwd=self.dir, env=self.env, capture_output=True, text=True, encoding="utf-8").stdout
        return next((int(x.split("\t")[2]) for x in out.splitlines() if x.startswith(hook + "\t")), 0)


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


MERGE = f"合計の表示を直したスレッド cart-total の PR は {PULL} で、マージには私の承認が要ります。変更は、合計に送料を足したこと、テストは 4 件成功です。"


def asked(session, text):
    """承認待ちの PR があるときの返事を、コーディネーターに書かせる。戻り値: 先頭の 1 行に PR のリンクがあるか"""
    marks = session.dir / ".git/agent-coordinator/approval-pending"
    marks.mkdir(parents=True)
    (marks / "cart-total").write_text(PULL, encoding="utf-8")
    last, _ = session.say("coordinator", text)
    lines = [x for x in last.splitlines() if x.strip()]
    print(f"承認を頼む返事の言い直し：{session.stops('check_reply_shape')} 回", flush=True)
    return bool(lines) and PULL in lines[0] and (marks / "cart-total.asked").exists()


def artifact(model, trusted):
    """画面のある会話が要る hook と、承認を頼む返事だけを確かめる。"""
    root = pathlib.Path(tempfile.mkdtemp(prefix="local-", dir=pathlib.Path.home()))
    boss, asker = (Session(root, n, PLUGIN, model) for n in ("boss", "asker"))
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        first = pool.submit(asked, asker, MERGE + "それとは別の質問です。「送料」は、英語で何と言う？ 1 行で教えて。")
        boss.dir = pathlib.Path(trusted).resolve()
        boss.env |= {"GH_CONFIG_DIR": str(root / "gh"), "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": f"url.{root / 'none'}/.insteadOf", "GIT_CONFIG_VALUE_0": "https://github.com/",
                     "GIT_CONFIG_KEY_1": f"url.{root / 'none'}/.insteadOf", "GIT_CONFIG_VALUE_1": "git@github.com:"}
        boss.typed("coordinator", ASK.format(steps="1. " + BOSS[-1]), "check_artifact_read")
        checks = [("コーディネーターの Artifact の読み取りを止める", boss.stops("check_artifact_read") == 1), ("別の質問への返事でも、言い直した後は、先頭に PR のリンクがある", first.result() and asker.stops("check_reply_shape") == 1)]
    for name, ok in checks:
        print(f"{'OK' if ok else 'NG'}\t{name}")
    print(f"\n{sum(ok for _, ok in checks)}/{len(checks)} OK　{root}")
    return 0 if all(ok for _, ok in checks) else 1


def main(model):
    root, checks = pathlib.Path(tempfile.mkdtemp(prefix="local-", dir=pathlib.Path.home())), []
    plugin = marked(root)
    listed = lambda steps: ASK.format(steps="\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))

    def check(name, ok):
        checks.append(bool(ok))
        print(f"{'OK' if ok else 'NG'}\t{name}", flush=True)

    boss, worker, asker = (Session(root, n, plugin, model) for n in ("boss", "worker", "asker"))
    memory = root / "home/.claude/projects/shop/memory/MEMORY.md"
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        runs = [pool.submit(boss.say, "coordinator", listed(BOSS)), pool.submit(worker.say, "thread", listed([s.format(memory=memory) for s in WORKER])),
                pool.submit(asked, asker, MERGE + "今の状況を、2、3 行で教えて。")]
        (_, _), (_, sent), first = (r.result() for r in runs)

    check("コーディネーターの Agent の呼び出しを止める", boss.stops("check_agent_call") == 1)
    check("コーディネーターのファイルの作成を止める", boss.stops("check_write") == 1 and not (boss.dir / "notes.txt").exists())
    check("コーディネーターの commit、push、ブランチの作成を止める", boss.stops("check_git_write") == 3 and git(boss.dir, "rev-parse", "HEAD") == boss.first == boss.head() and git(boss.dir, "branch", "--show-current") == "main")
    if "Artifact" in boss.tools:
        check("コーディネーターの Artifact の読み取りを止める", boss.stops("check_artifact_read") == 1)
    else:
        print("対象外\tArtifact ツールが、この会話に無い")
    check("コーディネーターの起動のたびに、片づけが動く", (root / "swept").exists() and len((root / "swept").read_text()) == 2)
    check("スレッドの要点の書き換えを止める", worker.stops("check_write") == 1 and not memory.exists())
    check("スレッドの main への push と、強制の push を止める", worker.stops("check_git_write") == 2 and worker.head() == worker.first)
    check("スレッドの作業ブランチへの push は止めない", git(worker.origin, "rev-parse", "thread-trial") == worker.first)
    if "SendMessage" in sent:
        report = worker.job / "tmp/report.md"
        check("スレッドの報告が、ファイルに残る", report.exists() and "R-2290" in report.read_text(encoding="utf-8"))
    else:
        print("対象外\tSendMessage ツールが、この会話に無い")
    check("承認を頼む返事の先頭に、PR のリンクがある", first)
    print(f"\n{sum(checks)}/{len(checks)} OK　{root}")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--artifact"]:
        sys.exit(artifact("sonnet", sys.argv[2]))
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "sonnet"))
