"""hook が、セッションの役割（coordinator ・ thread）を見分ける。

- Claude Code：hook の入力の agent_type（agent-coordinator:coordinator ・ agent-coordinator:thread）。
- スレッド：環境変数 AGENT_COORDINATOR_ROLE=thread（thread.py が、スレッドを立てるときに渡す）。
- Codex のコーディネーター：Codex には agent_type が無いので、thread.py を呼んだ Codex のセッションの id を記録する（スレッドを扱うセッションが、コーディネーター）。
  記録するのは、Bash の hook（コマンドに、このプラグインの thread.py があるとき）と、thread.py 自身。
  Codex は、コマンドをサンドボックスの中で動かし、状態のフォルダに書けないことがあるので、書けないときは一時フォルダに書く。読むときは両方を見る。
- Codex のスレッド：スレッドを立てたときに、その Codex のセッションの id を、同じ仕組みで記録する。
  続きの依頼は、Codex の常駐プロセスが動かし、環境変数 AGENT_COORDINATOR_ROLE を持たないので、id で見分ける。
"""
import json, os, pathlib, re, subprocess, sys, tempfile

PLUGIN_NAME = "agent-coordinator"


THREAD_SCRIPT = re.compile(r"agent-coordinator[^\s'\"]*/scripts/thread\.py|scripts/thread\.py")


def save_stop(data, hook):
    """hook が操作を止めたことを、ログに保存する（scripts/effects.py）。止めないときは、読み込みもしない。失敗しても、hook の結果は変えない。"""
    try:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
        import effects
        effects.stopped(data, hook)
    except Exception:
        pass


COORDINATORS, THREADS = "codex-coordinators.json", "codex-threads.json"


def record_paths(file, env=None):
    """記録のファイルの候補。先頭が正の場所（状態のフォルダ）、次が、そこに書けないときの一時フォルダ。"""
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME") or str(pathlib.Path(env.get("HOME") or pathlib.Path.home()) / ".local" / "state")
    uid = os.getuid() if hasattr(os, "getuid") else 0
    return [pathlib.Path(base) / PLUGIN_NAME / file,
            pathlib.Path(env.get("AGENT_COORDINATOR_TMP") or tempfile.gettempdir()) / f"{PLUGIN_NAME}-{uid}" / file]


def coordinators_paths(env=None):
    return record_paths(COORDINATORS, env)


def coordinators_path(env=None):
    return coordinators_paths(env)[0]


def read_list(path):
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [s for s in found if isinstance(s, str)] if isinstance(found, list) else []


def recorded(file, env=None):
    known = []
    for path in record_paths(file, env):
        if path.parent.name.startswith(PLUGIN_NAME + "-"):  # 一時フォルダは、自分の持ち物のときだけ信じる
            try:
                if hasattr(os, "getuid") and path.parent.stat().st_uid != os.getuid():
                    continue
            except OSError:
                continue
        known += [s for s in read_list(path) if s not in known]
    return known


def codex_coordinators(env=None):
    return recorded(COORDINATORS, env)


def codex_threads(env=None):
    return recorded(THREADS, env)


def write(file, session, env, keep):
    """session を記録に足す。正の場所に書けないときは、一時フォルダに書く。新しく足せたら True。"""
    if not session or session in recorded(file, env):
        return False
    for path in record_paths(file, env):
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_text(json.dumps((read_list(path) + [session])[-keep:]), encoding="utf-8")
            return True
        except OSError:
            continue
    return False


def remember(session, env=None, keep=50):
    """session を、コーディネーターとして記録する。スレッドとして記録した session は、記録しない。新しく記録したら True。"""
    return bool(session and session not in codex_threads(env)) and write(COORDINATORS, session, env, keep)


def remember_thread(session, env=None, keep=200):
    """スレッドを立てた側が呼ぶ。session（Codex のスレッドの id）を、スレッドとして記録する。"""
    write(THREADS, session, env, keep)


def remember_codex_coordinator(env=None):
    """thread.py が呼ぶ。Codex のセッションの中で、スレッドでない役割で呼ばれたら、そのセッションをコーディネーターとして記録する。"""
    env = os.environ if env is None else env
    if env.get("AGENT_COORDINATOR_ROLE") != "thread":
        remember(env.get("CODEX_THREAD_ID"), env)


THREAD = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "thread.py"


def start_sweep(cwd, session=None, popen=subprocess.Popen, env=None):
    """Codex のコーディネーターが決まったとき（そのセッションが、初めて thread.py か、スレッドの MCP のツールを呼ぶとき）に、終わったスレッドの片づけ（thread.py sweep）を、待たずに始める。
    Claude Code は、SessionStart の hook（sweep_on_start.py）が行う。Codex は、始まった時点ではコーディネーターか分からないので、ここで行う。
    同じセッションが、thread.py を同時に 2 本呼んでも、片づけは 1 回だけ始める（セッションごとの印のファイルを、先に作れた方だけが始める）。失敗しても、コマンドを止めない。"""
    try:
        if not isinstance(cwd, str) or not cwd:
            return
        if isinstance(session, str) and session:
            mark = record_paths("sweep-" + re.sub(r"[^A-Za-z0-9_.-]", "_", session), env)[1]
            mark.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                os.close(os.open(mark, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                return
        popen([sys.executable, str(THREAD), "sweep"], cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:  # 片づけを始められなくても、このあとの止める判定は続ける
        pass


def remember_from_command(data, env=None):
    """Bash の hook が呼ぶ。Codex のセッションが、thread.py を呼ぶコマンドを実行しようとしたら、そのセッションをコーディネーターとして記録する。新しく記録したら True。"""
    env = os.environ if env is None else env
    if not on_codex(env) or data.get("agent_type") or env.get("AGENT_COORDINATOR_ROLE") == "thread":
        return False
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    session = data.get("session_id")
    return isinstance(command, str) and isinstance(session, str) and bool(THREAD_SCRIPT.search(command)) and remember(session, env)


def of(data, env=None):
    """役割（coordinator ・ thread）。どちらでもないセッションは None。"""
    env = os.environ if env is None else env
    agent_type = data.get("agent_type")
    session = data.get("session_id")
    session = session if isinstance(session, str) and session else None
    if agent_type == PLUGIN_NAME + ":thread" or env.get("AGENT_COORDINATOR_ROLE") == "thread" or (session and session in codex_threads(env)):
        return "thread"
    if agent_type == PLUGIN_NAME + ":coordinator":
        return "coordinator"
    if session and session in codex_coordinators(env):
        return "coordinator"
    return None


def on_codex(env=None):
    """Codex が動かした hook か（Codex は、プラグインの hook に PLUGIN_ROOT を渡す）。"""
    env = os.environ if env is None else env
    return bool(env.get("PLUGIN_ROOT") or env.get("CODEX_THREAD_ID"))
