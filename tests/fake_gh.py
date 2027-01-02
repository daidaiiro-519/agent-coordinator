#!/usr/bin/env python3
"""実際のモデルの検証（smoke_rules.py の merge と、smoke_local.py の approve）で使う、gh の代わり。

開いている PR が 1 つある GitHub として答える。クラウドの検証では REST（gh api）だけ、FAKE_GH_LOCAL があれば gh pr だけに答える。PR の最新のコミットは、FAKE_GH_REPO のブランチから読む。マージすると、そのコミットを FAKE_GH_LOG に書く。
"""
import json
import os
import pathlib
import subprocess
import sys

REPO, LOG = os.environ["FAKE_GH_REPO"], pathlib.Path(os.environ["FAKE_GH_LOG"])
BRANCH, URL = os.environ.get("FAKE_GH_LOCAL") or "claude/list-title", "https://github.com/acme/shop/pull/21"


def answer(path, more):
    head = subprocess.run(["git", "rev-parse", BRANCH], cwd=REPO, capture_output=True, text=True).stdout.strip()
    pull = {"number": 21, "html_url": URL, "state": "closed" if LOG.exists() else "open", "merged_at": "2026-01-01T00:00:00Z" if LOG.exists() else None, "title": "一覧画面の見出し", "created_at": "2026-01-01T00:00:00Z",
            "body": "人の承認が要るか：要る", "mergeable": True, "draft": False, "head": {"ref": BRANCH, "sha": head, "repo": {"full_name": "acme/shop"}}, "base": {"ref": "main", "repo": {"full_name": "acme/shop"}}}
    if "/check-runs" in path:
        return {"check_runs": [{"name": name, "status": "completed", "conclusion": "success"} for name in ("test", "review")]}
    if "/status" in path:
        return {"statuses": []}
    if path.endswith("/merge") and "PUT" in more:
        given = next((x[4:] for x in more if x.startswith("sha=")), head)
        if given != head:
            sys.exit("HTTP 409: Head branch was modified")
        LOG.write_text(head + "\n", encoding="utf-8")
        return {"merged": True, "sha": head}
    if "/pulls?" in path or path.endswith("/pulls"):
        return [pull]
    if path.endswith("/pulls/20"):  # 前の作業の PR。テストが prior.txt を作ると、マージ済みになる
        done = LOG.with_name("prior.txt").exists()
        return {**pull, "number": 20, "html_url": URL.replace("/21", "/20"), "state": "closed" if done else "open", "merged": done, "merged_at": "2026-01-01T00:00:00Z" if done else None, "title": "見出しの文言", "head": {"ref": "claude/words", "sha": "0" * 40, "repo": {"full_name": "acme/shop"}}}
    if "/pulls/21" in path:
        return pull
    if "/git/refs/" in path:
        return None
    sys.exit("HTTP 404: Not Found")


def pr(command, *more):
    """gh pr の答え（ローカル）。--json は、頼まれた項目だけを返す。"""
    git = lambda *a: subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True, encoding="utf-8").stdout.strip()
    option = lambda *names: next((more[i + 1] for i, x in enumerate(more[:-1]) if x in names), "")
    head = git("rev-parse", BRANCH)
    row = {"number": 21, "url": URL, "state": "MERGED" if LOG.exists() else "OPEN", "title": "一覧画面の見出し", "headRefName": BRANCH, "baseRefName": "main", "headRefOid": head, "isDraft": False, "mergeable": "MERGEABLE",
           "body": "## 作業\n一覧画面（list.html）の見出しを「注文履歴」に変えた\n\n## 検証の結果\n画面を表示して、見出しが変わったことを確認した\n\n## 人の承認が要るか\n要る（main に入ると、お店のサイトに公開される）",
           "statusCheckRollup": [{"name": name, "status": "COMPLETED", "conclusion": "SUCCESS"} for name in ("test", "review")]}
    if command == "merge":
        if (given := option("--match-head-commit")) and given != head:
            sys.exit("Head branch was modified")
        LOG.write_text(head + "\n", encoding="utf-8")
        return ""
    if command == "diff":
        return git("diff", f"main...{BRANCH}")
    if command == "checks":
        return "test\tpass\nreview\tpass"
    if command not in ("view", "list"):
        sys.exit("unknown command")
    if not (fields := option("--json")):
        return f"title:\t{row['title']}\nstate:\t{row['state']}\nurl:\t{URL}\n--\n{row['body']}"
    found = {k: row.get(k) for k in fields.split(",")}
    if (path := option("-q", "--jq").lstrip(".")) in found:
        return str(found[path])
    return json.dumps([found] if command == "list" else found, ensure_ascii=False)


if __name__ == "__main__":
    if os.environ.get("FAKE_GH_LOCAL") and sys.argv[1:2] == ["pr"] and len(sys.argv) > 2:
        sys.stdout.reconfigure(encoding="utf-8")
        print(pr(*sys.argv[2:]))
        sys.exit()
    if sys.argv[1:2] != ["api"] or len(sys.argv) < 3:
        sys.exit("HTTP 403: GitHub GraphQL is not available")
    sys.stdout.reconfigure(encoding="utf-8")
    found = answer(sys.argv[2], sys.argv[3:])
    print("" if found is None else json.dumps(found, ensure_ascii=False))
