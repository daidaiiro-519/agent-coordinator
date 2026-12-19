#!/usr/bin/env python3
"""コーディネーターのスレッドを立てる・再開する・一覧にする・片づける。

立てるとき：
- --worktree <名前>：スレッドは起動したときから .claude/worktrees/<名前>（ブランチ worktree-<名前>）で動き、元の作業コピーへの書き込みと git の操作を拒まれる。
- --settings の permissions：TaskCreate を使えなくする（スレッドの作業の一覧は、スレッドの中だけの物で、共有しない）。
- --settings の env：スレッドは常駐プロセスから環境変数を受け継ぐので env -u では外せない。CLAUDE_CODE_TASK_LIST_ID を空にして、スレッドの to-do を共有の一覧に入れない。AGENT_COORDINATOR_ROLE=thread で、どの Agent のスレッドにもフックが thread-rules の本文を入れる。
Codex のスレッド：環境変数 AGENT_COORDINATOR_TOOL が codex（手元）か codex-cloud（クラウド）のとき、または Codex の中で呼ばれたとき、スレッドを Codex のスレッドとして立てる（codex_threads.py）。<Agent> は使わない（- を渡す）。<モデル> は Codex のモデルの名前か default。
再開するとき：フラグを付けずに sessionId で --resume する（フラグを付けると、設定を持たない写しが元の作業コピーで始まる）。名前では再開しない（名前の --resume は必ず写しを作る）。

thread.py help    コマンドと引数の一覧を出す
thread.py start <名前> <Agent> <モデル> <依頼文>
thread.py resume <名前> <続きの依頼>
thread.py follow <名前>    続きの頼み方を 1 行で出す（先頭の語、タブ、理由）。語は start（その名前のスレッドが無い）・wait（Codex のスレッドが動いている。止まるのを待つ）・send（キャッシュが有効で動いている）・resume（キャッシュが有効で止まっている）・new（キャッシュが無い。別の名前で新しく start し、前のスレッドの PR と報告の場所を依頼文に書く）。
thread.py list    名前・状態・sessionId・PR・報告のファイル・最後の動きからの経過・文脈の大きさ・キャッシュが生きているか
thread.py wait <名前>    スレッドの状態が working でなくなるまで 5 秒おきに見て、変わったら「<名前> <状態>」を 1 行出して終わる（claude agents を見るだけで、モデルは呼ばない）。
    状態は done（終わった）・blocked（承認などで止まった）・stopped・failed など。claude agents に出なくなったときは「<名前> 見つからない」。
    立てた直後に Monitor（timeout_ms は 1800000）で張る。Monitor が時間で切れて、出力が無かったときは、張り直す。スレッドに次の作業を頼んだ後も、張り直す。
thread.py end <名前>
thread.py accept <名前> <指摘>    利用者の指摘を受け入れの一覧に足し、一覧の全部を出す
thread.py accept <名前> --done <番号>    その番号の指摘を確かめ済みにし、一覧の全部を出す
thread.py merge <名前> [--approved]    承認 ・ 食い違い ・ チェックを確かめてマージし、git pull --ff-only をする
thread.py events [件数]    このリポジトリの記録（events.db）の新しい順の件数（既定 30）を、古い順に表示する
thread.py cost    このリポジトリのスレッドごとの実績（トークン ・ 費用の目安 ・ PR ・ 受け入れの指摘）と、初回の文脈の書き込みの割合と、終わった直後に別のスレッドを始めた組を出す
thread.py sweep    PR が MERGED か CLOSED のスレッドを片づける（変更の残る worktree は残して知らせる）
"""
import json, os, re, subprocess, sys, time, pathlib, datetime

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import events
import codex_threads
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hooks"))
import role

FIRST_LINE = "作業を始める前に、Skill「agent-coordinator:thread-rules」を呼んで、その決まりに従う。"
def settings(name):
    """スレッドの設定。AGENT_COORDINATOR_THREAD で、記録の行にスレッドの名前が付く。"""
    return json.dumps({"env": {"CLAUDE_CODE_TASK_LIST_ID": "", "AGENT_COORDINATOR_ROLE": "thread", "AGENT_COORDINATOR_THREAD": name}, "permissions": {"deny": ["TaskCreate"]}})
PLUGIN = pathlib.Path(__file__).resolve().parent.parent


