#!/usr/bin/env python3
"""ローカルの Claude Code で、コーディネーターを使う準備をする。コマンド /agent-coordinator:setup（commands/setup.md）が呼ぶ。

必要なコマンドを確かめ、リポジトリの .claude/settings.local.json に設定を足し、そのファイルを Git の対象から外す。前からある設定は変えない。何回実行しても、同じ結果になる。
"""
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "hooks"))
import utf8

FILE = ".claude/settings.local.json"
NEEDED = {  # コマンド: (名前, {OS: 入れ方}, 説明のページ)
    "git": ("Git", {"Darwin": "brew install git", "Windows": "winget install --id Git.Git -e"}, "https://git-scm.com/downloads"),
    "uv": ("uv", {"Darwin": "brew install uv", "Windows": "winget install --id astral-sh.uv -e", "Linux": "curl -LsSf https://astral.sh/uv/install.sh | sh"}, "https://docs.astral.sh/uv/getting-started/installation/"),
    "gh": ("GitHub CLI（gh）", {"Darwin": "brew install gh", "Windows": "winget install --id GitHub.cli -e"}, "https://cli.github.com/"),
}
AGAIN = ["", "✗ の項目を直してから、もう一度 /agent-coordinator:setup を実行してください。"]


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def missing():
    """足りない物の、名前と入れ方。"""
    found = []
    if sys.version_info < (3, 11):
        found.append(f"Python 3.11以上がありません（今は {platform.python_version()}）。入れ方：https://www.python.org/downloads/")
    for command, (name, ways, page) in NEEDED.items():
        if not shutil.which(command):
            way = ways.get(platform.system())
            found.append(f"{name} がありません。入れ方：" + (f"`{way}`（{page}）" if way else page))
    if shutil.which("gh") and subprocess.run(["gh", "auth", "token"], capture_output=True).returncode:
        found.append("GitHub CLI（gh）にサインインしていません。`gh auth login` を実行してください")
    return found


def save(root):
    """設定を足す。(結果の文, 保存できたか)"""
    path = root / FILE
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
        env = settings.setdefault("env", {})
        env.items
    except (ValueError, AttributeError):
        return f"✗ `{FILE}` を JSON として読めないため、変えていません。書き方を直してから、もう一度実行してください", False
    wanted = {"AGENT_COORDINATOR_ROLE": "coordinator", "CLAUDE_CODE_TASK_LIST_ID": root.name, "CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"}
    new = {k: v for k, v in wanted.items() if k not in env}
    if env.get("AGENT_COORDINATOR_ROLE", "coordinator") != "coordinator":
        return f"✗ `{FILE}` の `AGENT_COORDINATOR_ROLE` が、コーディネーターを使わない値になっているため、変えていません。使うなら、`coordinator` に書き換えてください", True
    if not new:
        return f"✓ 設定は、`{FILE}` に保存済みです", True
    env.update(new)
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return f"✓ 設定を `{FILE}` に保存しました", True


def ignore(root):
    """設定のファイルを、Git の対象から外す。"""
    if git("ls-files", "--error-unmatch", FILE, cwd=root).returncode == 0:
        return f"✗ `{FILE}` は、すでにコミットされています。このままでは、リポジトリを使う全員がコーディネーターになります。`git rm --cached {FILE}` で外してから、もう一度実行してください"
    if git("check-ignore", "-q", FILE, cwd=root).returncode == 0:
        return "✓ 設定は、Git の対象から外れています"
    path = root / ".gitignore"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(text + ("" if not text or text.endswith("\n") else "\n") + FILE + "\n", encoding="utf-8")
    return "✓ 設定を Git の対象から外しました（`.gitignore` に1行を足しました）"


def main():
    if os.environ.get("CLAUDE_CODE_PROJECTS_SESSION") == "1":
        return ["Claude Projects では、準備は要りません。そのまま依頼してください。"]
    lacks = [f"✗ {x}" for x in missing()]
    top = shutil.which("git") and git("rev-parse", "--show-toplevel")
    if not top or top.returncode:
        return lacks + (["✗ ここは Git のリポジトリではないため、設定を保存していません。使うリポジトリのフォルダで `claude` を起動してください"] if top else []) + AGAIN
    root = pathlib.Path(top.stdout.strip())
    said, saved = save(root)
    lines = lacks or ["✓ 必要なコマンドがそろっています"]
    lines += [said] + ([ignore(root)] if saved else [])
    if any(x.startswith("✗") for x in lines):
        return lines + AGAIN
    return lines + ["", "準備ができました。Claude Code を開き直して、依頼してください。"]


if __name__ == "__main__":
    utf8.use()
    print("\n".join(main()))
