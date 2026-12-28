"""hook が、セッションの役割（coordinator ・ thread）を見分ける。

- Claude Code：hook の入力の agent_type（agent-coordinator:coordinator ・ agent-coordinator:thread）。
- スレッド：環境変数 AGENT_COORDINATOR_ROLE=thread（thread.py が、スレッドを立てるときに渡す）。
"""
import os, pathlib, sys

PLUGIN_NAME = "agent-coordinator"


def save_stop(data, hook):
    """hook が操作を止めたことを、ログに保存する（scripts/effects.py）。止めないときは、読み込みもしない。失敗しても、hook の結果は変えない。"""
    try:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
        import effects
        effects.stopped(data, hook)
    except Exception:
        pass


def of(data, env=None):
    """役割（coordinator ・ thread）。どちらでもないセッションは None。"""
    env = os.environ if env is None else env
    agent_type = data.get("agent_type")
    if agent_type == PLUGIN_NAME + ":thread" or env.get("AGENT_COORDINATOR_ROLE") == "thread":
        return "thread"
    if agent_type == PLUGIN_NAME + ":coordinator":
        return "coordinator"
    return None
