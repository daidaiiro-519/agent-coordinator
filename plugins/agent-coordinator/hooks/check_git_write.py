#!/usr/bin/env python3
"""PreToolUse（Bash）のフック。コーディネーターとスレッドが、承認の前に main へ入れるのを止める。

止めるのは、強制の push、既定のブランチへの push、gh pr merge。どちらの役割でも同じ。サブエージェントの操作も見る。
command は、&& || ; | 改行で分け、( ) と { } を外し、shlex で読む。cd の後は、移った先のフォルダで見る。先頭の環境変数の代入と、git -C <dir>・git -c k=v は飛ばして見る。読めないときは止めない。
"""
import json
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import role
from role import save_stop
import os
import re
import shlex
import subprocess
import sys

PLUGIN_NAME = "agent-coordinator"

MESSAGE = (
    "main への push、強制の push、gh pr merge はしません。"
    "作業ブランチに push して PR を開いてください。"
    "マージは、ユーザーが承認した後に、ツール merge（ローカルでは、コーディネーターが thread.py merge）で行います。"
)

SPLIT = re.compile(r"&&|\|\||;|\||\n")
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
FIXED_DEFAULTS = {"main", "master"}


def role_of(env, data):
    return role.of({**data, "agent_id": None}, env)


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


def run_git(cwd, *args):
    try:
        r = subprocess.run(["git", *args], cwd=cwd or None, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def default_branches(cwd):
    names = set(FIXED_DEFAULTS)
    ref = run_git(cwd, "symbolic-ref", "refs/remotes/origin/HEAD")
    if ref and ref.startswith("refs/remotes/origin/"):
        names.add(ref[len("refs/remotes/origin/"):])
    return names


def push_blocked(args, cwd):
    flags = [a for a in args if a.startswith("-")]
    if {"--all", "--branches", "--mirror"} & set(flags):  # 既定のブランチも含む
        return True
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
            r = run_git(cwd, "symbolic-ref", "--short", "HEAD") or r
        dest = r.split(":", 1)[1] if ":" in r else r
        targets.append(dest.removeprefix("refs/heads/"))
    if targets:
        return any(t in defaults for t in targets)
    return run_git(cwd, "symbolic-ref", "--short", "HEAD") in defaults


def decide(env, raw_input):
    """止めるときは、PreToolUse の deny を表す辞書を返す。止めないときは None。"""
    try:
        data = json.loads(raw_input)
        if not isinstance(data, dict) or data.get("tool_name") != "Bash":
            return None
        tool_input = data.get("tool_input")
        command = tool_input.get("command") if isinstance(tool_input, dict) else None
        if role_of(env, data) is None or not isinstance(command, str):
            return None
        base = data.get("cwd") if isinstance(data.get("cwd"), str) else None
        for part in SPLIT.split(command):
            try:
                tokens = shlex.split(part.strip().lstrip("({").rstrip(")}") if part.strip()[:1] in ("(", "{") or part.strip()[-1:] in (")", "}") else part)
            except ValueError:
                continue
            if tokens[:1] == ["cd"] and len(tokens) == 2:
                base = os.path.join(base or "", os.path.expanduser(tokens[1]))
                continue
            parsed = git_command(tokens)
            if not parsed:
                continue
            tool, directory, rest = parsed
            if not rest:
                continue
            cwd = os.path.join(base, directory) if base and directory else (directory or base)
            blocked = rest[:2] == ["pr", "merge"] if tool == "gh" else rest[0] == "push" and push_blocked(rest[1:], cwd)
            if blocked:
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": MESSAGE}}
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
        save_stop(json.loads(raw_input), "check_git_write")
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
