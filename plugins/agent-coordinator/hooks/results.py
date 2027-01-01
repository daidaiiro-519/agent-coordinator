"""Claude Projects で、スレッドの結果と、ユーザーの判断待ちを、プロジェクトの会話で伝え忘れないようにする。

標準の動作では、ユーザーの最後の発言から時間がたつと、コーディネーターは不在とみなして、知らせを後でまとめる。ページやカードの操作は発言に数えられないので、操作した直後の結果も届かない。
- 届いたとき（UserPromptSubmit）：結果、受け入れ待ち、判断待ちの知らせを、ログに保存する（record_event.py が呼ぶ）。
- 伝えずに終えるとき（no_reply_needed）：まだ伝えていない物があれば止め、今すぐ伝えるよう渡す（check_notices.py が呼ぶ）。「後で伝える」では通さない。「伝える必要が無い」は、1 回だけ確かめて通す。
伝えたかは、投稿とカードに含まれるスレッドの id で見る。id の無い投稿は、知らせが届いた後の、同じ応答の物だけを数える。文の内容は判断しない。"""
import json
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import events  # noqa: E402
from progress import SILENT, SPOKE  # noqa: E402

KINDS = {"result": "結果", "ready": "承認か受け入れを待っている", "needs_you": "ユーザーの答えを待っている"}
HOLD = "holding_updates"  # 「後で伝える」の理由
KEEP_SECONDS, TALK_SECONDS, ASK_MAX, SHORT = 86400, 300, 3, 10
TELL = """まだユーザーに伝えていない物がある。
{list}
最後の発言から時間がたっていても、後でまとめずに、今すぐ伝える（ページやカードでの操作は、発言の時刻に数えられない）。次に、ツール post_message で、スレッドへのリンク（#スレッドの id）と内容を短く書き、notify を true にして送る。
ユーザーがそのスレッドで直接やり取りしていて、もう読んでいるときと、同じ内容をもう伝えたときだけは、送らない。そのときは、reason を holding_updates 以外にして、もう一度この操作を行う。"""


def arrived(data):
    """届いた知らせが、スレッドの結果か判断待ちなら、ログに足す行。ほかは None。"""
    text = str(data.get("prompt") or "")
    if data.get("hook_event_name") != "UserPromptSubmit" or not text.lstrip().startswith(('<wake reason="thread-activity"', '<wake reason="project-activity"')):
        return None
    kind, thread = re.findall(r"Update type: (\w+)", text)[-1:], re.search(r'<thread ts="(cmsg_\w+)"|thread_id=(cmsg_\w+)', text)  # 種類は、本文より後の注記にある
    return dict(kind="result_in", tool=kind[0], summary=thread[1] or thread[2]) if kind and kind[0] in KINDS and thread else None


def short(thread):
    return thread[-SHORT:]


def ids(given):
    """投稿に含まれる、スレッドとカードの id（ログの要約に入るように、終わりの部分だけ）。どの結果を伝えたかを見るために、ログに残す。"""
    return " ".join(dict.fromkeys(short(x) for x in re.findall(r"cmsg_\w+", json.dumps({k: v for k, v in given.items() if k != "in_reply_to"}, ensure_ascii=False))))


def untold(now):
    """まだ伝えていない知らせ。[(知らせの行, その後に止めた回数)]"""
    rows = [r for r in events.read(events.db_path(), "WHERE kind IN ('result_in', 'result_ask', 'prompt', 'tool') AND agent_id IS NULL AND ts > ?", [now - KEEP_SECONDS], own=True) if r["source"] in (None, events.cloud_session())]
    found = {}
    for r in rows:
        tool, text = str(r["tool"]), str(r["summary"])
        if r["kind"] == "result_in":
            found.pop(text, None)  # 同じスレッドの新しい知らせで、置き換える
            found[text] = [r, 0, True]
        elif r["kind"] == "prompt":
            for x in found.values():
                x[2] = False  # 次の知らせが届いた。id の無い投稿は、どちらの物か分からない
        elif r["kind"] == "result_ask":
            for x in (found[t] for t in found if short(t) in text.split()):
                x[1] += 1
        elif r["success"] == 1 and tool.endswith(SPOKE):
            named = [t for t in found if short(t) in text.split()]
            for t in named or ([] if text and text != "None" else [t for t, x in found.items() if x[2]]):
                del found[t]
        elif r["success"] == 1 and tool.endswith(SILENT):
            found = {t: x for t, x in found.items() if text == HOLD and x[1] < ASK_MAX}  # 伝える必要が無いと判断した
    return [(r, n) for r, n, _ in found.values()]


def talking(thread, since):
    """知らせの直前に、ユーザーがそのスレッドに直接書いていたか。"""
    return any(since - TALK_SECONDS < r["ts"] <= since for r in events.read(events.db_path(), "WHERE kind = 'said' AND thread = ? AND ts > ?", [thread, since - TALK_SECONDS], unread=[]))


def before_silence(data, now):
    """伝えていない物があるときに、止めて渡す文。無ければ None。"""
    if data.get("agent_id") or not events.pulls.cloud() or not str(data.get("tool_name")).endswith(SILENT):
        return None
    hold = (data.get("tool_input") or {}).get("reason") == HOLD
    left = [r for r, n in untold(now) if (n < ASK_MAX if hold else not n and not talking(r["summary"], r["ts"]))]
    if not left:
        return None
    events.record_here(repo=events.repo_root(data.get("cwd") or os.getcwd()), session=data.get("session_id"), role="coordinator", kind="result_ask", tool=data.get("tool_name"), summary=" ".join(short(r["summary"]) for r in left))
    return TELL.format(list="\n".join(f"- スレッド {r['summary']}：{KINDS[r['tool']]}" for r in left))
