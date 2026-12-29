#!/usr/bin/env python3
"""PR に検証が必要かを判定し、コミットのステータス「検証」に書く（.github/workflows/verify.yml が呼ぶ）。

プラグインの中身が、main と同じか、この PR で合格したコミットと同じなら、合格にする。それ以外は、検証待ちにする。
使い方：python3 scripts/verify_state.py <比べるブランチ> <コミット>
"""
import json
import os
import subprocess
import sys

NAME, PLUGIN = "検証", "plugins/agent-coordinator"


def out(*args):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


def state(base, head, tree, passed):
    """tree(コミット) はプラグインの中身の id、passed(コミット) は検証に合格したか。戻り値: (状態, 説明)"""
    start = out("git", "merge-base", base, head)
    if tree(head) in (tree(start), tree(base)):
        return "success", "プラグインの変更なし"
    if any(tree(c) == tree(head) and passed(c) for c in out("git", "rev-list", f"{base}..{head}").split()):
        return "success", "検証に合格した内容と同じ"
    return "pending", "検証が必要（docs/VERIFY.md）"


def main(base, head):
    repo = f"repos/{os.environ['GITHUB_REPOSITORY']}"

    def passed(commit):
        found = json.loads(out("gh", "api", f"{repo}/commits/{commit}/status"))["statuses"]
        return any(s["context"] == NAME and s["state"] == "success" for s in found)

    result, why = state(base, head, lambda c: out("git", "rev-parse", f"{c}:{PLUGIN}"), passed)
    out("gh", "api", f"{repo}/statuses/{head}", "-f", f"context={NAME}", "-f", f"state={result}", "-f", f"description={why}")
    print(result, why)


if __name__ == "__main__":
    main(*sys.argv[1:])
