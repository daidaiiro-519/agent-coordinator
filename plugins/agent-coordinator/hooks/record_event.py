#!/usr/bin/env python3
"""イベントの記録のフック（PostToolUse・PostToolUseFailure・UserPromptSubmit・Stop・SubagentStop・PreCompact・Notification）。

入力を、記録の保存先（手元はプラグインの保存場所の events.db、Claude Projects のクラウドはライブラリ）に 1 行にして足す。記録の失敗では、何も返さず、作業を止めない。
プラグインの更新の直後は、動いている会話の MCP サーバーが止まり、ツールが失敗する（hook は更新後の版で動く）。そのときは、同じ操作をここで実行して、結果を会話に足す。
Claude Projects で、途中経過を、作業中のスレッドに 1 行で送る案内を、会話に足す。足すのは、最後の連絡から STEP_SECONDS を過ぎてチェックリストが更新されたときと、終わっていない作業を残して、連絡せずに待機に入り、最後の連絡から WAIT_SECONDS を過ぎているとき。表示するかは、ユーザーの希望として要点に書かれた行に従う。
プロジェクトの会話（コーディネーター）では、チャットの最後の投稿から BOARD_SECONDS を過ぎ、その間にほかのスレッドの作業が進んでいて、投稿せずに応答を終えたときに、全部の作業の今の状況を 1 つにまとめて投稿する案内を足す。
待機の前の案内は、no_reply_needed を 1 回だけ止めて渡す（PreToolUse の check_notices.py が、ここの before_wait を呼ぶ）。no_reply_needed はその場で応答を終えるので、PostToolUse や Stop で渡しても、次の知らせが届くまで Claude に伝わらない。
ツールの出力や、プロンプトの全文は、保存しない（要約は 200 文字まで）。失敗したときのエラーの内容と、Claude Projects で利用者が書いた発言の本文だけ、1,000 文字まで残す。
クラウドの Stop には transcript が無いので、トークンは、セッションログを取得するツール（list_events）の結果から残す。
Stop と SubagentStop では、transcript の usage から、その時点までのトークンの合計と文脈の大きさを足す（合計は累積で、差を取って使う）。
"""
import json
import os
import pathlib
import re
import shlex
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import effects  # noqa: E402
import events  # noqa: E402

KIND = {
    "PostToolUse": "tool", "PostToolUseFailure": "tool", "UserPromptSubmit": "prompt",
    "Stop": "stop", "SubagentStop": "subagent_stop", "PreCompact": "compact", "Notification": "notification",
}

TOOL = re.compile(r"mcp__plugin_agent-coordinator_agent-coordinator__(\w+)")
STOPPED = "server is not running"  # サーバーに届く前の失敗。操作は始まっていないので、ここで実行しても 2 回にならない
BY_HAND = ("start", "resume", "end", "sweep")  # スレッドの起動と片づけ。クラウドでは使えない
ROOM = 9000  # 会話に足せるのは 10,000 文字まで
RAN = "プラグインの更新の直後で、ツールのサーバーが止まっている。同じ操作を、hook が更新後の版で{ended}。{next}\n\n{text}"
MERGE = "プラグインの更新の直後で、ツールのサーバーが止まっている。マージは元に戻せないので、hook は実行していない。ユーザーの承認があるときだけ、Bash で次を実行する：\n{line}"
STEP_SECONDS, WAIT_SECONDS, BOARD_SECONDS = 900, 300, 1800
CHECKLIST, SILENT = "__update_progress_checklist", "__no_reply_needed"  # 作業の区切り ・ 連絡せずに応答を終えるツール
SPOKE = ("__post_message", "__request_decision", "__ask_decision")  # ask_decision は、プロジェクトの会話でのカード
UNFINISHED = re.compile(r"^\s*[✱○]", re.M)
SHOWN = ("途中経過", "今の状況")  # 途中経過の投稿の書き出し。スレッド ・ プロジェクトの会話
LEFT = "残り "  # チェックリストの要約。終わっていない行の数だけを残す
# 時間を計るのは hook。送るか、何を書くかは、Claude が決める。
STEP = "最後の連絡から {minutes} 分が過ぎ、チェックリストが更新された。"
WAIT = "最後の連絡から {minutes} 分が過ぎ、終わっていない作業を残して待機に入る。"
TELL = "チェックリストは、スレッドを開かないと見えない。進んだことか、待っている物があれば、次に、ツール post_message で、このスレッドに「途中経過：」から始まる短い投稿を送る（update_type は progress）。前に送った内容から変わっていないとき、待っている物がユーザーの答えだけのときは、送らない。"
BOARD = "チャットの最後の投稿から {minutes} 分が過ぎ、その間にスレッドの作業が進んだが、チャットには表示されていない。変わったことがあれば、次に、ツール post_message で、「今の状況」から始まる 1 つの投稿に、終わっていない作業の今の段階と、ユーザーの判断が必要な物をまとめて送る。ユーザーが不在の間も同じ。前に伝えた内容から変わっていないときは、送らない。"
WISH = """
プロジェクトの要点の「長い作業の途中経過」の行（ユーザーの希望）に従う。行に、ここに表示するかが書かれていなければ、送る前に一度だけ request_decision で聞き、答えを要点に書く（スレッドは、「要点の変更」として、カードの id を添えて message_coordinator で頼む）。"""

AGAIN = "\nこの操作は止めた。送った後か、送らないときに、もう一度行う。"


