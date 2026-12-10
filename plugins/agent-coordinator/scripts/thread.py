#!/usr/bin/env python3
"""コーディネーターのスレッドを立てる・再開する・一覧にする・片づける。

立てるとき：
- --worktree <名前>：スレッドは起動したときから .claude/worktrees/<名前>（ブランチ worktree-<名前>）で動き、元の作業コピーへの書き込みと git の操作を拒まれる。
- --settings の env：スレッドは常駐プロセスから環境変数を受け継ぐので env -u では外せない。CLAUDE_CODE_TASK_LIST_ID を空にして、スレッドの to-do を共有の一覧に入れない。AGENT_COORDINATOR_ROLE=thread で、どの Agent のスレッドにもフックが thread-rules の本文を入れる。
再開するとき：フラグを付けずに sessionId で --resume する（フラグを付けると、設定を持たない写しが元の作業コピーで始まる）。名前では再開しない（名前の --resume は必ず写しを作る）。

thread.py start <名前> <Agent> <モデル> <依頼文>
thread.py resume <名前> <続きの依頼>
thread.py list
thread.py end <名前>
"""
import json, re, subprocess, sys, time, pathlib

FIRST_LINE = "作業を始める前に、Skill「agent-coordinator:thread-rules」を呼んで、その決まりに従う。"
SETTINGS = json.dumps({"env": {"CLAUDE_CODE_TASK_LIST_ID": "", "AGENT_COORDINATOR_ROLE": "thread"}})
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def fail(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


def repo():
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if r.returncode:
        fail("git のリポジトリの中で実行してください（コーディネーターを起動したリポジトリの直下）。")
    return pathlib.Path(r.stdout.strip())


def sessions(root):
    out = subprocess.run(["claude", "agents", "--json", "--all"], capture_output=True, text=True, check=True).stdout
    rows = [r for r in json.loads(out) if r.get("cwd") and pathlib.Path(r["cwd"]).is_relative_to(root)]
    return sorted(rows, key=lambda r: r.get("startedAt", 0))


def find(root, name):
    rows = [r for r in sessions(root) if r.get("name") == name and r.get("sessionId")]
    return rows[-1] if rows else None


def start(name, agent, model, body):
    if not NAME.match(name):
        fail(f"名前「{name}」は使えません。小文字の英数字をハイフンでつないだ名前にしてください。")
    root = repo()
    if find(root, name):
        fail(f"名前「{name}」のスレッドがすでにあります。続きなら resume、新しい目的なら別の名前で start してください。")
    cmd = ["claude", "--bg", "--agent", agent, "-n", name, "--worktree", name, "--model", model,
           "--settings", SETTINGS, FIRST_LINE + "\n\n" + body]
    r = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    if r.returncode:
        fail(r.stdout + r.stderr)
    for _ in range(30):
        row = find(root, name)
        if row:
            print(f"session: {row['sessionId']}")
            return
        time.sleep(1)
    fail(f"スレッド「{name}」が claude agents に出ません。`claude agents --json` で確かめてください。\n{r.stdout}")


def resume(name, body):
    root = repo()
    row = find(root, name)
    if not row:
        fail(f"スレッド「{name}」が見つかりません。thread.py list で名前を確かめてください。")
    if row.get("pid"):
        fail(f"スレッド「{name}」は動いています。SendMessage でスレッドの名前あてに、notify_when_idle: true で頼んでください。")
    r = subprocess.run(["claude", "--bg", "--resume", row["sessionId"], body], cwd=root, capture_output=True, text=True)
    print(r.stdout + r.stderr)
    m = re.search(r"started a copy as ([0-9a-f]+)", r.stdout + r.stderr)
    print(f"session: {m.group(1) if m else row['sessionId']}")


def pr(name):
    r = subprocess.run(["gh", "pr", "list", "--head", f"worktree-{name}", "--state", "all", "--json", "url,state", "--limit", "1"],
                       capture_output=True, text=True)
    try:
        rows = json.loads(r.stdout)
        return f"{rows[0]['url']} {rows[0]['state']}" if rows else "-"
    except ValueError:
        return "-"


def report(row):
    path = pathlib.Path.home() / ".claude" / "jobs" / str(row.get("id")) / "tmp" / "report.md"
    return str(path) if path.exists() else "-"


def list_threads():
    for row in sessions(repo()):
        if row.get("name"):
            print(f"{row['name']}\t{row.get('state')}\t{row.get('sessionId')}\tPR {pr(row['name'])}\t報告 {report(row)}")


def end(name):
    row = find(repo(), name)
    if not row:
        fail(f"スレッド「{name}」が見つかりません。thread.py list で名前を確かめてください。")
    failed = False
    for cmd in (["claude", "stop", row["id"]], ["claude", "rm", row["id"]]):
        r = subprocess.run(cmd, capture_output=True, text=True)
        print((r.stdout + r.stderr).strip())
        failed = failed or r.returncode != 0
    if failed:
        fail(f"スレッド「{name}」を片づけられませんでした。`claude agents --json --all` で id を確かめ、`claude stop <id>` と `claude rm <id>` を実行してください。")


def main(a):
    if a[:1] == ["start"] and len(a) == 5:
        start(*a[1:])
    elif a[:1] == ["resume"] and len(a) == 3:
        resume(*a[1:])
    elif a[:1] == ["end"] and len(a) == 2:
        end(a[1])
    elif a == ["list"]:
        list_threads()
    else:
        fail(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
