#!/usr/bin/env python3
"""SessionStart と UserPromptSubmit のフック。

呼び済みのルールの skill と、セッションの役割のルールの skill の今の本文が、最後の compact 以降の会話に無いとき、本文を additionalContext で入れる。
役割は、ローカルでは環境変数 AGENT_COORDINATOR_ROLE で見分ける（role.py）。会話が空から始まるとき（startup、clear）は、Claude Projects から PC で動かす会話かがまだ分からないので、コーディネーターのルールと記録は、最初の発言のときに入れる。
Claude Projects の会話では、transcript を読めないので、ルールの skill を呼んだかを、保存した操作のログ（scripts/events.py）で判断する。まだなら、呼ぶよう伝える。呼んだ後は、会話が要約されたとき（compact）と、プラグインの更新で呼んだルールの内容が変わったとき（次の発言で 1 回だけ）に、今の本文を入れる。
Claude Projects では、会話が始まった後に「守ること」（プロジェクトの指示）が変わったら、今の内容を、次の発言のときと、会話が要約されたときに渡す。
ローカルのコーディネーターの SessionStart で source が fork（背景に移した）か resume（開き直した）のときは、本文の有無に関わらず、スレッドの止まった知らせを張り直すよう伝える。
"""
import hashlib
import json
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import role as role_module
import os
import pathlib
import re
import sys

START_MESSAGE = (
    "この会話は Claude Projects の会話です。"
    "プロジェクトの会話（コーディネーター）なら Skill「agent-coordinator:coordinator-rules」と"
    "Skill「agent-coordinator:coordinator-projects」を、"
    "スレッドなら Skill「agent-coordinator:thread-rules」を、"
    "この会話でまだ呼んでいなければ、返事や作業を始める前に呼んで、そのルールと手順に従ってください。"
)

COMPACT_MESSAGE = (
    "会話が要約に置き換わりました。"
    "プロジェクトの会話（コーディネーター）なら Skill「agent-coordinator:coordinator-rules」と"
    "Skill「agent-coordinator:coordinator-projects」を、"
    "スレッドなら Skill「agent-coordinator:thread-rules」を、"
    "ルールの本文が会話に無ければ呼び直して、そのルールと手順に従ってください。"
)

LEAD_ROLE = {
    "coordinator": (
        "このセッションは、agent-coordinator のコーディネーターとして起動しています。"
        "ここまでの会話で自分で作業していても、これからは次のルールと手順に従い、作業の依頼はスレッドに渡してください。"
    ),
    "thread": (
        "このセッションは、agent-coordinator のスレッドとして起動しています。"
        "ここまでの会話のやり方より先に、次のルールに従ってください。"
    ),
}

MOVED_MESSAGE = (
    "この会話は背景に移ったか開き直したので、名前とプロセスが変わり、前に張った見張りは届きません。"
    "スレッドのツール list でスレッドを見て、working のスレッドに、メッセージ「返信先の更新：このメッセージの from を返信先にしてください」を送って、見張り（thread.py wait を Monitor で張る）を張り直してください。ほかのスレッドは、PR か報告を確かめてください。"
)

LEAD = (
    "次のルールの skill を、この会話で前に呼んでいます。"
    "会話の要約かルールの更新で、今の本文が会話にありません。"
    "今の本文を入れるので、前の本文の代わりにこれに従ってください。"
)

STANDARDS = "プロジェクトの指示の「守ること」は、この会話が始まった後に変わりました。会話にある前の内容の代わりに、次を守ってください。このことをユーザーに伝える必要はありません。"
NO_STANDARDS = "プロジェクトの指示の「守ること」は、この会話が始まった後に無くなりました。会話にある前の内容には、従わないでください。"