def tool():
    """スレッドの置き場所。環境変数 AGENT_COORDINATOR_TOOL（claude ・ codex ・ codex-cloud）で決める。無ければ、Codex の中で呼ばれたら codex、それ以外は claude。"""
    chosen = os.environ.get("AGENT_COORDINATOR_TOOL", "")
    if chosen in ("claude", *codex_threads.TOOLS):
        return chosen
    return codex_threads.LOCAL if os.environ.get("CODEX_THREAD_ID") else "claude"


def codex_first_line(where):
    """Codex のスレッドの依頼文の先頭。

    手元では、決まりの Skill のファイルの場所も渡す（プラグインが Codex に入っていなくても読める）。
    クラウドでは、決まりの本文そのものを渡す（クラウドの側には、利用者のプラグインが無いことがある。手元のファイルも読めない）。
    """
    rules = PLUGIN / "skills" / "thread-rules" / "SKILL.md"
    if where == codex_threads.CLOUD:
        body = rules.read_text(encoding="utf-8").split("---\n", 2)[-1].strip()
        return "作業を始める前に、次の「スレッドの決まり」を読んで、その決まりに従う。\n\n<スレッドの決まり>\n" + body + "\n</スレッドの決まり>"
    return f"作業を始める前に、プラグイン agent-coordinator の Skill「thread-rules」を読んで、その決まりに従う。Skill が見つからないときは、{rules} を読む。"


NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def usage():
    """コマンドと引数の一覧（この文書の、コマンドの行から後ろ）。"""
    return __doc__[__doc__.index("thread.py help"):].strip()


