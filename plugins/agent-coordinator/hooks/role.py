"""hook が、セッションの役割（coordinator ・ thread）を、環境変数 AGENT_COORDINATOR_ROLE で見分ける。

- thread：thread.py が、スレッドを立てるときに --settings で渡す。
- coordinator：リポジトリの設定（.claude/settings.local.json の env）に、利用者が書く。
"""
import json, os, pathlib, re, sys, tempfile

PLUGIN_NAME = "agent-coordinator"
FROM_PROJECT = re.compile(r"\s*<(relay|wake)[\s>]")


def save_stop(data, hook):
    """hook が操作を止めたことを、ログに保存する（scripts/stops.py）。止めないときは、読み込みもしない。失敗しても、hook の結果は変えない。"""
    try:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
        import stops
        stops.stopped(data, hook)
    except Exception:
        pass


def first_said(path):
    """会話の記録にある、最初の発言。まだ無いか、読めなければ None。"""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                if row.get("type") == "user" and not row.get("isMeta") and not row.get("isSidechain"):
                    said = row["message"]["content"]
                    return said if isinstance(said, str) else "".join(b.get("text") or "" for b in said)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return None


def from_project(data):
    """Claude Projects のスレッドが PC で動かす会話か。その会話の最初の発言は、プロジェクトの連絡（<relay …> か <wake …>）で始まる。

    環境変数では見分けられない。会話の記録は、最初の発言の直後の操作までに書かれないことがあるので、見分けたら印を残す。"""
    session = re.sub(r"[^\w-]", "", str(data.get("session_id") or ""))
    mark = pathlib.Path(tempfile.gettempdir()) / PLUGIN_NAME / f"{session}.project"
    if session and mark.exists():
        return True
    said = first_said(data.get("transcript_path") or "")
    if said is None:
        said = data.get("prompt")
    if not isinstance(said, str) or not FROM_PROJECT.match(said):
        return False
    try:
        if session:
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.touch()
    except OSError:
        pass
    return True


def of(data, env=None):
    """役割（coordinator ・ thread）。どちらでもないセッションは None。

    リポジトリの設定は、そこで動く全部の会話に届く。サブエージェントと、Claude Projects の会話（クラウドと、PC で動かす物）は、コーディネーターにしない。"""
    env = os.environ if env is None else env
    role = env.get("AGENT_COORDINATOR_ROLE")
    if role == "thread":
        return "thread"
    if role != "coordinator" or data.get("agent_id") or env.get("CLAUDE_CODE_PROJECTS_SESSION") == "1" or from_project(data):
        return None
    return "coordinator"
