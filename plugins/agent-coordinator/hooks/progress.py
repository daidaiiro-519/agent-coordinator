"""Claude Projects で、途中経過を送る案内を作る。時間を計るのは hook、送るかと何を書くかは Claude が決める。

- 区切り：最後の連絡から STEP_SECONDS を過ぎて、チェックリストが更新されたとき（record_event.py が呼ぶ）。
- 待機の前：終わっていない作業を残して、最後の連絡から WAIT_SECONDS を過ぎて、連絡せずに待機に入るとき。no_reply_needed はその場で応答を終えるので、1 回だけ止めて渡す（check_notices.py が呼ぶ）。
- プロジェクトの会話：最後の投稿から BOARD_SECONDS を過ぎ、その間にほかのスレッドの作業が進んだとき。
案内もログに残し、次の時間はそこから計る。同じ区切りで、2 回は案内しない。表示するかは、要点に書かれたユーザーの希望に従う。"""
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import events  # noqa: E402

STEP_SECONDS, WAIT_SECONDS, BOARD_SECONDS = 900, 300, 1800
CHECKLIST, SILENT = "__update_progress_checklist", "__no_reply_needed"  # 作業の区切り ・ 連絡せずに応答を終えるツール
SPOKE = ("__post_message", "__request_decision", "__ask_decision")  # ask_decision は、プロジェクトの会話でのカード
UNFINISHED = re.compile(r"^\s*[✱○]", re.M)
LEFT = "残り "  # チェックリストの要約。終わっていない行の数だけを残す
STEP = "最後の連絡から {minutes} 分が過ぎ、チェックリストが更新された。"
WAIT = "最後の連絡から {minutes} 分が過ぎ、終わっていない作業を残して待機に入る。"
TELL = "チェックリストは、スレッドを開かないと見えない。進んだことか、待っている物があれば、次に、ツール post_message で、このスレッドに「途中経過：」から始まる短い投稿を送る（update_type は progress）。前に送った内容から変わっていないとき、待っている物がユーザーの答えだけのときは、送らない。"
BOARD = "チャットの最後の投稿から {minutes} 分が過ぎ、その間にスレッドの作業が進んだが、チャットには表示されていない。変わったことがあれば、次に、ツール post_message で、「今の状況」から始まる 1 つの投稿に、終わっていない作業の今の段階と、ユーザーの判断が必要な物をまとめて送る。ユーザーが不在の間も同じ。前に伝えた内容から変わっていないときは、送らない。"
WISH = """
プロジェクトの要点の「長い作業の途中経過」の行（ユーザーの希望）に従う。行に、ここに表示するかが書かれていなければ、送る前に一度だけ request_decision で聞き、答えを要点に書く（スレッドは、「要点の変更」として、カードの id を添えて message_coordinator で頼む）。"""

AGAIN = "\nこの操作は止めた。送った後か、送らないときに、もう一度行う。"


def left(text):
    """チェックリストの要約。"""
    return f"{LEFT}{len(UNFINISHED.findall(str(text)))}"


def moved(since):
    """since の後に、ほかのスレッドが、チェックリストを更新したか、返信したか。"""
    rows = events.read(events.db_path(), "WHERE kind = 'tool' AND success = 1 AND agent_id IS NULL AND ts > ?", [since], unread=[])
    return any(r["source"] != events.cloud_session() and r["tool"].endswith((CHECKLIST, *SPOKE)) for r in rows)


def due(data, now):
    """途中経過を送る案内。要らないときは None。戻り値: (最後の連絡から過ぎた分, 案内の文, 役割（プロジェクトの会話なら coordinator）)

    最後の連絡は、この会話での、返信 ・ 確認のカード ・ 利用者の発言 ・ 前の案内（どれも無ければ、最初に届いた知らせ）のうち、いちばん新しい物。区切りでは、担当を保存した時刻も含める（始めたばかりの作業では、案内しない）。
    待機の前では、チェックリストに終わっていない行があり、最後の連絡の後に作業をしたときだけ。同じ内容の連絡を、繰り返さないため。"""
    step = data.get("hook_event_name") == "PostToolUse" and str(data.get("tool_name")).endswith(CHECKLIST)
    if not (step or data.get("hook_event_name") == "PreToolUse" and str(data.get("tool_name")).endswith(SILENT)) or not events.pulls.cloud():
        return None
    rows = [r for r in events.read(events.db_path(), "WHERE kind IN ('said', 'prompt', 'progress_ask', 'claim', 'tool') AND agent_id IS NULL", own=True) if r["source"] in (None, events.cloud_session())]
    spoke = lambda r: r["kind"] in ("said", "progress_ask") or r["kind"] == "tool" and r["success"] == 1 and r["tool"].endswith(SPOKE)
    told = [r["ts"] for r in rows if spoke(r) or step and r["kind"] == "claim"] or [r["ts"] for r in rows if r["kind"] == "prompt"][:1]
    board = not step and any(r["kind"] == "prompt" and events.from_other_thread(r["summary"]) for r in rows)  # プロジェクトの会話
    if not told or now - max(told) <= (STEP_SECONDS if step else BOARD_SECONDS if board else WAIT_SECONDS):
        return None
    minutes = int((now - max(told)) // 60)
    if board:
        return (minutes, BOARD.format(minutes=minutes) + WISH, "coordinator") if moved(max(told)) else None
    if not step:
        lists = [r["summary"] for r in rows if r["kind"] == "tool" and r["tool"].endswith(CHECKLIST)]
        worked = any(r["ts"] > max(told) and r["kind"] == "tool" and not re.search(r"__hearthbot__|__send_later$|^(ToolSearch|ReadNotifications)$", r["tool"]) for r in rows)
        if not lists or not str(lists[-1]).startswith(LEFT) or lists[-1] == f"{LEFT}0" or not worked:  # 0.67.0 より前の行には、数が無い
            return None
    return minutes, (STEP if step else WAIT).format(minutes=minutes) + TELL + WISH, None


def asked(data, told, repo):
    """案内したことを、ログに残す。"""
    role = told[2] or os.environ.get("AGENT_COORDINATOR_ROLE") or data.get("agent_type")
    events.record_here(repo=repo, session=data.get("session_id"), role=role, kind="progress_ask", tool=data.get("tool_name"), summary=str(told[0]), success=1)


def before_wait(data, now):
    """連絡せずに待機に入る前に、1 回だけ止めて渡す案内。要らないときは None。"""
    if data.get("agent_id") or not (told := due(data, now)):
        return None
    asked(data, told, events.repo_root(data.get("cwd") or os.getcwd()))
    return told[1] + AGAIN
