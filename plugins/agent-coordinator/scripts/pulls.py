"""GitHub の PR を探す ・ 読む ・ マージする。どこで動いても、gh pr の --json と同じ形で返す。

Claude Projects のクラウドのコンテナでは、GitHub の GraphQL が断られ、それを使う gh pr が全部失敗する（HTTP 403）。そこでは、同じことを REST（gh api）で行う。
"""
import json, os, re, subprocess

URL = re.compile(r"/([^/]+/[^/]+)/pull/(\d+)$")


def cloud(env=None):
    """Claude Projects のクラウドのコンテナの中か。手元のパソコンで動くプロジェクトの会話は、含めない。"""
    env = os.environ if env is None else env
    return env.get("CLAUDE_CODE_PROJECTS_SESSION") == "1" and env.get("CLAUDE_CODE_REMOTE") == "true"


def run(*cmd, cwd=None):
    return subprocess.run(["gh", *cmd], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def api(path, *options, cwd=None):
    """REST の答え。失敗したら、理由を入れた ValueError。path の {owner} と {repo} は、gh が作業フォルダのリポジトリに置き換える。"""
    r = run("api", path, *options, cwd=cwd)
    if r.returncode:
        raise ValueError(f"GitHub から読めない（{path}）：{(r.stderr or r.stdout).strip()}")
    return json.loads(r.stdout) if r.stdout.strip() else None


def state(pull):
    return "MERGED" if pull.get("merged_at") else pull["state"].upper()


def find(branch):
    """そのブランチの、いちばん新しい PR（url ・ state）。無いか、読めなければ None。"""
    try:
        if cloud():
            rows = [{"url": p["html_url"], "state": state(p)} for p in api(f"repos/{{owner}}/{{repo}}/pulls?head={{owner}}:{branch}&state=all&per_page=1")]
        else:
            rows = json.loads(run("pr", "list", "--head", branch, "--state", "all", "--json", "url,state", "--limit", "1").stdout)
    except ValueError:
        return None
    return rows[0] if rows else None


def checks(repository, sha):
    """そのコミットのチェックの全部（GitHub Actions など）と、古い形の状態（commit status）。"""
    found, page = [], 1
    while True:
        answer = api(f"repos/{repository}/commits/{sha}/check-runs?per_page=100&page={page}")
        found += [{"name": c["name"], "conclusion": (c.get("conclusion") or c["status"]).upper()} for c in answer["check_runs"]]
        if len(answer["check_runs"]) < 100:
            break
        page += 1
    statuses = api(f"repos/{repository}/commits/{sha}/status?per_page=100")["statuses"]
    return found + [{"context": s["context"], "state": s["state"].upper()} for s in statuses]


def view(url):
    """PR の body ・ mergeable ・ statusCheckRollup。読めなければ、理由を入れた ValueError。"""
    if cloud():
        repository, number = URL.search(url).groups()
        pull = api(f"repos/{repository}/pulls/{number}")
        mergeable = {True: "MERGEABLE", False: "CONFLICTING"}.get(pull.get("mergeable"), "UNKNOWN")
        return {"body": pull.get("body"), "state": state(pull), "title": pull.get("title"), "mergeable": mergeable, "statusCheckRollup": checks(repository, pull["head"]["sha"]), "head": pull["head"]["sha"]}
    r = run("pr", "view", url, "--json", "body,mergeable,statusCheckRollup")
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise ValueError(f"PR を読めませんでした。{r.stdout}{r.stderr}") from None


def allowed(repository):
    """PR に使ってよいマージのしかた。squash を先に使い、リポジトリが squash を許さないときだけ、許している物を使う。"""
    try:
        settings = api(f"repos/{repository}") or {}
    except ValueError:
        return "squash"
    return next((m for m, key in (("squash", "allow_squash_merge"), ("merge", "allow_merge_commit"), ("rebase", "allow_rebase_merge")) if settings.get(key, m == "squash")), "squash")


def merge(url, head=None):
    """squash でマージし、PR のブランチを消す（クラウドでは、スレッドのブランチ claude/... だけを消す）。(成功したか, 出力)。head は、確かめたコミット。その後に push があれば、マージしない。"""
    if not cloud():
        r = run("pr", "merge", url, "--squash", "--delete-branch")
        # 成功したときの stderr は、スレッドが使っている worktree を gh が消せないという警告。片づけは sweep が行うので、出さない
        return not r.returncode, (r.stdout + (r.stderr if r.returncode else "")).strip()
    repository, number = URL.search(url).groups()
    try:
        pull = api(f"repos/{repository}/pulls/{number}")
        api(f"repos/{repository}/pulls/{number}/merge", "-X", "PUT", "-f", f"merge_method={allowed(repository)}", *(["-f", f"sha={head}"] if head else []))
    except ValueError as error:
        return False, str(error)
    same = (pull["head"].get("repo") or {}).get("full_name", "").lower() == repository.lower()
    if not same or not pull["head"]["ref"].startswith("claude/"):  # fork や、ほかの人のブランチは消さない
        return True, ""
    try:
        api(f"repos/{repository}/git/refs/heads/{pull['head']['ref']}", "-X", "DELETE")
    except ValueError:
        return True, f"ブランチ {pull['head']['ref']} は消せなかった（マージは済んでいる）"
    return True, ""
