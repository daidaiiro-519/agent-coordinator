#!/usr/bin/env python3
"""PreToolUse（Bash）のフック。役割ごとに、git・gh の書き込みで、してはいけない物を止める。

コーディネーター（agent_type が agent-coordinator:coordinator）：git commit、git push、ブランチの作成。
コーディネーターは、シェルでファイルを書くのも止める（書き先が /tmp と memory と /dev の外のとき）：出力の向け先（> ・ >>）と、ファイルを変えるコマンド（tee ・ sed -i ・ truncate ・ rm ・ mv ・ cp ・ touch ・ mkdir ・ ln ・ dd of=）。ほかの道（スクリプトの中での書き込みなど）は、見ない。
スレッド（agent_type が agent-coordinator:thread か、環境変数 AGENT_COORDINATOR_ROLE=thread）：強制の push、既定のブランチへの push、gh pr merge。
command は、&& || ; | 改行で分け、shlex で読む。先頭の環境変数の代入と、git -C <dir>・git -c k=v は飛ばして見る。読めないときは止めない。
"""
import json
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import role
role_module = role
import os
import pathlib
import re
import shlex
import subprocess
import sys

PLUGIN_NAME = "agent-coordinator"

COORDINATOR_MESSAGE = (
    "コーディネーターは、コミット・push・ブランチの作成をしません"
    "（リポジトリへの書き込みは作業なので、スレッドに渡します）。"
    "マージは thread.py merge で行ってください。"
)
THREAD_MESSAGE = (
    "スレッドは、main へのマージと push、強制の push をしません。"
    "作業ブランチに push して PR を開き、コーディネーターに返信してください。"
    "main に入れるのはコーディネーターです。"
)

SPLIT = re.compile(r"&&|\|\||;|\||\n")
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
BRANCH_OTHER = {"-d", "-D", "--delete", "-m", "-M", "--move", "-l", "--list", "--show-current", "-a", "--all", "-r", "--remotes",
                "--contains", "--merged", "--no-merged", "--no-contains", "-u", "--unset-upstream", "--edit-description"}
FIXED_DEFAULTS = {"main", "master"}


WRITE_MESSAGE = (
    "コーディネーターが書くのは、memory の要点と、/tmp の下の承認画面だけです。"
    "ほかのファイルを書くことは作業なので、スレッドに渡してください。"
)
WRITE_OPERATORS = {">", ">>", ">|", "&>", "&>>"}
MEMORY_PATH = re.compile(r"(^|/)\.claude/projects/[^/]+/memory(/|$)")
ALL_ARGS = {"tee", "rm", "touch", "mkdir", "truncate", "ln", "mv", "cp"}  # オプションでない語が、どれも書き先（か、変える元）のコマンド


def redirect_targets(part):
    """出力の向け先（> ・ >> ・ >| ・ &>）のファイル。引用符の中の > は、向け先ではない。"""
    lexer = shlex.shlex(part, posix=False, punctuation_chars=True)
    lexer.whitespace_split = False
    try:
        tokens = list(lexer)
    except ValueError:
        return []
    targets = []
    for k, token in enumerate(tokens[:-1]):
        if token in WRITE_OPERATORS or (token == ">&" and not re.fullmatch(r"\d+|-", tokens[k + 1])):
            targets.append(tokens[k + 1].strip("'\""))
    return targets


def shell_write_targets(part, tokens):
    """シェルのコマンドの 1 区切りが、書き込む先のファイル。"""
    targets = redirect_targets(part)
    i = 0
    while i < len(tokens) and ASSIGN.match(tokens[i]):
        i += 1
    words = tokens[i:]
    if not words:
        return targets
    name, args = os.path.basename(words[0]), words[1:]
    plain = [a for a in args if not a.startswith("-")]
    if name in ALL_ARGS:
        if name == "truncate":
            plain = [a for k, a in enumerate(args) if not a.startswith("-") and not (k and args[k - 1] in ("-s", "--size", "-r", "--reference"))]
        targets += plain
    elif name == "sed" and any(a.startswith("-i") or a.startswith("--in-place") for a in args):
        targets += plain[1:] if not any(a in ("-e", "-f") for a in args) else plain
    elif name == "dd":
        targets += [a[3:] for a in args if a.startswith("of=")]
    return targets


def coordinator_may_write(target, base):
    path = os.path.normpath(os.path.join(base or "", os.path.expanduser(target))).replace("\\", "/")
    return path == "/tmp" or path.startswith(("/tmp/", "/dev/")) or bool(MEMORY_PATH.search(path))


def role_of(env, data):
    return role.of(data, env)


