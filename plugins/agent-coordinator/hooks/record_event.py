#!/usr/bin/env python3
"""イベントの記録のフック（PostToolUse・PostToolUseFailure・UserPromptSubmit・Stop・SubagentStop・PreCompact・Notification）。

入力を、記録の保存先（手元はプラグインの保存場所の events.db、Claude Projects のクラウドはライブラリ）に 1 行にして足す。記録の失敗では、何も返さず、作業を止めない。
ツールの出力や、プロンプトの全文は、保存しない（要約は 200 文字まで）。失敗したときのエラーの内容と、Claude Projects で利用者が書いた発言の本文だけ、1,000 文字まで残す。
クラウドの Stop には transcript が無いので、トークンは、セッションログを取得するツール（list_events）の結果から残す。
Stop と SubagentStop では、transcript の usage から、その時点までのトークンの合計と文脈の大きさを足す（合計は累積で、差を取って使う）。
"""
import json
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import effects  # noqa: E402
import events  # noqa: E402

KIND = {
    "PostToolUse": "tool", "PostToolUseFailure": "tool", "UserPromptSubmit": "prompt",
    "Stop": "stop", "SubagentStop": "subagent_stop", "PreCompact": "compact", "Notification": "notification",
}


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
    if tool:
        return ti.get("file_path") or ti.get("path") or ti.get("pattern") or ti.get("action") or ""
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
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
