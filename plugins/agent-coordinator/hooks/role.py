"""hook が、セッションの役割（coordinator ・ thread）を見分ける。

- Claude Code：hook の入力の agent_type（agent-coordinator:coordinator ・ agent-coordinator:thread）。
- スレッド：環境変数 AGENT_COORDINATOR_ROLE=thread（thread.py が、スレッドを立てるときに渡す）。
- Codex のコーディネーター：Codex には agent_type が無いので、thread.py が、自分を呼んだ Codex のセッションの id を記録する（スレッドを扱うセッションが、コーディネーター）。
"""
import json, os, pathlib

PLUGIN_NAME = "agent-coordinator"


def coordinators_path(env=None):
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME") or str(pathlib.Path(env.get("HOME") or pathlib.Path.home()) / ".local" / "state")
    return pathlib.Path(base) / PLUGIN_NAME / "codex-coordinators.json"


def codex_coordinators(env=None):
    try:
        found = json.loads(coordinators_path(env).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return found if isinstance(found, list) else []


def remember_codex_coordinator(env=None, keep=50):
    """thread.py が呼ぶ。Codex のセッションの中で、スレッドでない役割で呼ばれたら、そのセッションをコーディネーターとして記録する。"""
    env = os.environ if env is None else env
    session = env.get("CODEX_THREAD_ID")
    if not session or env.get("AGENT_COORDINATOR_ROLE") == "thread":
        return
    known = codex_coordinators(env)
    if session in known:
        return
    path = coordinators_path(env)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps((known + [session])[-keep:]), encoding="utf-8")
    except OSError:
        pass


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
