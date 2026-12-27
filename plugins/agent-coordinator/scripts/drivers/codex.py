"""手元の Codex のスレッド。Codex の標準の機能だけで扱う（自分の記録も、自分の worktree も持たない）。

- 立てる：`codex exec --worktree`。Codex が、自分の管理する worktree を作って、そこで動かす。worktree はブランチの無い状態で始まるので、依頼文の先頭で、ブランチ thread-<名前> を作らせる。
- 名前：`codex app-server` の thread/name/set で、Codex のスレッドに名前を付ける。名前の付いた、このリポジトリのスレッドが、コーディネーターのスレッド。
- 一覧と状態：thread/list と thread/read（最後のターンの結果）。
- 続き：`codex queue --resume`。Codex の常駐プロセスが、同じスレッドで続きを動かす。
- 片づけ：`codex archive` と、worktree の削除。
"""
import json, os, pathlib, queue, subprocess, sys, tempfile, threading, time

from . import PLUGIN, common_dir, stop

sys.path.insert(0, str(PLUGIN / "hooks"))
import role  # noqa: E402

NAME = "codex"
# 作業フォルダに書け、承認が要る操作（push など）は、Codex の自動の審査に回す
FLAGS = ["--approve-for-me", "--worktree", "--json"]
OUTPUT = "agent-coordinator-codex-"  # codex exec の出力のファイルの名前の先頭。後で消すとき、ほかのファイルと見分ける


def rpc(root, requests, seconds=20):
    """`codex app-server` を 1 回起動して、requests（(method, params) の並び）を送り、同じ順に結果を返す。答えが無いか、エラーの物は None。"""
    process = subprocess.Popen(["codex", "app-server"], cwd=str(root), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    answers, until = queue.Queue(), time.time() + seconds

    def read():
        for line in process.stdout:
            try:
                answers.put(json.loads(line))
            except ValueError:
                pass
        answers.put(None)

    def send(*messages):
        for message in messages:
            process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False) + "\n")
        process.stdin.flush()

    def collect(ids):
        found = {}
        while ids - found.keys():
            try:
                d = answers.get(timeout=max(0.0, until - time.time()))
            except queue.Empty:
                break
            if d is None:
                break
            if isinstance(d, dict) and d.get("id") in ids and ("result" in d or "error" in d):
                found[d["id"]] = (d["result"] if d["result"] is not None else {}) if "result" in d else None
        return found

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    found = {}
    try:
        send({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "agent-coordinator", "version": "0"}}})
        if collect({1}).get(1) is not None:
            send({"method": "initialized"}, *({"id": i, "method": method, "params": params} for i, (method, params) in enumerate(requests, 2)))
            found = collect(set(range(2, len(requests) + 2)))
    except OSError:
        pass
    finally:
        process.kill()
        process.wait()
        reader.join(2)
        for pipe in (process.stdin, process.stdout):
            try:
                pipe.close()
            except OSError:
                pass
    return [found.get(i) for i in range(2, len(requests) + 2)]


def address(url):
    return (url or "").strip().rstrip("/").removesuffix(".git").rstrip("/")


def mine(thread, root, origin):
    """このリポジトリのスレッドか。origin があれば origin で、無ければ作業フォルダの場所で見分ける。"""
    if origin:
        return address((thread.get("gitInfo") or {}).get("originUrl")) == origin
    return bool(thread.get("cwd")) and pathlib.Path(thread["cwd"]).is_relative_to(root)


def read(turns):
    """ターンの並びから、(状態, 最後の返事) を返す。動いている最中のターンは、別のプロセスからは interrupted に見える。"""
    if not turns:
        return "working", ""
    last = turns[-1]
    texts = [i.get("text", "") for i in last.get("items") or [] if i.get("type") == "agentMessage"]
    return {"completed": "done", "failed": "failed"}.get(last.get("status"), "working"), (texts[-1] if texts else "")