PLUGIN_NAME = "agent-coordinator"
COMPACTS = "_compacts"  # state に数える、この会話で見た compact の回数
SKILLS = ("coordinator-rules", "coordinator-local", "coordinator-projects", "thread-rules")
MAX_CHARS = 9000
# hook が返す追加の文脈は、10,000 文字を超えると、ファイルに保存され、先頭 2,000 文字のプレビューしか渡らない（公式文書）。
# 規則が切られないよう、記録の節は、余裕（500 文字）を残した残りに収める。
HOOK_LIMIT = 10_000
HOOK_MARGIN = 500
ROLE_SKILLS = {
    "coordinator": ("coordinator-rules", "coordinator-local"),
    "thread": ("thread-rules",),
}


def session_role(env, data):
    """ローカルのセッションの役割（coordinator・thread）を返す。Claude Projects と、役割の無いセッションでは None。"""
    if env.get("CLAUDE_CODE_PROJECTS_SESSION") == "1":
        return None
    return role_module.of(data, env)


def read_lines(transcript_path):
    """transcript の行を JSON にして返す。読めない行は飛ばす。"""
    entries = []
    try:
        with open(transcript_path, encoding="utf-8") as f:
            for line in f:
                try:
                    entries.append((line, json.loads(line)))
                except ValueError:
                    continue
    except (OSError, UnicodeDecodeError):
        return None
    return entries


def invoked_skill(entry):
    """assistant の Skill 呼び出しから、ルールの skill の名前を集める。"""
    names = set()
    if not isinstance(entry, dict):
        return names
    message = entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return names
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_use" or block.get("name") != "Skill":
            continue
        inp = block.get("input")
        skill = inp.get("skill") if isinstance(inp, dict) else None
        if not isinstance(skill, str):
            continue
        bare = skill.removeprefix(PLUGIN_NAME + ":")
        if bare in SKILLS:
            names.add(bare)
    return names


