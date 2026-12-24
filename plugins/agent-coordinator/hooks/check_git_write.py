#!/usr/bin/env python3
"""PreToolUse（Bash）のフック。役割ごとに、git・gh の書き込みで、してはいけない物を止める。

コーディネーター（agent_type が agent-coordinator:coordinator）：git commit、git push、ブランチの作成。
コーディネーターは、シェルでファイルを書くのも止める（書き先が /tmp と memory と /dev の外のとき）：出力の向け先（> ・ >>）と、ファイルを変えるコマンド（tee ・ sed -i ・ truncate ・ rm ・ mv ・ cp ・ touch ・ mkdir ・ ln ・ dd of=）。ほかの道（スクリプトの中での書き込みなど）は、見ない。
スレッド（agent_type が agent-coordinator:thread か、環境変数 AGENT_COORDINATOR_ROLE=thread）：強制の push、既定のブランチへの push、gh pr merge。
Claude Projects の会話（環境変数 CLAUDE_CODE_PROJECTS_SESSION=1 で、役割の情報が入力に無いとき）：コーディネーターとスレッドを見分けられないので、
どちらもしてはいけない物だけを止める。既定のブランチへの push、強制の push（作業ブランチへの --force-with-lease は、マージ済みのブランチを作り直すときに使うので止めない）、gh での PR のマージ。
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
    "マージは、スレッドの道具 merge（thread.py merge）で行ってください。"
)
THREAD_MESSAGE = (
    "スレッドは、main へのマージと push、強制の push をしません。"
    "作業ブランチに push して PR を開き、コーディネーターに返信してください。"
    "main に入れるのはコーディネーターです。"
)

PROJECTS_MESSAGE = (
    "Claude Projects の会話では、main への push、強制の push、gh でのマージをしません。"
    "作業ブランチに push して PR を開いてください。マージは、利用者の承認のあとに、道具 merge に PR の URL と approved を渡して行ってください（どのリポジトリの PR もマージできます）。利用者に、GitHub での操作を頼む必要はありません。"
)
GH_MERGE_PATH = re.compile(r"(^|/)pulls/\d+/(merge|ccr/auto_merge)/?$")

HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1([^\n]*)\n(.*?)(?:\n[ \t]*\2(?=\n|$)|\Z)", re.S)
SHELL_BEFORE = re.compile(r"(^|[\s;|&/])(ba|z|da)?sh(\s+-\S*)*\s*$")  # 中身を、シェルのコマンドとして動かす呼び方
UNSHARED_REMOTE = re.compile(r"^(/|\.|~|file://)|\.wiki(\.git)?/?$")  # 手元のフォルダと、GitHub の wiki（PR が無い）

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


def thread_push_blocked(args, cwd, current=None):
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
    return (current or run_git(cwd, "symbolic-ref", "--short", "HEAD")) in defaults


def projects_parts(command):
    """コマンドの区切り。引用符の中とヒアドキュメントの中は、コマンドではなく文章なので、分けない（文書やコミットの文に書いた git push で止めない）。"""
    command = HEREDOC.sub(lambda m: m.group(0) if SHELL_BEFORE.search(command[:m.start()].rsplit("\n", 1)[-1]) else m.group(3) + "\n", command)
    parts, part, quote, k = [], "", None, 0
    while k < len(command):
        c = command[k]
        if c == "\\" and quote != "'":
            part += command[k:k + 2]
            k += 2
            continue
        if quote:
            quote = None if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c == "#" and (not part or part[-1].isspace()):  # コメント。行の終わりまで読まない
            k = command.find("\n", k) if "\n" in command[k:] else len(command)
            continue
        elif c in ";|\n" or (c == "&" and command[k + 1:k + 2] != ">" and not part.endswith(">")):
            parts.append(part)
            part = ""
            k += 2 if command[k:k + 2] in ("&&", "||") else 1
            continue
        part += c
        k += 1
    if quote:  # 引用符が閉じていない。読み違えて見逃さないよう、文字だけで分ける
        return SPLIT.split(command)
    found = []
    for part in [*parts, part]:
        try:
            tokens = shlex.split(part)
        except ValueError:
            tokens = []
        script = next((tokens[k + 1] for k, a in enumerate(tokens[:-1]) if k and re.fullmatch(r"-[a-z]*c", a)), None) if tokens and re.fullmatch(r"(.*/)?(ba|z|da)?sh", tokens[0]) else None
        found += projects_parts(script) if script else [part]
    return found


def switched_to(rest, cwd):
    """git checkout ・ git switch が移る先のブランチ。ブランチを移らない呼び方なら None。"""
    if rest[0] not in ("checkout", "switch") or "--" in rest:
        return None
    for k, a in enumerate(rest[:-1]):
        if a in ("-b", "-B", "-c", "-C", "--create", "--force-create"):
            return rest[k + 1]
    names = [a for a in rest[1:] if not a.startswith("-")]
    if len(names) != 1:
        return None
    known = rest[0] == "switch" or any(run_git(cwd, "rev-parse", "--verify", "--quiet", ref + names[0]) for ref in ("refs/heads/", "refs/remotes/origin/"))
    return names[0] if known else None  # git checkout <ファイル> は、ブランチを移らない


def projects_push_blocked(args, cwd, current=None):
    """作業ブランチへの --force-with-lease のほかは、スレッドと同じ物を止める。既定のブランチも無い空のリポジトリへの最初の push は、PR を開けないので止めない。"""
    if "--dry-run" in args or "-n" in args:
        return False
    positional = [a for a in args if not a.startswith("-")]
    if "--tags" in args and len(positional) < 2:  # タグだけを送る
        return False
    lease = any(a.startswith("--force-with-lease") for a in args)
    if not thread_push_blocked([a for a in args if not a.startswith("--force-with-lease") and not (lease and a == "--force-if-includes")], cwd, current):
        return False
    remote = positional[0] if positional else "origin"
    if UNSHARED_REMOTE.search(run_git(cwd, "config", "--get", f"remote.{remote}.url") or remote):
        return False
    return run_git(cwd, "ls-remote", "--heads", remote) != ""


def gh_merges(rest):
    """gh pr merge か、gh api で PR をマージする（自動のマージを入れる）呼び方か。"""
    if rest[:2] == ["pr", "merge"]:
        return True
    if rest[0] != "api" or not any(GH_MERGE_PATH.search(a.split("?", 1)[0]) for a in rest[1:]):
        return False
    for k, a in enumerate(rest):
        if a in ("-X", "--method"):
            return rest[k + 1:k + 2] != [] and rest[k + 1].upper() == "PUT"
        if a.startswith("--method=") or (a.startswith("-X") and len(a) > 2):
            return a.split("=", 1)[-1].removeprefix("-X").upper() == "PUT"
    return False


start_sweep = role_module.start_sweep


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
        if role is None and env.get("CLAUDE_CODE_PROJECTS_SESSION") == "1":
            role = "projects"
        if role is None or not isinstance(command, str):
            return None
        base = data.get("cwd") if isinstance(data.get("cwd"), str) else None
        current = {}  # この 1 つのコマンドの中で移ったブランチ（フォルダごと）
        for part in projects_parts(command) if role == "projects" else SPLIT.split(command):
            try:
                tokens = shlex.split(part)
            except ValueError:
                continue
            if role == "coordinator" and any(not coordinator_may_write(target, base) for target in shell_write_targets(part, tokens)):
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": WRITE_MESSAGE}}
            if role == "projects" and tokens[:1] == ["cd"] and len(tokens) == 2:
                base = os.path.join(base or "", os.path.expanduser(tokens[1]))  # 会話の作業フォルダは、リポジトリの外のことが多い
                continue
            parsed = git_command(tokens)
            if not parsed:
                continue
            tool, directory, rest = parsed
            if not rest:
                continue
            if role == "coordinator":
                blocked = tool == "git" and coordinator_blocked(rest[0], rest[1:])
                message = COORDINATOR_MESSAGE
            elif role == "projects":
                cwd = os.path.join(base, directory) if base and directory else (directory or base)
                blocked = gh_merges(rest) if tool == "gh" else rest[0] == "push" and projects_push_blocked(rest[1:], cwd, current.get(cwd))
                message = PROJECTS_MESSAGE
                branch = switched_to(rest, cwd) if tool == "git" else None
                if branch:
                    current[cwd] = branch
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
    import utf8  # Windows でも、UTF-8 で読み書きする

    utf8.use()
    sys.exit(main())
