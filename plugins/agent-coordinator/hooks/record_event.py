#!/usr/bin/env python3
"""イベントの記録のフック（PostToolUse・PostToolUseFailure・UserPromptSubmit・Stop・SubagentStop・PreCompact・Notification）。

入力を、プラグインの保存場所の events.db に 1 行にして足す。記録の失敗では、何も返さず、作業を止めない。
ツールの出力や、プロンプトの全文は、保存しない（要約は 200 文字まで）。
Stop と SubagentStop では、transcript の usage から、その時点までのトークンの合計と文脈の大きさを足す（合計は累積で、差を取って使う）。
"""
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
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


def row(data):
    event = data.get("hook_event_name")
    if event not in KIND:
        return None
    fields = dict(
        session=data.get("session_id"),
        role=os.environ.get("AGENT_COORDINATOR_ROLE") or data.get("agent_type"),
        agent_id=data.get("agent_id"),
        thread=os.environ.get("AGENT_COORDINATOR_THREAD") or None,
        kind=KIND[event],
        model=data.get("model") if isinstance(data.get("model"), str) else None,
    )
    if KIND[event] == "tool":
        fields.update(tool=data.get("tool_name"), summary=summarize(data), success=int(event == "PostToolUse"), duration_ms=data.get("duration_ms"))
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
            events.record(events.db_path(), repo=events.repo_root(data.get("cwd") or os.getcwd()), **fields)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