def git_command(tokens):
    """先頭の環境変数の代入と git -C・-c を飛ばして、(コマンド, ディレクトリの指定, 残りの語) を返す。git でも gh でもなければ None。"""
    i = 0
    while i < len(tokens) and ASSIGN.match(tokens[i]):
        i += 1
    tokens = tokens[i:]
    if not tokens:
        return None
    if tokens[0] == "gh":
        return "gh", None, tokens[1:]
    if tokens[0] != "git":
        return None
    directory = None
    i = 1
    while i < len(tokens):
        if tokens[i] == "-C" and i + 1 < len(tokens):
            directory = tokens[i + 1]
            i += 2
        elif tokens[i] == "-c" and i + 1 < len(tokens):
            i += 2
        else:
            break
    return "git", directory, tokens[i:]


def coordinator_blocked(sub, args):
    if sub in ("commit", "push"):
        return True
    if sub == "checkout":
        return any(a in ("-b", "-B") for a in args)
    if sub == "switch":
        return any(a in ("-c", "-C", "--create", "--force-create") for a in args)
    if sub == "branch":
        if any(a in BRANCH_OTHER for a in args):
            return False
        return any(not a.startswith("-") for a in args)
    return False


def run_git(cwd, *args):
    try:
        r = subprocess.run(["git", *args], cwd=cwd or None, capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def default_branches(cwd):
    names = set(FIXED_DEFAULTS)
    ref = run_git(cwd, "symbolic-ref", "refs/remotes/origin/HEAD")
    if ref and ref.startswith("refs/remotes/origin/"):
        names.add(ref[len("refs/remotes/origin/"):])
    return names


def thread_push_blocked(args, cwd):
    flags = [a for a in args if a.startswith("-")]
    for a in flags:
        if a in ("-f", "--force", "--force-if-includes") or a.startswith("--force-with-lease"):
            return True
        if not a.startswith("--") and "f" in a[1:]:
            return True
    positional = [a for a in args if not a.startswith("-")]
    refspecs = positional[1:]
    if any(r.startswith("+") for r in refspecs):
        return True
    defaults = default_branches(cwd)
    targets = []
    for r in refspecs:
        if r == "HEAD":
            continue
        dest = r.split(":", 1)[1] if ":" in r else r
        targets.append(dest.removeprefix("refs/heads/"))
    if targets:
        return any(t in defaults for t in targets)
    return run_git(cwd, "symbolic-ref", "--short", "HEAD") in defaults


THREAD = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "thread.py"


def start_sweep(cwd, session=None, popen=subprocess.Popen, env=None):
    """Codex のコーディネーターが決まったとき（そのセッションが、初めて thread.py を呼ぶとき）に、終わったスレッドの片づけ（thread.py sweep）を、待たずに始める。
    Claude Code は、SessionStart の hook（sweep_on_start.py）が行う。Codex は、始まった時点ではコーディネーターか分からないので、ここで行う。
    同じセッションが、thread.py を同時に 2 本呼んでも、片づけは 1 回だけ始める（セッションごとの印のファイルを、先に作れた方だけが始める）。失敗しても、コマンドを止めない。"""
    try:
        if not isinstance(cwd, str) or not cwd:
            return
        if isinstance(session, str) and session:
            mark = role_module.record_paths("sweep-" + re.sub(r"[^A-Za-z0-9_.-]", "_", session), env)[1]
            mark.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                os.close(os.open(mark, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                return
        popen([sys.executable, str(THREAD), "sweep"], cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:  # 片づけを始められなくても、このあとの止める判定は続ける
        pass


def decide(env, raw_input):
    """止めるときは、PreToolUse の deny を表す辞書を返す。止めないときは None。"""
    try:
        data = json.loads(raw_input)
        if not isinstance(data, dict) or data.get("tool_name") != "Bash":
            return None
        tool_input = data.get("tool_input")
        command = tool_input.get("command") if isinstance(tool_input, dict) else None
        if role_module.remember_from_command(data, env):
            start_sweep(data.get("cwd"), data.get("session_id"), env=env)
        role = role_of(env, data)
        if role is None or not isinstance(command, str):
            return None
        base = data.get("cwd") if isinstance(data.get("cwd"), str) else None
        for part in SPLIT.split(command):
            try:
                tokens = shlex.split(part)
            except ValueError:
                continue
            if role == "coordinator" and any(not coordinator_may_write(target, base) for target in shell_write_targets(part, tokens)):
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": WRITE_MESSAGE}}
            parsed = git_command(tokens)
            if not parsed:
                continue
            tool, directory, rest = parsed
            if not rest:
                continue
            if role == "coordinator":
                blocked = tool == "git" and coordinator_blocked(rest[0], rest[1:])
                message = COORDINATOR_MESSAGE
            else:
                cwd = os.path.join(base, directory) if base and directory else (directory or base)
                if tool == "gh":
                    blocked = rest[:2] == ["pr", "merge"]
                else:
                    blocked = rest[0] == "push" and thread_push_blocked(rest[1:], cwd)
                message = THREAD_MESSAGE
            if blocked:
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": message}}
    except Exception:
        return None
    return None


def main():
    try:
        raw_input = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return 0
    result = decide(os.environ, raw_input)
    if result:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
