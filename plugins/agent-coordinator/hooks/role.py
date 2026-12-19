"""hook が、セッションの役割（coordinator ・ thread）を見分ける。

- Claude Code：hook の入力の agent_type（agent-coordinator:coordinator ・ agent-coordinator:thread）。
- スレッド：環境変数 AGENT_COORDINATOR_ROLE=thread（thread.py が、スレッドを立てるときに渡す）。
- Codex のコーディネーター：Codex には agent_type が無いので、thread.py を呼んだ Codex のセッションの id を記録する（スレッドを扱うセッションが、コーディネーター）。
  記録するのは、Bash の hook（コマンドに、このプラグインの thread.py があるとき）と、thread.py 自身。
  Codex は、コマンドをサンドボックスの中で動かし、状態のフォルダに書けないことがあるので、書けないときは一時フォルダに書く。読むときは両方を見る。
"""
import json, os, pathlib, re, tempfile

PLUGIN_NAME = "agent-coordinator"


THREAD_SCRIPT = re.compile(r"agent-coordinator[^\s'\"]*/scripts/thread\.py|scripts/thread\.py")


def coordinators_paths(env=None):
    """記録のファイルの候補。先頭が正の場所（状態のフォルダ）、次が、そこに書けないときの一時フォルダ。"""
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME") or str(pathlib.Path(env.get("HOME") or pathlib.Path.home()) / ".local" / "state")
    uid = os.getuid() if hasattr(os, "getuid") else 0
    return [pathlib.Path(base) / PLUGIN_NAME / "codex-coordinators.json",
            pathlib.Path(env.get("AGENT_COORDINATOR_TMP") or tempfile.gettempdir()) / f"{PLUGIN_NAME}-{uid}" / "codex-coordinators.json"]


def coordinators_path(env=None):
    return coordinators_paths(env)[0]


def read_list(path):
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [s for s in found if isinstance(s, str)] if isinstance(found, list) else []


def codex_coordinators(env=None):
    known = []
    for path in coordinators_paths(env):
        if path.parent.name.startswith(PLUGIN_NAME + "-"):  # 一時フォルダは、自分の持ち物のときだけ信じる
            try:
                if hasattr(os, "getuid") and path.parent.stat().st_uid != os.getuid():
                    continue
            except OSError:
                continue
        known += [s for s in read_list(path) if s not in known]
    return known


def remember(session, env=None, keep=50):
    """session を、コーディネーターとして記録する。正の場所に書けないときは、一時フォルダに書く。"""
    if not session or session in codex_coordinators(env):
        return
    for path in coordinators_paths(env):
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_text(json.dumps((read_list(path) + [session])[-keep:]), encoding="utf-8")
            return
        except OSError:
            continue


def remember_codex_coordinator(env=None):
    """thread.py が呼ぶ。Codex のセッションの中で、スレッドでない役割で呼ばれたら、そのセッションをコーディネーターとして記録する。"""
    env = os.environ if env is None else env
    if env.get("AGENT_COORDINATOR_ROLE") != "thread":
        remember(env.get("CODEX_THREAD_ID"), env)


def remember_from_command(data, env=None):
    """Bash の hook が呼ぶ。Codex のセッションが、thread.py を呼ぶコマンドを実行しようとしたら、そのセッションをコーディネーターとして記録する。"""
    env = os.environ if env is None else env
    if not on_codex(env) or data.get("agent_type") or env.get("AGENT_COORDINATOR_ROLE") == "thread":
        return
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    session = data.get("session_id")
    if isinstance(command, str) and isinstance(session, str) and THREAD_SCRIPT.search(command):
        remember(session, env)


def of(data, env=None):
    """役割（coordinator ・ thread）。どちらでもないセッションは None。"""
    env = os.environ if env is None else env
    agent_type = data.get("agent_type")
    if agent_type == PLUGIN_NAME + ":thread" or env.get("AGENT_COORDINATOR_ROLE") == "thread":
        return "thread"
    if agent_type == PLUGIN_NAME + ":coordinator":
        return "coordinator"
    session = data.get("session_id")
    if isinstance(session, str) and session and session in codex_coordinators(env):
        return "coordinator"
    return None


def on_codex(env=None):
    """Codex が動かした hook か（Codex は、プラグインの hook に PLUGIN_ROOT を渡す）。"""
    env = os.environ if env is None else env
    return bool(env.get("PLUGIN_ROOT") or env.get("CODEX_THREAD_ID"))
