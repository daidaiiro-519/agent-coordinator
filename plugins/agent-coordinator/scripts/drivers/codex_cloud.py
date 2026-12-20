"""Codex のクラウドのスレッド。

クラウドのスレッドは、手元の Codex のスレッドの一覧に出ないので、立てたスレッドを、リポジトリの記録（git の共通のフォルダの agent-coordinator/codex/threads.json）に持つ。
- 立てる：`codex exec --cloud` を、端末から切り離して起動する。作業はクラウドの側で進み、手元の起動したプロセスは、その出力（JSON の行）を受け取る。
- 続き：`codex exec resume --cloud <id>`。Codex は id で会話を引き継ぐ。
状態は、起動したプロセスが動いているか（working）と、出力の最後のターンの結果（done ・ failed）から決める。
"""
import json, os, pathlib, subprocess, time

from . import PLUGIN, common_dir

NAME = "codex-cloud"


def store(root):
    return common_dir(root) / "agent-coordinator" / "codex"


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
    return [e for e in out if isinstance(e, dict)]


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


def rows(root):
    return [{"name": name, "id": t["id"], "sessionId": t["id"], "state": state(root, name, t), "startedAt": t.get("startedAt", 0), "tool": NAME, "tree": None}
            for name, t in load(root).items()]


def first_line():
    """依頼文の先頭。決まりの本文そのものを渡す（クラウドの側には、利用者のプラグインが無いことがある。手元のファイルも読めない）。"""
    body = (PLUGIN / "skills" / "thread-rules" / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[-1].strip()
    return "作業を始める前に、次の「スレッドの決まり」を読んで、その決まりに従う。\n\n<スレッドの決まり>\n" + body + "\n</スレッドの決まり>"


def launch(root, name, args):
    """codex exec を、端末から切り離して起動する。出力（JSON の行）は、スレッドの出力のファイルに足す。"""
    store(root).mkdir(parents=True, exist_ok=True)
    out = open(log_path(root, name), "a", encoding="utf-8")
    env = {**os.environ, "AGENT_COORDINATOR_ROLE": "thread", "AGENT_COORDINATOR_THREAD": name}  # hook が、スレッドの役割と名前を見分ける
    return subprocess.Popen(["codex", "exec", *args], cwd=str(root), env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)


def started_id(root, name, process, seconds=90):
    until = time.time() + seconds
    while time.time() < until:
        ids = [e.get("thread_id") for e in events_of(root, name) if e.get("type") == "thread.started" and e.get("thread_id")]
        if ids:
            return ids[-1]
        if process.poll() is not None:
            return None
        time.sleep(0.5)
    return None


def start(root, name, agent, model, body):
    """スレッドを立てる。agent は使わない（Codex には、Agent の定義が無い）。"""
    model_flags = [] if model in ("", "-", "default") else ["-m", model]
    log_path(root, name).unlink(missing_ok=True)
    try:
        process = launch(root, name, ["--cloud", "--json", *model_flags, first_line() + "\n\n" + body])
    except OSError as e:
        return None, f"スレッド「{name}」を立てられませんでした。codex を起動できません（{e}）。"
    found = started_id(root, name, process)
    if not found:
        try:
            tail = log_path(root, name).read_text(encoding="utf-8", errors="replace")[-600:]
        except OSError:
            tail = ""
        return None, f"スレッド「{name}」を立てられませんでした。codex exec が、スレッドの id を返しませんでした。\n{tail}"
    threads = load(root)
    threads[name] = {"id": found, "pid": process.pid, "model": model, "startedAt": int(time.time() * 1000)}
    save(root, threads)
    return found, None


def resume(root, row, body):
    name = row["name"]
    if row.get("state") == "working":
        return f"スレッド「{name}」は動いています。thread.py wait で止まるのを待ってから、resume で頼んでください。"
    threads = load(root)
    report_path(root, name).unlink(missing_ok=True)
    threads[name]["pid"] = launch(root, name, ["--json", "resume", "--cloud", row["id"], body]).pid
    save(root, threads)
    return None


def follow(row):
    if row.get("state") == "working":
        return "wait", "動いているので、thread.py wait で止まるのを待ってから、resume で頼む。"
    return "resume", "止まっているので、resume で頼む（Codex は、id で会話を引き継ぐ）。"


def report(root, row):
    """止まったスレッドの最後の返事を、報告のファイルに書いて、その場所を返す。返事が無ければ None。"""
    if row.get("state") == "working":
        return None
    texts = [e["item"].get("text", "") for e in events_of(root, row["name"])
             if e.get("type") == "item.completed" and (e.get("item") or {}).get("type") == "agent_message"]
    if not texts or not texts[-1]:
        return None
    path = report_path(root, row["name"])
    path.write_text(texts[-1] + "\n", encoding="utf-8")
    return str(path)


def activity(row):
    return None


def usage(row):
    """クラウドのスレッドは、手元に会話の記録が無いので、ここでは返さない。"""
    return None


def end(root, row):
    """スレッドを止めて、Codex の側をしまい、記録を消す。"""
    name = row["name"]
    threads = load(root)
    t = threads.get(name)
    if t and alive(t.get("pid")):
        try:
            os.killpg(t["pid"], 15)
        except OSError:
            pass
    subprocess.run(["codex", "archive", row["id"]], capture_output=True, text=True, encoding="utf-8", errors="replace")
    threads.pop(name, None)
    save(root, threads)
    for path in (log_path(root, name), report_path(root, name)):
        path.unlink(missing_ok=True)
    print(f"removed {row['id']}")
    return None
