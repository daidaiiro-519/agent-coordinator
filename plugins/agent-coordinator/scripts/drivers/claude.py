"""Claude Code のスレッド（背景のセッション）。

立てるとき：
- --worktree <名前>：スレッドは起動したときから .claude/worktrees/<名前>（ブランチ worktree-<名前>）で動き、元の作業コピーへの書き込みと git の操作を拒まれる。
- --settings の permissions：TaskCreate を使えなくする（スレッドの作業の一覧は、スレッドの中だけの物で、共有しない）。
- --settings の env：スレッドは常駐プロセスから環境変数を受け継ぐので env -u では外せない。CLAUDE_CODE_TASK_LIST_ID を空にして、スレッドの to-do を共有の一覧に入れない。AGENT_COORDINATOR_ROLE=thread で、Agent を選んだスレッドにも選ばないスレッドにも、フックが thread-rules の本文を入れる（依頼文の最後に、Skill では呼ばないよう書く。呼ぶと本文が 2 回入るため。permissions で止めると、スレッドがルールの操作も控えて止まる。実機で確かめた）。
再開するとき：フラグを付けずに sessionId で --resume する（フラグを付けると、設定を持たないコピーが元の作業コピーで始まる）。名前では再開しない（名前の --resume は必ずコピーを作る）。
"""
import datetime, json, pathlib, re, subprocess, time

NAME = "claude"


LAST_LINE = "\n\nスレッドのルールの本文は、会話の始めに入っています。Skill「thread-rules」は呼ばずに、その本文に従ってください。"


def settings(name):
    """スレッドの設定。AGENT_COORDINATOR_THREAD で、記録の行にスレッドの名前が付く。"""
    return json.dumps({"env": {"CLAUDE_CODE_TASK_LIST_ID": "", "AGENT_COORDINATOR_ROLE": "thread", "AGENT_COORDINATOR_THREAD": name}, "permissions": {"deny": ["TaskCreate"]}})


def rows(root):
    """このリポジトリの背景のセッション。claude が無いか失敗したときは、例外を出す（thread.py が、使っている実行環境かで扱いを決める）。"""
    out = subprocess.run(["claude", "agents", "--json", "--all"], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True).stdout
    found = []
    for r in json.loads(out):
        if not (r.get("cwd") and pathlib.Path(r["cwd"]).is_relative_to(root)):
            continue
        tree = pathlib.Path(root) / ".claude" / "worktrees" / str(r.get("name") or "")
        found.append({**r, "tool": NAME, "tree": str(tree) if r.get("name") and tree.exists() else None})
    return found


def agent_tools(root, agent):
    """Agent の定義ファイル（リポジトリか利用者の .claude/agents/<名前>.md）の frontmatter から、(tools, disallowedTools) を返す。見つからなければ None。"""
    if ":" in agent:
        return None
    for base in (pathlib.Path(root), pathlib.Path.home()):
        path = base / ".claude" / "agents" / f"{agent}.md"
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if not text.startswith("---"):
            return None, []
        out, key = {}, None
        for line in text.split("---", 2)[1].splitlines():
            m = re.match(r"^(tools|disallowedTools)\s*:\s*(.*)$", line)
            if m:
                key = m.group(1)
                out[key] = [x.strip().strip("\"'") for x in m.group(2).strip("[]").split(",") if x.strip()]
            elif key and re.match(r"^\s+-\s+", line):
                out[key].append(line.split("-", 1)[1].strip().strip("\"'"))
            elif line.strip() and not line.startswith(" "):
                key = None
        return out.get("tools"), out.get("disallowedTools") or []
    return None


def missing_tools(root, agent):
    """スレッドに要るツール（Skill と SendMessage）のうち、その Agent が使えない物。定義が見つからなければ空。"""
    found = agent_tools(root, agent)
    if not found:
        return []
    tools, denied = found
    base = lambda names: {n.split("(")[0] for n in names}
    return [n for n in ("Skill", "SendMessage") if n in base(denied) or (tools is not None and n not in base(tools))]


def start(root, name, agent, model, body):
    lack = missing_tools(root, agent)
    if lack:
        return None, (f"Agent「{agent}」は、{' と '.join(lack)} を使えないので、スレッドにできません（作業に合う Skill を使うことと、返信に要る）。"
                      f"Agent を選ばずに start し、依頼文に「{agent} をサブエージェントとして使う」と書いてください。")
    cmd = ["claude", "--bg", *([] if agent == "default" else ["--agent", agent]), "-n", name, "--worktree", name, *([] if model == "default" else ["--model", model]),
           "--settings", settings(name), ("\n" + body if body.startswith("-") else body) + LAST_LINE]
    r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        return None, r.stdout + r.stderr
    for _ in range(30):
        found = sorted((x for x in rows(root) if x.get("name") == name and x.get("sessionId")), key=lambda x: x.get("startedAt", 0))
        if found:
            return found[-1]["sessionId"], None
        time.sleep(1)
    return None, f"スレッド「{name}」が claude agents に出ません。`claude agents --json` で確かめてください。\n{r.stdout}"