def rows(root):
    listed = rpc(root, [("thread/list", {"limit": 100, "sourceKinds": ["exec"]})])[0]
    if listed is None:
        raise ValueError("codex app-server が、スレッドの一覧を返しませんでした。サンドボックスの中で実行しているなら、サンドボックスの外での実行を求めて、同じコマンドをやり直してください。")
    r = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    origin = address(r.stdout) if r.returncode == 0 else ""
    threads = [t for t in listed.get("data") or [] if t.get("name") and t.get("id") and mine(t, root, origin)]
    details = rpc(root, [("thread/read", {"threadId": t["id"], "includeTurns": True}) for t in threads]) if threads else []
    out = []
    for t, detail in zip(threads, details):
        if detail is None:
            raise ValueError(f"codex app-server が、スレッド {t['id']} の中身を返しませんでした。")
        turns = (detail.get("thread") or {}).get("turns") or []
        state, text = read(turns)
        cwd, created = t.get("cwd"), t.get("createdAt") or 0
        out.append({"name": t["name"], "id": t["id"], "sessionId": t["id"], "state": state, "tool": NAME,
                    "startedAt": created * 1000 if created < 10 ** 11 else created,  # Codex は秒。ほかの実行環境の行（ミリ秒）と並べられるようにそろえる
                    "tree": cwd if cwd and pathlib.Path(cwd) != pathlib.Path(root) else None, "lastMessage": text, "turns": len(turns),
                    "path": t.get("path"), "model": t.get("model")})
    return out


def first_line(name):
    """依頼文の先頭。ルールの Skill のファイルの場所も渡す（プラグインが Codex に入っていなくても読める）。"""
    rules = PLUGIN / "skills" / "thread-rules" / "SKILL.md"
    return (f"作業を始める前に、プラグイン agent-coordinator の Skill「thread-rules」を読んで、そのルールに従う。Skill が見つからないときは、{rules} を読む。"
            f"この作業フォルダ（worktree）は、ブランチの無い状態（detached HEAD）で始まるので、最初に `git switch -c thread-{name}` で、ブランチ thread-{name} を作る。")


def started_id(path, process, seconds=90):
    """codex exec の出力から、スレッドの id を読む。"""
    until = time.time() + seconds
    while time.time() < until:
        for line in pathlib.Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict) and d.get("type") == "thread.started" and d.get("thread_id"):
                return d["thread_id"]
        if process.poll() is not None:
            until = min(until, time.time() + 1)  # 終わったプロセスの、書き終えた出力を、もう一度だけ読む
        time.sleep(0.5)
    return None


def discard(path):
    """読み終えた出力を消す。Windows では、codex が動いている間は、出力のファイルを消せない。残した物は、後で立てるときに消す。"""
    try:
        os.unlink(path)
    except OSError:
        pass


def discard_old(hours=24):
    """前に消せなかった出力を消す。まだ codex が使っている物は、discard がそのまま残す。"""
    for old in pathlib.Path(tempfile.gettempdir()).glob(OUTPUT + "*.jsonl"):
        try:
            if old.stat().st_mtime < time.time() - hours * 3600:
                discard(old)
        except OSError:
            pass


