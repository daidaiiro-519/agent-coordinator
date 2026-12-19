"""Codex のスレッド（手元とクラウド）。thread.py が、スレッドの置き場所が Codex のときに使う。

Codex には、スレッドの一覧と状態を返すコマンドが無いので、立てたスレッドを、リポジトリの記録（git の共通ディレクトリの agent-coordinator/codex/threads.json）に持つ。
- 手元：`.claude/worktrees/<名前>`（ブランチ worktree-<名前>）を作り、`codex exec -C <そこ>` を、端末から切り離して起動する。
- クラウド：`codex exec --cloud` を起動する。作業はクラウドの側で進み、手元の起動したプロセスは、その出力を受け取る。
- 続き：`codex exec resume <id>`（クラウドは --cloud を付ける）。Codex は id で会話を引き継ぐ。
状態は、起動したプロセスが動いているか（working）と、出力（JSON の行）の最後のターンの結果（done ・ failed）から決める。
"""
import json, os, pathlib, subprocess, time

LOCAL, CLOUD = "codex", "codex-cloud"
TOOLS = (LOCAL, CLOUD)
# 手元のスレッドは、作業フォルダに書け、承認が要る操作（push など）は、Codex の自動の審査に回す
LOCAL_FLAGS = ["--approve-for-me"]


def store(root):
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True)
    base = pathlib.Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else pathlib.Path(root) / ".git"
    return base / "agent-coordinator" / "codex"


def load(root):
    try:
        return json.loads((store(root) / "threads.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(root, threads):
    folder = store(root)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "threads.json").write_text(json.dumps(threads, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def log_path(root, name):
    return store(root) / f"{name}.jsonl"


def report_path(root, name):
    return store(root) / f"{name}.report.md"


def events_of(root, name):
    try:
        lines = log_path(root, name).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # 終わって、まだ回収されていないプロセスは、動いていない
        return pathlib.Path(f"/proc/{pid}/stat").read_text().split(") ")[-1][:1] != "Z"
    except OSError:
        return True


def state(root, name, thread):
    if alive(thread.get("pid")):
        return "working"
    last = [e.get("type") for e in events_of(root, name) if e.get("type") in ("turn.completed", "turn.failed", "error")]
    return "done" if last[-1:] == ["turn.completed"] else "failed"


def last_message(root, name):
    texts = [e["item"].get("text", "") for e in events_of(root, name)
             if e.get("type") == "item.completed" and (e.get("item") or {}).get("type") == "agent_message"]
    return texts[-1] if texts else ""


def write_report(root, name):
    """スレッドの最後の返事を、報告のファイルに書く。返事が無ければ、書かない。"""
    text = last_message(root, name)
    if text:
        report_path(root, name).write_text(text + "\n", encoding="utf-8")


def rows(root):
    """thread.py が claude agents の行と同じ形で扱える行。"""
    out = []
    for name, t in load(root).items():
        st = state(root, name, t)
        if st != "working":
            write_report(root, name)
        out.append({"name": name, "id": t["id"], "sessionId": t["id"], "state": st, "pid": t.get("pid") if st == "working" else None,
                    "cwd": str(root), "startedAt": t.get("startedAt", 0), "tool": t["tool"]})
    return out


def launch(root, name, args, cwd):
    """codex exec を、端末から切り離して起動する。出力（JSON の行）は、スレッドの出力のファイルに足す。"""
    store(root).mkdir(parents=True, exist_ok=True)
    out = open(log_path(root, name), "a", encoding="utf-8")
    env = {**os.environ, "AGENT_COORDINATOR_ROLE": "thread", "AGENT_COORDINATOR_THREAD": name}  # hook が、スレッドの役割と名前を見分ける
    return subprocess.Popen(["codex", "exec", *args], cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)


def thread_id(root, name, process, seconds=90):
    until = time.time() + seconds
    while time.time() < until:
        ids = [e.get("thread_id") for e in events_of(root, name) if e.get("type") == "thread.started" and e.get("thread_id")]
        if ids:
            return ids[-1]
        if process.poll() is not None:
            return None
        time.sleep(0.5)
    return None


def tree(root, name):
    return pathlib.Path(root) / ".claude" / "worktrees" / name


def start(root, name, tool, model, text):
    """スレッドを立てて id を返す。立てられなければ、(None, 理由) を返す。"""
    model_flags = [] if model in ("", "-", "default") else ["-m", model]
    if tool == CLOUD:
        args, cwd = ["--cloud", "--json", *model_flags, text], root
    else:
        cwd = tree(root, name)
        if not cwd.exists():
            r = subprocess.run(["git", "-C", str(root), "worktree", "add", str(cwd), "-b", f"worktree-{name}"], capture_output=True, text=True)
            if r.returncode:
                return None, (r.stdout + r.stderr).strip()
        args = [*LOCAL_FLAGS, "--json", *model_flags, text]
    log_path(root, name).unlink(missing_ok=True)
    process = launch(root, name, args, cwd)
    found = thread_id(root, name, process)
    if not found:
        try:
            tail = log_path(root, name).read_text(encoding="utf-8", errors="replace")[-600:]
        except OSError:
            tail = ""
        return None, f"codex exec が、スレッドの id を返しませんでした。\n{tail}"
    threads = load(root)
    threads[name] = {"id": found, "tool": tool, "pid": process.pid, "model": model, "startedAt": int(time.time() * 1000)}
    save(root, threads)
    return found, ""


def resume(root, name, text):
    threads = load(root)
    t = threads[name]
    if t["tool"] == CLOUD:
        args, cwd = ["--json", "resume", "--cloud", t["id"], text], root
    else:
        args, cwd = [*LOCAL_FLAGS, "--json", "resume", t["id"], text], (tree(root, name) if tree(root, name).exists() else root)
    report_path(root, name).unlink(missing_ok=True)
    process = launch(root, name, args, cwd)
    t["pid"] = process.pid
    save(root, threads)


def end(root, name):
    """スレッドを止めて、記録と worktree を消す。消せなかった物があれば、その理由を返す。"""
    threads = load(root)
    t = threads.get(name)
    if not t:
        return ""
    if alive(t.get("pid")):
        try:
            os.killpg(t["pid"], 15)
        except OSError:
            pass
    problems = []
    folder = tree(root, name)
    if t["tool"] == LOCAL and folder.exists():
        r = subprocess.run(["git", "-C", str(root), "worktree", "remove", str(folder)], capture_output=True, text=True)
        if r.returncode:
            problems.append(f"worktree {folder} を消せませんでした（{(r.stdout + r.stderr).strip()}）")
    if not problems:
        subprocess.run(["codex", "archive", t["id"]], capture_output=True, text=True)
        del threads[name]
        save(root, threads)
        for path in (log_path(root, name), report_path(root, name)):
            path.unlink(missing_ok=True)
    return "\n".join(problems)