def skill_body(plugin_root, name):
    """SKILL.md の frontmatter を除いた本文と、先頭の見出し（版の印）を返す。

    本文の ${CLAUDE_PLUGIN_ROOT} は、skill を読み込んだときと同じく、プラグインのパスに置き換える。details/ へのリンクは、skill の場所が会話に無くても読めるように、絶対パスにする。
    """
    text = (plugin_root / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
    text = text.replace("${CLAUDE_PLUGIN_ROOT}", str(plugin_root))
    text = text.replace("](details/", f"]({plugin_root / 'skills' / name}/details/")
    parts = text.split("---\n", 2)
    body = parts[2].strip() if text.startswith("---\n") and len(parts) == 3 else text.strip()
    for line in body.splitlines():
        if line.startswith("# "):
            return body, line[2:].strip()
    return body, None


def state_path(env, session_id):
    if not isinstance(session_id, str) or not session_id or "/" in session_id or "\\" in session_id:
        return None
    tmp = env.get("TMPDIR") or env.get("TEMP") or env.get("TMP") or "/tmp"
    return pathlib.Path(tmp) / PLUGIN_NAME / f"{session_id}.json"


def load_state(path):
    """入れた記録 {skill 名: {"marker", "boundary"}} を返す。読めないときは空。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(path, state):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def count_boundaries(entries):
    return sum(1 for _, e in entries or [] if isinstance(e, dict) and e.get("subtype") == "compact_boundary")


def rules_read(plugin_root, data):
    """Claude Projects の会話で呼び済みの、ルールの skill の名前。ログを読めないときは空（呼ぶよう伝える側に倒す）。"""
    try:
        sys.path.insert(0, str(plugin_root / "scripts"))
        import events
        return events.rules_read(events.db_path(), data.get("session_id")) & set(SKILLS)
    except Exception:
        return set()


def refresh_text(entries, plugin_root, state=None, role=None, compact=False, read=()):
    """入れる本文の文章と、入れた skill の記録を返す。入れるものが無ければ (None, {})。

    呼び済みの skill（read は、ログで分かった物）と、役割の skill が対象。state にある同じ版の印と同じ compact の境目の skill は、入れない。
    compact=True（SessionStart の compact）では、会話の記録に、新しい compact_boundary の行が、まだ書かれていない（実機で確かめた）。
    記録にある境目の数が、state に数えた compact の回数以下なら、新しい境目は、記録の末尾にあるものとして扱い、前の本文が残っていても入れる。
    （境目の行の位置は、記録した値と実際の値が、ずれる。実機で 62 と 63 だった。位置では比べない）
    """
    state = state or {}
    invoked = {*ROLE_SKILLS.get(role, ()), *read}
    last_boundary = -1
    boundaries = 0
    for i, (_, entry) in enumerate(entries):
        invoked |= invoked_skill(entry)
        if isinstance(entry, dict) and entry.get("subtype") == "compact_boundary":
            last_boundary = i
            boundaries += 1
    compacts = state.get(COMPACTS, 0)
    if not isinstance(compacts, int):
        compacts = 0
    sections = []
    for name in SKILLS:
        if name not in invoked:
            continue
        body, marker = skill_body(plugin_root, name)
        boundary = len(entries) if compact and boundaries <= compacts else last_boundary
        after = [line for line, _ in entries[boundary + 1:]]
        if marker is None or any(marker in line for line in after):
            continue
        prev = state.get(name)
        if isinstance(prev, dict) and prev.get("marker") == marker and prev.get("boundary") == boundary:
            continue
        sections.append((name, body, marker))
    if not sections:
        return None, {}
    text = LEAD_ROLE.get(role, LEAD)
    inserted = {}
    for name, body, marker in sections:
        head = f"\n\n--- skill「{PLUGIN_NAME}:{name}」 ---\n"
        if len(text) + len(head) + len(body) <= MAX_CHARS:
            text += head + body
            inserted[name] = {"marker": marker, "boundary": boundary}
        else:
            text += f"\n\nSkill「{PLUGIN_NAME}:{name}」を呼んで、そのルールに従ってください。"
    return text, inserted


def digest(plugin_root, name):
    """ルールの本文の印。版の番号と、プラグインの場所の違いは含めない。"""
    body = skill_body(plugin_root, name)[0].replace(str(plugin_root), "")
    return hashlib.sha256(re.sub(r"（版 [\d.]+）", "", body).encode()).hexdigest()[:12]


def rules_changed(plugin_root, data, read, compact):
    """Claude Projects の会話で呼び済みのルール（read）の内容が、会話にある物と違うか。会話にある内容の印を、ログ（rules_shown）に残す。

    まだ呼んでいない会話では、始めの内容を残す（プラグインが更新されても、会話が再開するまで、Skill は前の本文を返すことがあるため）。
    残せないときは、発言のたびに渡さないように、変わっていないことにする。"""
    try:
        sys.path.insert(0, str(plugin_root / "scripts"))
        import events
        session, unread = data.get("session_id"), []
        shown = [r for r in events.read(events.db_path(), "WHERE kind = 'rules_shown'", unread=unread, own=True) if events.mine(r, session)]
        if unread:
            return False
        known = json.loads(shown[-1]["summary"]) if shown else {}
        now = {**known, **{name: digest(plugin_root, name) for name in read or (() if known else SKILLS)}}
        if now == known and not compact:
            return False
        events.record_here(repo=events.repo_root(data.get("cwd") or os.getcwd()), session=session, kind="rules_shown", summary=json.dumps(now))
        return bool(read)
    except Exception:
        return False


def events_context(plugin_root, cwd):
    """記録（events.db）から、未完のスレッドと最近の操作の要約を作る。作れないときは空文字（起動を止めない）。"""
    try:
        sys.path.insert(0, str(plugin_root / "scripts"))
        import events
        repo = events.repo_root(cwd or os.getcwd())
        return events.context_text(events.db_path(), repo)
    except Exception:
        return ""


def standards_text(plugin_root, data, compact):
    """この会話が始まった後に変わった「守ること」の文。要らないときと、読めないときは空文字。渡したことは、ログに残す。"""
    try:
        sys.path.insert(0, str(plugin_root / "scripts"))
        import events
        lines = events.standards_due(compact)
        if lines is None:
            return ""
        events.record_here(repo=events.repo_root(data.get("cwd") or os.getcwd()), session=data.get("session_id"), kind="standards_shown", summary=f"{len(lines)} 行")
        return "\n".join([STANDARDS, *lines]) if lines else NO_STANDARDS
    except Exception:
        return ""


def fit_events(events_text, used):
    """記録の節を、規則の長さ（used 文字）を引いた残りに収める。行の途中では切らない。"""
    budget = HOOK_LIMIT - HOOK_MARGIN - used - 2
    if len(events_text) <= budget:
        return events_text
    note = "\n（長いので、残りは省略。thread.py list と events で読める）"
    kept = []
    size = len(note)
    for line in events_text.splitlines():
        if size + len(line) + 1 > budget:
            break
        kept.append(line)
        size += len(line) + 1
    return "\n".join(kept) + note if kept and budget > len(note) else ""


def inject(env, raw_input, stdout, plugin_root=None):
    """終了コードを返す。常に 0。"""
    try:
        data = json.loads(raw_input)
        if not isinstance(data, dict) or data.get("agent_id"):
            return 0
        event_name = data.get("hook_event_name")
        if event_name not in ("SessionStart", "UserPromptSubmit"):
            event_name = "SessionStart"
        if plugin_root is None:
            root = env.get("CLAUDE_PLUGIN_ROOT")
            plugin_root = pathlib.Path(root) if root else pathlib.Path(__file__).resolve().parent.parent
        plugin_root = pathlib.Path(plugin_root)
        text = None
        inserted = {}
        spath = state_path(env, data.get("session_id"))
        state = load_state(spath) if spath else {}
        transcript = data.get("transcript_path")
        compact = event_name == "SessionStart" and data.get("source") == "compact"
        # 会話の再開のときは、SessionStart と UserPromptSubmit が同時に動く。両方が渡さないように、変更は発言のときだけ渡す
        told = compact or event_name == "UserPromptSubmit"
        role = session_role(env, data)
        started = event_name == "SessionStart" and data.get("source") in ("startup", "clear")  # 会話が空から始まる
        if role == "coordinator" and started:
            return 0
        entries = []
        if isinstance(transcript, str) and transcript:
            entries = read_lines(transcript)
            if entries is not None:
                text, inserted = refresh_text(entries, plugin_root, state, role, compact)
        if text is None and role and not entries:
            text, inserted = refresh_text([], plugin_root, state, role, compact)
        if role == "coordinator" and event_name == "SessionStart" and data.get("source") in ("fork", "resume"):
            text = MOVED_MESSAGE if text is None else MOVED_MESSAGE + "\n\n" + text
        if text is None and env.get("CLAUDE_CODE_PROJECTS_SESSION") == "1":
            read = set() if started else rules_read(plugin_root, data)
            # 会話の記録を読めれば、上で比べ終わっている
            changed = not entries and (told or not read) and rules_changed(plugin_root, data, read, compact)
            if compact:
                text = refresh_text([], plugin_root, read=read)[0] or COMPACT_MESSAGE
            elif not read and (event_name == "SessionStart" or not any(invoked_skill(entry) for _, entry in entries or [])):
                text = START_MESSAGE
            elif changed:
                text = refresh_text([], plugin_root, read=read)[0]
        if env.get("CLAUDE_CODE_PROJECTS_SESSION") == "1" and told and (standards := standards_text(plugin_root, data, compact)):
            text = standards if text is None else standards + "\n\n" + text
        if role == "coordinator" and (event_name == "SessionStart" or inserted and not state):
            events_text = fit_events(events_context(plugin_root, data.get("cwd")), len(text or ""))
            if events_text:
                text = events_text if text is None else text + "\n\n" + events_text
        if text is not None:
            output = {"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": text}}
            print(json.dumps(output, ensure_ascii=False), file=stdout)
        if spath and (inserted or compact):
            new = {**state, **inserted}
            if compact:
                before = state.get(COMPACTS)
                new[COMPACTS] = max(count_boundaries(entries), (before if isinstance(before, int) else 0) + 1)
            save_state(spath, new)
    except Exception:
        return 0
    return 0


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    return inject(os.environ, raw_input, sys.stdout)


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