def start(root, name, agent, model, body):
    """スレッドを立てる。agent は使わない（Codex には、Agent の定義が無い）。"""
    model_flags = [] if model in ("", "-", "default") else ["-m", model]
    env = {**os.environ, "AGENT_COORDINATOR_ROLE": "thread", "AGENT_COORDINATOR_THREAD": name}  # hook が、スレッドの役割と名前を見分ける
    discard_old()
    fd, path = tempfile.mkstemp(prefix=f"{OUTPUT}{name}-", suffix=".jsonl")
    try:
        with os.fdopen(fd, "w") as out:
            process = subprocess.Popen(["codex", "exec", *FLAGS, *model_flags, first_line(name) + "\n\n" + body], cwd=str(root), env=env,
                                       stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as e:
        discard(path)
        return None, f"スレッド「{name}」を立てられませんでした。codex を起動できません（{e}）。"
    found = started_id(path, process)
    if not found:
        tail = pathlib.Path(path).read_text(encoding="utf-8", errors="replace")[-600:]
        stop(process.pid)
        discard(path)
        return None, f"スレッド「{name}」を立てられませんでした。codex exec が、スレッドの id を返しませんでした。\n{tail}"
    discard(path)  # 出力は、もう読まない（状態と返事は、Codex から読む）
    role.remember_thread(found)  # 続きは Codex の常駐プロセスが動かし、環境変数が無いので、id でスレッドと見分ける
    for _ in range(5):
        if rpc(root, [("thread/name/set", {"threadId": found, "name": name})])[0] is not None:
            for _ in range(30):  # 立てた直後は、一覧に出るまでに間がある。出てから返す（すぐ後の wait ・ list が見つけられるように）
                if any(r["sessionId"] == found for r in rows(root)):
                    break
                time.sleep(1)
            return found, None
        time.sleep(1)
    stop(process.pid)
    return None, f"スレッド「{name}」を立てられませんでした。Codex のスレッド {found} に、名前を付けられませんでした（スレッドは止めました）。"


def resume(root, row, body, seconds=30):
    name = row["name"]
    if row.get("state") == "working":
        return f"スレッド「{name}」は動いています。thread.py wait で止まるのを待ってから、resume で頼んでください。"
    r = subprocess.run(["codex", "queue", "--thread", row["id"], "--message", body, "--resume"], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        return f"スレッド「{name}」に続きを頼めませんでした。{(r.stdout + r.stderr).strip()}"
    # 続きのターンが始まるまで待つ（始まる前に thread.py wait を張ると、前のターンの「終わった」を読んでしまう）
    until = time.time() + seconds
    while time.time() < until:
        detail = rpc(root, [("thread/read", {"threadId": row["id"], "includeTurns": True})])[0]
        if detail is not None and len((detail.get("thread") or {}).get("turns") or []) > row.get("turns", 0):
            break
        time.sleep(1)
    return None


def follow(row):
    if row.get("state") == "working":
        return "wait", "動いているので、thread.py wait で止まるのを待ってから、resume で頼む。"
    return "resume", "止まっているので、resume で頼む（Codex は、id で会話を引き継ぐ）。"


def report(root, row):
    """スレッドの最後の返事を、報告のファイルに書いて、その場所を返す。返事が無ければ None。"""
    if not row.get("lastMessage"):
        return None
    path = common_dir(root) / "agent-coordinator" / "reports" / f"{row['name']}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(row["lastMessage"] + "\n", encoding="utf-8")
    return str(path)


def activity(row):
    return None


def usage(row):
    """スレッドが使ったトークンの累積。Codex が残す会話の記録（スレッドの path のファイル）の、最後の token_count から読む。読めなければ None。
    Codex の input_tokens は、キャッシュから読んだ分を含むので、分けて返す。"""
    try:
        lines = pathlib.Path(row["path"]).read_text(encoding="utf-8").splitlines()
    except (KeyError, TypeError, OSError, UnicodeDecodeError):
        return None
    for line in reversed(lines):
        if '"token_count"' not in line:
            continue
        try:
            total = json.loads(line)["payload"]["info"]["total_token_usage"]
            cached = total.get("cached_input_tokens") or 0
            return {"input_tokens": max((total.get("input_tokens") or 0) - cached, 0), "cache_read_tokens": cached,
                    "cache_write_tokens": total.get("cache_write_input_tokens") or 0, "output_tokens": total.get("output_tokens") or 0}
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return None


def end(root, row):
    r = subprocess.run(["codex", "archive", row["id"]], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        return f"スレッド「{row['name']}」を片づけられませんでした。{(r.stdout + r.stderr).strip()}"
    tree = row.get("tree")
    if tree and pathlib.Path(tree).exists():
        if subprocess.run(["git", "-C", tree, "status", "--porcelain"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip():
            return f"スレッド「{row['name']}」は片づけましたが、worktree {tree} は、変更が残っているので残しました。"
        r = subprocess.run(["git", "-C", str(root), "worktree", "remove", "--force", tree], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode:
            return f"スレッド「{row['name']}」は片づけましたが、worktree {tree} を消せませんでした（{(r.stdout + r.stderr).strip()}）。"
    (common_dir(root) / "agent-coordinator" / "reports" / f"{row['name']}.md").unlink(missing_ok=True)
    print(f"removed {row['id']}")
    return None
