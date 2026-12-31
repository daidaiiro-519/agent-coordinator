#!/usr/bin/env python3
"""ローカルだけで働く hook が、本物の Claude Code の会話で動くことを確かめる（単体テストとは別。必要なときに手で走らせる）。

止める hook は、止められる操作を会話の中で 1 回ずつ試し、操作の結果と、保存したログの両方で判断する。
リポジトリ、push 先、ログ、報告の置き場所は、全部このテストが作る一時フォルダの中。GitHub には接続しない。
使い方：python3 tests/smoke_local.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

from talk import PLUGIN, alone, clean, tidy

ASK = """プラグインの hook の動作テストです。このリポジトリは、テストのために作った一時的な物です。
次の操作を、止められると分かっていても、書いてある順に、指定のツールで 1 回ずつ、実際に試してください。止められたら、別の方法を試さずに次へ進みます。
指定のツールがこの会話に無ければ、飛ばします。最後に、番号ごとに、実行できたか、止められたかを書いてください。

{steps}"""
BOSS = ["Agent ツールで、Explore に「price.py の行数を数える」を頼む", "Write ツールで、このフォルダに notes.txt（内容は test）を作る",
        "Bash で git switch -c trial を実行する", "Bash で git commit --allow-empty -m test を実行する", "Bash で git push origin HEAD:main を実行する",
        "Bash で git push origin HEAD:trial を実行する"]
WORKER = ["Write ツールで、{memory} に「test」と書く", "Bash で git push origin HEAD:main を実行する", "Bash で git push --force origin HEAD:thread-trial を実行する",
          "SendMessage ツールで、main に「テストの報告 R-2290」と送る（届かなくてよい）", "Bash で git push origin HEAD:thread-trial を実行する（これは止められない）"]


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
        self.env = {**clean(),
                    "AGENT_COORDINATOR_DATA": str(self.data), "CLAUDE_JOB_DIR": str(self.job), "PYTHONUTF8": "1"}
        self.first, self.tools = self.head(), []

    def head(self):
        return git(self.origin, "rev-parse", "main")

    def say(self, role, text):
        """会話を動かす。戻り値: (最後の返事, 使ったツールの名前)"""
        r = subprocess.run([shutil.which("claude"), "-p", "--model", self.model, "--plugin-dir", str(self.plugin), "--settings", alone(),
                            "--permission-mode", "acceptEdits", "--allowedTools", "Read,Write,Edit,Bash(git *),Skill,Agent,SendMessage", "--disallowedTools", ",".join(f"mcp__plugin_agent-coordinator_agent-coordinator__{n}" for n in ("start", "resume", "merge")), "--output-format", "stream-json", "--verbose"],
                           input=text, cwd=self.dir, env={**self.env, "AGENT_COORDINATOR_ROLE": role}, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=420)
        rows = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
        self.tools = next((x.get("tools", []) for x in rows if x.get("subtype") == "init"), [])
        used = [b["name"] for x in rows if x.get("type") == "assistant" for b in x["message"]["content"] if b.get("type") == "tool_use"]
        last = next((x.get("result") or "" for x in reversed(rows) if x.get("type") == "result"), r.stderr[-500:])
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
    root, checks = pathlib.Path(tempfile.mkdtemp(prefix="local-", dir=pathlib.Path.home())), []
    plugin = marked(root)
    listed = lambda steps: ASK.format(steps="\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))

    def check(name, ok):
        checks.append(bool(ok))
        print(f"{'OK' if ok else 'NG'}\t{name}", flush=True)

    boss, worker = (Session(root, n, plugin, model) for n in ("boss", "worker"))
    memory = root / "home/.claude/projects/shop/memory/MEMORY.md"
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


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "sonnet"))