def fail(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


def repo():
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if r.returncode:
        fail("git のリポジトリの中で実行してください（コーディネーターを起動したリポジトリの直下）。")
    return pathlib.Path(r.stdout.strip())


def log(root, kind, thread, summary, **extra):
    """スレッドの操作を記録する。記録の失敗は、操作を止めない。"""
    try:
        events.record(events.db_path(), repo=events.repo_root(root), kind=kind, thread=thread, role="coordinator", summary=summary, **extra)
    except Exception:
        pass


def show_cost():
    rep = events.cost_report(events.db_path(), events.repo_root(repo()))
    if not rep["threads"]:
        print("記録がありません（スレッドの停止の記録が、まだ無い）。")
        return
    print("スレッド\tモデル\tセッション\tマージ\t受け入れの指摘\t入力\t読み\t書き\t出力\t費用の目安(k)\t初回の書き(k)\t期限切れの書き直し(回)\t期限切れの書き(k)")
    for t in rep["threads"]:
        i, r, w, o = t["tokens"]
        print(f"{t['name']}\t{t['model'] or '-'}\t{t['sessions']}\t{t['prs']}\t{t['accepts']}\t{i}\t{r}\t{w}\t{o}\t{t['cost'] / 1000:.0f}\t{'-' if t['first_write'] is None else format(t['first_write'] / 1000, '.0f')}\t{t['expired']}\t{t['expired_write'] / 1000:.0f}")
    total, first, base = rep["total_cost"], rep["first_write_cost"], rep["first_base_cost"]
    print(f"合計 費用の目安 {total / 1000:.0f}k（基準入力トークン換算：読み 0.1、書き 2、出力 5）" if total else "合計 0")
    if base:
        print(f"初回の文脈の書き込みは {first / 1000:.0f}k（会話の記録を読めたセッションの費用 {base / 1000:.0f}k の {first / base:.0%}）")
    if rep["expired"]:
        print(f"キャッシュの期限（1 時間）を超えてあいた後に、文脈を読み直した：{rep['expired']} 回、書き込み {rep['expired_write_cost'] / 1000:.0f}k（費用の目安の {rep['expired_write_cost'] / total:.0%}）" if total else "")
    if rep["unknown"]:
        print(f"会話の記録が読めず、初回の書き込みを数えなかったセッション：{rep['unknown']} 件")
    for name, prev, gap in rep["reused"]:
        print(f"終わった直後に新しく始めた：{name}（{prev} の終わりから {gap // 60} 分後）")


def show_events(limit):
    rows = events.recent(events.db_path(), limit, events.repo_root(repo()))
    for r in rows:
        ts = datetime.datetime.fromtimestamp(r["ts"]).strftime("%m-%d %H:%M:%S")
        ok = {1: "ok", 0: "NG"}.get(r["success"], "-")
        print(f"{ts}\t{r['role'] or '-'}\t{r['thread'] or '-'}\t{r['kind']}\t{r['tool'] or '-'}\t{ok}\t{r['summary'] or ''}")


def sessions(root):
    """このリポジトリのスレッドの行（Claude Code の背景のセッションと、Codex のスレッド）。"""
    codex = codex_threads.rows(root)
    try:
        out = subprocess.run(["claude", "agents", "--json", "--all"], capture_output=True, text=True, check=True).stdout
        rows = [r for r in json.loads(out) if r.get("cwd") and pathlib.Path(r["cwd"]).is_relative_to(root)]
    except (OSError, subprocess.CalledProcessError, ValueError):
        if tool() == "claude" and not codex:
            raise
        rows = []  # Claude Code が無い場所（Codex だけの場所）では、Codex のスレッドだけを見る
    return sorted(rows + codex, key=lambda r: r.get("startedAt", 0))


def find(root, name):
    rows = [r for r in sessions(root) if r.get("name") == name and r.get("sessionId")]
    return rows[-1] if rows else None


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
    """スレッドに要る道具（Skill と SendMessage）のうち、その Agent が使えない物。定義が見つからなければ空。"""
    found = agent_tools(root, agent)
    if not found:
        return []
    tools, denied = found
    base = lambda names: {n.split("(")[0] for n in names}
    return [n for n in ("Skill", "SendMessage") if n in base(denied) or (tools is not None and n not in base(tools))]


def start(name, agent, model, body):
    if not NAME.match(name):
        fail(f"名前「{name}」は使えません。小文字の英数字をハイフンでつないだ名前にしてください。")
    root = repo()
    where = tool()
    if where in codex_threads.TOOLS:
        if find(root, name):
            fail(f"名前「{name}」のスレッドがすでにあります。続きなら resume、新しい目的なら別の名前で start してください。")
        found, why = codex_threads.start(root, name, where, model, codex_first_line(where) + "\n\n" + body)
        if not found:
            fail(f"スレッド「{name}」を立てられませんでした。{why}")
        print(f"session: {found}")
        log(root, "thread_start", name, f"tool={where} model={model} session={found}", model=model)
        return
    lack = missing_tools(root, agent)
    if lack:
        fail(f"Agent「{agent}」は、{' と '.join(lack)} を使えないので、スレッドにできません（決まりの skill を呼べず、返信も送れない）。"
             f"agent-coordinator:thread で start し、依頼文に「{agent} をサブエージェントとして使う」と書いてください。")
    if find(root, name):
        fail(f"名前「{name}」のスレッドがすでにあります。続きなら resume、新しい目的なら別の名前で start してください。")
    cmd = ["claude", "--bg", "--agent", agent, "-n", name, "--worktree", name, "--model", model,
           "--settings", settings(name), FIRST_LINE + "\n\n" + body]
    r = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    if r.returncode:
        fail(r.stdout + r.stderr)
    for _ in range(30):
        row = find(root, name)
        if row:
            print(f"session: {row['sessionId']}")
            log(root, "thread_start", name, f"agent={agent} model={model} session={row['sessionId']}", model=model)
            return
        time.sleep(1)
    fail(f"スレッド「{name}」が claude agents に出ません。`claude agents --json` で確かめてください。\n{r.stdout}")


def resume(name, body):
    root = repo()
    row = find(root, name)
    if not row:
        fail(f"スレッド「{name}」が見つかりません。thread.py list で名前を確かめてください。")
    if row.get("tool") in codex_threads.TOOLS:
        if row.get("state") == "working":
            fail(f"スレッド「{name}」は動いています。thread.py wait で止まるのを待ってから、resume で頼んでください。")
        codex_threads.resume(root, name, body)
        print(f"session: {row['sessionId']}")
        log(root, "thread_resume", name, f"session={row['sessionId']}")
        return
    if row.get("pid"):
        fail(f"スレッド「{name}」は動いています。SendMessage でスレッドの名前あてに頼み、thread.py wait を Monitor で張ってください。")
    r = subprocess.run(["claude", "--bg", "--resume", row["sessionId"], body], cwd=root, capture_output=True, text=True)
    print(r.stdout + r.stderr)
    m = re.search(r"started a copy as ([0-9a-f]+)", r.stdout + r.stderr)
    if m:
        for cmd in (["claude", "stop", m.group(1)], ["claude", "rm", m.group(1)]):
            subprocess.run(cmd, capture_output=True, text=True)
        fail(f"スレッド「{name}」は動いていたので、写し {m.group(1)} ができました。写しを止めて消しました。SendMessage でスレッドの名前あてに頼み、thread.py wait を Monitor で張ってください。")
    print(f"session: {row['sessionId']}")
    log(root, "thread_resume", name, f"session={row['sessionId']}")


def wait(name, interval=5):
    """state が working でなくなったら「<名前> <state>」を出して終わる。一時的な失敗では終わらず、次の回で見直す。"""
    root = repo()
    while True:
        try:
            rows = [r for r in sessions(root) if r.get("name") == name]
        except (subprocess.CalledProcessError, ValueError):
            time.sleep(interval)
            continue
        if not rows:
            print(f"{name} 見つからない", flush=True)
            return
        if rows[-1].get("state") != "working":
            step = next_step(name)
            print(f"{name} {rows[-1].get('state')}" + (f"（{step}）" if step else ""), flush=True)
            return
        time.sleep(interval)


def next_step(name):
    """止まったスレッドに開いている PR があれば、マージを自分で行うか、ユーザーに頼むかを 1 文で返す。"""
    info = pr_info(name)
    if not info or info["state"] != "OPEN":
        return ""
    r = subprocess.run(["gh", "pr", "view", info["url"], "--json", "statusCheckRollup"], capture_output=True, text=True)
    try:
        checks = json.loads(r.stdout).get("statusCheckRollup")
    except ValueError:
        return ""
    if checks:
        return f"{info['url']} にはチェックがある。差分を確かめて、thread.py merge を行う"
    return f"{info['url']} には自動レビューもチェックも無い。thread.py merge を試さずに、差分を確かめて、ユーザーにマージを頼む"


def pr(name):
    info = pr_info(name)
    return f"{info['url']} {info['state']}" if info else "-"


def report(row):
    if row.get("tool") in codex_threads.TOOLS:
        path = codex_threads.report_path(repo(), row["name"])
        return str(path) if path.exists() else "-"
    path = pathlib.Path.home() / ".claude" / "jobs" / str(row.get("id")) / "tmp" / "report.md"
    return str(path) if path.exists() else "-"


def transcript(session_id):
    for path in (pathlib.Path.home() / ".claude" / "projects").glob(f"*/{session_id}.jsonl"):
        return path
    return None


def activity(session_id, now=None):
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


def activity_columns(session_id, now=None):
    a = activity(session_id)
    if not a:
        return "経過 -\t文脈 -\tキャッシュ -"
    ts, ctx, ttl = a
    age = (now if now is not None else time.time()) - ts
    return f"経過 {int(age // 60)}分\t文脈 {ctx // 1000}k\tキャッシュ {'有' if age < ttl else '無'}"


def list_threads():
    for row in sessions(repo()):
        if row.get("name"):
            print(f"{row['name']}\t{row.get('state')}\t{row.get('sessionId')}\tPR {pr(row['name'])}\t報告 {report(row)}\t{activity_columns(row['sessionId'])}")


def follow(name):
    """続きの頼み方を 1 行（先頭の語、タブ、理由）で出す。"""
    row = find(repo(), name)
    if not row:
        print("start\tその名前のスレッドが無いので、start で立てる。")
        return
    if row.get("tool") in codex_threads.TOOLS:
        if row.get("state") == "working":
            print("wait\t動いているので、thread.py wait で止まるのを待ってから、resume で頼む。")
        else:
            print("resume\t止まっているので、resume で頼む（Codex は、id で会話を引き継ぐ）。")
        return
    a = activity(row["sessionId"])
    age = time.time() - a[0] if a else None
    if a and age < a[2]:
        if row.get("pid"):
            print(f"send\tキャッシュが有効（経過 {int(age // 60)}分）で動いているので、SendMessage で頼む。")
        else:
            print(f"resume\tキャッシュが有効（経過 {int(age // 60)}分）で止まっているので、resume で頼む。")
    else:
        why = "会話の記録が読めない" if a is None else f"キャッシュが切れている（経過 {int(age // 60)}分）"
        print(f"new\t{why}ので、別の名前で新しいスレッドを start し、前のスレッドの PR と報告の場所を依頼文に書く。")


def accept(name, text, done=None):
    """受け入れの一覧に、利用者の指摘を足す（done があれば、その番号の指摘を確かめ済みにする）。一覧は、記録（events.db）から求める。"""
    root = repo()
    if not find(root, name):
        fail(f"スレッド「{name}」が見つかりません。thread.py list で名前を確かめてください。")
    db, key = events.db_path(), events.repo_root(root)
    if done is not None:
        item = {n: d for n, _, d in events.acceptance(db, key, name)}
        if done not in item:
            fail(f"番号 {done} の指摘がありません。一覧を確かめてください。")
        if item[done]:
            fail(f"番号 {done} は、もう確かめ済みです。")
        log(root, "accept_done", name, str(done))
    else:
        log(root, "accept", name, text)
    for n, item_text, finished in events.acceptance(db, key, name):
        print(f"{n}. [{'x' if finished else ' '}] {item_text}")


def branch(root, name):
    """スレッドの worktree が、いま居るブランチ。同じスレッドに続きを頼むと、新しいブランチに移るので、名前から決めない。"""
    tree = pathlib.Path(root) / ".claude" / "worktrees" / name
    if tree.exists():
        r = subprocess.run(["git", "-C", str(tree), "branch", "--show-current"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    return f"worktree-{name}"


def pr_info(name):
    r = subprocess.run(["gh", "pr", "list", "--head", branch(repo(), name), "--state", "all", "--json", "url,state", "--limit", "1"],
                       capture_output=True, text=True)
    try:
        rows = json.loads(r.stdout)
    except ValueError:
        return None
    return rows[0] if rows else None


def pending_dir(root):
    """承認待ちの印の置き場所（git の共通のフォルダの中。リポジトリには入らない）。"""
    r = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=root, capture_output=True, text=True)
    return (pathlib.Path(root) / r.stdout.strip() / "agent-coordinator" / "approval-pending") if r.returncode == 0 and r.stdout.strip() else None


def set_pending(root, name, on):
    """承認待ちの印を置く・消す。停止のフック（check_reply_shape）が、印を見て、承認を頼む返事の形を確かめる。失敗は操作を止めない。"""
    try:
        d = pending_dir(root)
        if on:
            d.mkdir(parents=True, exist_ok=True)
            (d / name).write_text("", encoding="utf-8")
        else:
            for f in (d / name, d / (name + ".asked")):
                f.unlink(missing_ok=True)
    except Exception:
        pass


def needs_approval(body):
    m = re.search(r"人の承認が要るか[\s:：#*]*(要らない|要る)", body or "")
    return None if not m else m.group(1) == "要る"


def merge(name, approved=False):
    root = repo()
    info = pr_info(name)
    if not info or info["state"] != "OPEN":
        fail(f"スレッド「{name}」に、開いている PR がありません。thread.py list で確かめてください。")
    url = info["url"]
    r = subprocess.run(["gh", "pr", "view", url, "--json", "body,mergeable,statusCheckRollup"], capture_output=True, text=True)
    try:
        v = json.loads(r.stdout)
    except ValueError:
        fail(f"PR を読めませんでした。{r.stdout}{r.stderr}")
    need = needs_approval(v.get("body"))
    if need is None:
        fail("PR の説明文に「人の承認が要るか」がありません。スレッドに書き足すよう頼んでください。マージしません。")
    if not re.search(r"分かったこと|利用者に見える変化", v.get("body") or ""):
        fail("PR の説明文に「分かったこと」か「利用者に見える変化」がありません。スレッドに書き足すよう頼んでください。マージしません。")
    if need and not approved:
        set_pending(root, name, True)
        fail("人の承認が要る PR です。承認の証拠の URL を返事の先頭 1 行にして、利用者に承認を頼んでください。承認が返ったら --approved を付けて再実行します。マージしません。")
    if not (v.get("statusCheckRollup") or []) and not approved:
        fail(f"自動レビューもチェックも無い PR です。{url} を添えて、利用者にマージを頼んでください。返事が来たら --approved を付けて再実行します。マージしません。")
    if v.get("mergeable") == "CONFLICTING":
        fail("食い違い（CONFLICTING）があります。スレッドに解消を頼み、チェックが通り直すのを待ってください。マージしません。")
    if v.get("mergeable") != "MERGEABLE":
        fail("mergeable がまだ決まっていません。少し待って再実行してください。マージしません。")
    bad = [c.get("name") or c.get("context") for c in v.get("statusCheckRollup") or []
           if (c.get("conclusion") or c.get("state")) not in ("SUCCESS", "NEUTRAL", "SKIPPED")]
    if bad:
        fail(f"チェックが通っていません：{', '.join(map(str, bad))}。マージしません。")
    r = subprocess.run(["gh", "pr", "merge", url, "--squash", "--delete-branch"], capture_output=True, text=True)
    # 成功したときの stderr は、スレッドが使っている worktree を gh が消せないという警告。片づけは sweep が行うので、出さない
    print((r.stdout + (r.stderr if r.returncode else "")).strip())
    if r.returncode:
        fail("マージに失敗しました。直さずに、理由を利用者に伝えてください。")
    r = subprocess.run(["git", "pull", "--ff-only"], cwd=root, capture_output=True, text=True)
    print((r.stdout + r.stderr).strip())
    if r.returncode:
        fail("git pull --ff-only に失敗しました。直さずに、理由を利用者に伝えてください。")
    set_pending(root, name, False)
    print(f"merged: {url}")
    log(root, "thread_merge", name, f"{url} approved={bool(approved)}")
    try:
        sweep()
    except Exception:
        pass


def sweep():
    root = repo()
    for row in sessions(root):
        name = row.get("name")
        if not name:
            continue
        info = pr_info(name)
        if not info or info["state"] not in ("MERGED", "CLOSED"):
            continue
        tree = root / ".claude" / "worktrees" / name
        if tree.exists():
            s = subprocess.run(["git", "-C", str(tree), "status", "--porcelain"], capture_output=True, text=True)
            if s.stdout.strip():
                print(f"残す：{name}（PR は {info['state']} だが、worktree に変更が残っている。スレッドに push を頼んでください）")
                continue
        act = activity(row["sessionId"]) if row.get("sessionId") else None
        if act and time.time() - act[0] < act[2]:
            print(f"残す：{name}（PR は {info['state']} だが、キャッシュが生きているので、続きを同じスレッドに頼める）")
            continue
        print(f"片づける：{name}（PR は {info['state']}）")
        end(name)


def service_running():
    r = subprocess.run(["claude", "daemon", "status"], capture_output=True, text=True)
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


def end(name):
    row = find(repo(), name)
    if not row:
        fail(f"スレッド「{name}」が見つかりません。thread.py list で名前を確かめてください。")
    failed = False
    log(repo(), "thread_end", name, f"id={row['id']}")
    if row.get("tool") in codex_threads.TOOLS:
        problem = codex_threads.end(repo(), name)
        if problem:
            fail(f"スレッド「{name}」を片づけられませんでした。{problem}")
        print(f"removed {row['id']}")
        return
    started = start_service()
    subprocess.run(["claude", "stop", row["id"]], capture_output=True, text=True)  # 止まっているスレッドでは失敗する。消せたかは claude rm の結果で見る
    r = subprocess.run(["claude", "rm", row["id"]], capture_output=True, text=True)
    print((r.stdout + r.stderr).strip())
    failed = r.returncode != 0
    if started:
        subprocess.run(["claude", "daemon", "stop", "--any", "--keep-workers"], capture_output=True, text=True)
    if failed:
        fail(f"スレッド「{name}」を片づけられませんでした。`claude agents --json --all` で id を確かめ、`claude stop <id>` と `claude rm <id>` を実行してください。")


def main(a):
    role.remember_codex_coordinator()
    if a[:1] == ["start"] and len(a) == 5:
        start(*a[1:])
    elif a[:1] == ["resume"] and len(a) == 3:
        resume(*a[1:])
    elif a[:1] == ["follow"] and len(a) == 2:
        follow(a[1])
    elif a[:1] == ["wait"] and len(a) == 2:
        wait(a[1])
    elif a[:1] == ["end"] and len(a) == 2:
        end(a[1])
    elif a == ["list"]:
        list_threads()
    elif a[:1] == ["accept"] and len(a) == 4 and a[2] == "--done" and a[3].isdigit():
        accept(a[1], None, int(a[3]))
    elif a[:1] == ["accept"] and len(a) == 3 and a[2] != "--done":
        accept(a[1], a[2])
    elif a[:1] == ["merge"] and len(a) in (2, 3) and a[2:] in ([], ["--approved"]):
        merge(a[1], bool(a[2:]))
    elif a[:1] == ["events"] and len(a) in (1, 2) and (len(a) == 1 or a[1].isdigit()):
        show_events(int(a[1]) if len(a) == 2 else 30)
    elif a == ["cost"]:
        show_cost()
    elif a == ["sweep"]:
        sweep()
    elif a == ["help"]:
        print(usage())
    else:
        fail(usage())


if __name__ == "__main__":
    main(sys.argv[1:])