def summarize(data):
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    tool = data.get("tool_name")
    if tool == "Bash":
        return ti.get("command")
    if tool == "Skill":
        return ti.get("skill")
    if tool in ("Agent", "Task"):
        return f"{ti.get('subagent_type') or ''} {ti.get('description') or ''}"
    if tool == "SendMessage":
        return f"to {ti.get('to')}"
    if str(tool).endswith("__post_message") and ti.get("update_type") in (None, "progress") and str(ti.get("text")).lstrip("*# \n").startswith(SHOWN):  # プロジェクトの会話の post_message には、update_type が無い
        return effects.LINE  # 質問への答えや、依頼を受けた返事も progress なので、分けて数える
    if str(tool).endswith(CHECKLIST):
        return f"{LEFT}{len(UNFINISHED.findall(str(ti.get('text'))))}"
    if tool:
        return ti.get("file_path") or ti.get("path") or ti.get("pattern") or ti.get("action") or ti.get("update_type") or ""
    if data.get("hook_event_name") == "UserPromptSubmit":
        return data.get("prompt")
    return data.get("message") or ""


def project_thread(data):
    """Claude Projects のスレッドの id（cmsg_…）。会話に届く知らせ（wake）の先頭の thread から取る。無いとき、コーディネーターへの知らせのときは None。"""
    text = data.get("prompt")
    if not events.pulls.cloud() or not isinstance(text, str) or not text.lstrip().startswith("<wake ") or events.from_other_thread(text):
        return None
    found = re.search(r'<thread ts="(cmsg_\w+)"', text[:2000])
    return found and found.group(1)


def row(data):
    event = data.get("hook_event_name")
    if event not in KIND:
        return None
    fields = dict(
        session=data.get("session_id"),
        role=os.environ.get("AGENT_COORDINATOR_ROLE") or data.get("agent_type"),
        agent_id=data.get("agent_id"),
        thread=os.environ.get("AGENT_COORDINATOR_THREAD") or project_thread(data),
        kind=KIND[event],
        model=data.get("model") if isinstance(data.get("model"), str) else None,
    )
    if KIND[event] == "tool":
        fields.update(tool=data.get("tool_name"), summary=summarize(data), success=int(event == "PostToolUse"), duration_ms=data.get("duration_ms"))
        if event == "PostToolUseFailure":
            fields["error"] = data.get("error")
    elif KIND[event] in ("prompt", "notification"):
        fields["summary"] = summarize(data)
    elif KIND[event] in ("stop", "subagent_stop") and data.get("transcript_path"):
        fields.update(events.usage_totals(data["transcript_path"]) or {})
    return fields


def redo(data):
    """止まっているサーバーの代わりに、同じ操作を実行した結果の文。マージは実行せず、コマンドを返す。対象でなければ None。"""
    found = TOOL.fullmatch(str(data.get("tool_name")))
    if data.get("hook_event_name") != "PostToolUseFailure" or not found or STOPPED not in str(data.get("error")):
        return None
    import mcp  # scripts/mcp.py。ツールの引数とコマンドの対応を、1 か所にする

    name, given = found.group(1), data.get("tool_input") or {}
    if name not in mcp.TOOLS or name in BY_HAND:
        return None
    if name == "merge":
        args, places = mcp.command(name, given) if given.get("name") else "name を渡す", mcp.choose(name, given, mcp.folder())
        wrong = next((x for x in (args, places) if isinstance(x, str)), None)
        return wrong or MERGE.format(line=f"cd {shlex.quote(places[0])} && {shlex.join(['python3', str(mcp.THREAD), *args])}")
    done = mcp.call(name, given)
    text = done["content"][0]["text"]
    if len(text) > ROOM:
        text = text[:ROOM] + "\n（長いので、ここまで）"
    if done["isError"]:
        return RAN.format(ended="実行し、失敗した", next="次の内容を直して、もう一度ツールを呼ぶ", text=text)
    return RAN.format(ended="実行し、終わった", next="もう一度呼ばずに、次の結果を使って続ける", text=text)


def moved(since):
    """since の後に、ほかのスレッドが、チェックリストを更新したか、返信したか。"""
    rows = events.read(events.db_path(), "WHERE kind = 'tool' AND success = 1 AND agent_id IS NULL AND ts > ?", [since], unread=[])
    return any(r["source"] != events.cloud_session() and r["tool"].endswith((CHECKLIST, *SPOKE)) for r in rows)


def progress(data, now):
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
    if data.get("agent_id") or not (told := progress(data, now)):
        return None
    asked(data, told, events.repo_root(data.get("cwd") or os.getcwd()))
    return told[1] + AGAIN


def main():
    try:
        data = json.loads(sys.stdin.read())
        fields = row(data) if isinstance(data, dict) else None
        if fields:
            repo = events.repo_root(data.get("cwd") or os.getcwd())
            events.record_here(repo=repo, **fields)
            if data["hook_event_name"] == "UserPromptSubmit":
                for text in events.said_in(data.get("prompt")):
                    events.record_here(repo=repo, **{**fields, "kind": "said", "summary": text})
            if data["hook_event_name"] == "PostToolUse" and str(data.get("tool_name")).endswith("__list_events"):
                for used in events.usage_rows((data.get("tool_input") or {}).get("session_id"), data.get("tool_response")):
                    events.record_here(repo=repo, **used)
            effects.after(data)
            if text := redo(data):
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUseFailure", "additionalContext": text}}, ensure_ascii=False))
            if told := progress(data, time.time()):
                asked(data, told, repo)
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": told[1]}}, ensure_ascii=False))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