def resume(root, row, body):
    name = row["name"]
    if row.get("pid"):
        return f"スレッド「{name}」は動いています。SendMessage でスレッドの名前あてに頼み、thread.py wait を Monitor で張ってください。"
    r = subprocess.run(["claude", "--bg", "--resume", row["sessionId"], "\n" + body if body.startswith("-") else body], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(r.stdout + r.stderr)
    m = re.search(r"started a copy as ([0-9a-f]+)", r.stdout + r.stderr)
    if m:
        for cmd in (["claude", "stop", m.group(1)], ["claude", "rm", m.group(1)]):
            subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        return f"スレッド「{name}」は動いていたので、コピー {m.group(1)} ができました。コピーを止めて消しました。SendMessage でスレッドの名前あてに頼み、thread.py wait を Monitor で張ってください。"
    return None


def report(root, row):
    path = pathlib.Path.home() / ".claude" / "jobs" / str(row.get("id")) / "tmp" / "report.md"
    return str(path) if path.exists() else None


def transcript(session_id):
    for path in (pathlib.Path.home() / ".claude" / "projects").glob(f"*/{session_id}.jsonl"):
        return path
    return None


def session_activity(session_id):
    """会話の記録の終わりから、最後の動きの時刻（UTC の epoch 秒）・文脈の大きさ・キャッシュの有効時間（秒）を返す。読めなければ None。"""
    path = transcript(session_id)
    if not path:
        return None
    size = path.stat().st_size
    with open(path, "rb") as f:
        f.seek(max(0, size - 400000))
        lines = f.read().decode("utf-8", "replace").splitlines()
    last = ttl = None
    for line in reversed(lines):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        u = (d.get("message") or {}).get("usage")
        if d.get("type") != "assistant" or not u:
            continue
        if last is None:
            ts = datetime.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
            ctx = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
            last = (ts, ctx)
        c = u.get("cache_creation") or {}
        if ttl is None and c.get("ephemeral_1h_input_tokens"):
            ttl = 3600
        elif ttl is None and c.get("ephemeral_5m_input_tokens"):
            ttl = 300
        if last and ttl:
            break
    if not last:
        return None
    return last[0], last[1], ttl or 300


def activity(row):
    return session_activity(row["sessionId"]) if row.get("sessionId") else None


def follow(row):
    a = activity(row)
    age = time.time() - a[0] if a else None
    if a and age < a[2]:
        if row.get("pid"):
            return "send", f"キャッシュが有効（経過 {int(age // 60)}分）で動いているので、SendMessage で頼む。"
        return "resume", f"キャッシュが有効（経過 {int(age // 60)}分）で止まっているので、resume で頼む。"
    fresh = "別の名前で新しいスレッドを start し、前のスレッドの PR と報告の場所を依頼文に書く。"
    if a is None:
        return "new", f"会話の記録が読めないので、{fresh}"
    way = "SendMessage" if row.get("pid") else "resume"
    return "new", f"キャッシュが切れている（経過 {int(age // 60)}分、会話 {a[1]:,} トークン）。途中の作業か、前の変更、指摘、判断を使う作業で会話が 20 万トークン以下なら、同じスレッドに {way} で頼む。ほかは、{fresh}"


def service_running():
    r = subprocess.run(["claude", "daemon", "status"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return not (r.stdout + r.stderr).lstrip().startswith("not running")


def start_service(wait_seconds=15):
    """バックグラウンドのサービスが止まっていたら、起動する（起動したら True）。

    スレッドが 1 時間ほどで止まると、サービスも終わる。サービスが無いと、claude stop と claude rm が失敗する。
    """
    if service_running():
        return False
    subprocess.Popen(["claude", "daemon", "run"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    until = time.time() + wait_seconds
    while time.time() < until and not service_running():
        time.sleep(0.5)
    return True


def usage(row):
    """Claude Code のトークンは、hook（record_event.py）が記録するので、ここでは返さない。"""
    return None


def end(root, row):
    started = start_service()
    subprocess.run(["claude", "stop", row["id"]], capture_output=True, text=True, encoding="utf-8", errors="replace")  # 止まっているスレッドでは失敗する。消せたかは claude rm の結果で見る
    r = subprocess.run(["claude", "rm", row["id"]], capture_output=True, text=True, encoding="utf-8", errors="replace")
    print((r.stdout + r.stderr).strip())
    if started:
        subprocess.run(["claude", "daemon", "stop", "--any", "--keep-workers"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        return f"スレッド「{row['name']}」を片づけられませんでした。`claude agents --json --all` で id を確かめ、`claude stop <id>` と `claude rm <id>` を実行してください。"
    return None
