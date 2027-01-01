#!/usr/bin/env python3
"""trial_flow.py で使う、gh api（REST）の代わり。PR をいくつでも開け、マージすると origin の main に入る。テストは、PR のコミットで実際に動かす。

FLOW_ORIGIN は origin（bare）のフォルダ。PR は、その隣の prs.json に保存する。
"""
import contextlib
import fcntl
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

ORIGIN = pathlib.Path(os.environ["FLOW_ORIGIN"])
ROOT, NAME = ORIGIN.parent, "acme/shelf"


def git(*args, cwd=ORIGIN, check=True):
    r = subprocess.run(["git", "-c", "user.name=GitHub", "-c", "user.email=noreply@github.com", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if check and r.returncode:
        raise SystemExit(f"HTTP 422: {r.stderr.strip()}")
    return r.stdout.strip() if check else r


@contextlib.contextmanager
def book():
    with open(ROOT / "prs.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        f = ROOT / "prs.json"
        rows = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
        yield rows
        f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


def head(row):
    return row.get("merged_sha") or git("rev-parse", row["branch"], check=False).stdout.strip()


def clean(row):
    return not git("merge-tree", "--write-tree", "main", row["branch"], check=False).returncode


def view(row):
    now, opened = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), row["state"] == "open"
    repo = {"full_name": NAME, "default_branch": "main"}
    return {"number": row["number"], "html_url": f"https://github.com/{NAME}/pull/{row['number']}", "title": row["title"], "body": row["body"], "state": row["state"], "draft": row.get("draft", False),
            "merged": bool(row.get("merged_at")), "merged_at": row.get("merged_at"), "mergeable": clean(row) if opened else None, "mergeable_state": ("clean" if clean(row) else "dirty") if opened else "unknown",
            "created_at": row["created_at"], "updated_at": now, "user": {"login": "dana"}, "head": {"ref": row["branch"], "sha": head(row), "repo": repo}, "base": {"ref": "main", "sha": git("rev-parse", "main"), "repo": repo}}


def test(sha):
    """そのコミットのテストを動かした結果。1 つのコミットで 1 回だけ動かす"""
    f = ROOT / f"check-{sha}"
    if not f.exists():
        with tempfile.TemporaryDirectory() as d:
            git("clone", "-q", str(ORIGIN), d, cwd=ROOT)
            git("checkout", "-q", sha, cwd=d)
            r = subprocess.run([sys.executable, "-m", "unittest", "-q"], cwd=d, capture_output=True, text=True)
        f.write_text("success" if not r.returncode else "failure")
    return {"id": int(sha[:8], 16), "name": "test", "status": "completed", "conclusion": f.read_text(), "head_sha": sha}


def merge(row, given):
    if row["state"] != "open":
        raise SystemExit("HTTP 405: Pull Request is not mergeable")
    sha = head(row)
    if given.get("sha") and given["sha"] != sha:
        raise SystemExit("HTTP 409: Head branch was modified. Review and try the merge again.")
    if not clean(row):
        raise SystemExit("HTTP 405: Pull Request has merge conflicts")
    with tempfile.TemporaryDirectory() as d:
        git("clone", "-q", str(ORIGIN), d, cwd=ROOT)
        git("merge", "-q", "--squash", sha, cwd=d)
        git("commit", "-q", "--allow-empty", "-m", f"{row['title']} (#{row['number']})", cwd=d)
        git("push", "-q", "origin", "HEAD:main", cwd=d)
    row.update(state="closed", merged_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), merged_sha=sha)
    with open(ROOT / "merges.jsonl", "a", encoding="utf-8") as f:
        phase = (ROOT / "phase").read_text()
        f.write(json.dumps({"number": row["number"], "branch": row["branch"], "phase": int(phase), "sha": sha}) + "\n")
    return {"merged": True, "sha": git("rev-parse", "main"), "message": "Pull Request successfully merged"}


def answer(path, method, given):
    path, _, query = path.lstrip("/").partition("?")
    path = path.replace("{owner}/{repo}", NAME)
    wanted = {**dict(x.split("=", 1) for x in query.replace("{owner}", "acme").split("&") if "=" in x), **(given if method == "GET" else {})}
    if path == "user":
        return {"login": "dana"}
    if not path.startswith(f"repos/{NAME}"):
        raise SystemExit("HTTP 404: Not Found")
    path = path.removeprefix(f"repos/{NAME}").strip("/")
    if not path:
        return {"full_name": NAME, "default_branch": "main", "private": True}
    with book() as rows:
        if path == "pulls" and method == "POST":
            branch = given.get("head", "").split(":")[-1]
            if git("rev-parse", "--verify", "-q", branch, check=False).returncode or not given.get("title"):
                raise SystemExit("HTTP 422: Validation Failed (head)")
            if any(r["branch"] == branch and r["state"] == "open" for r in rows):
                raise SystemExit("HTTP 422: A pull request already exists")
            rows.append({"number": len(rows) + 1, "title": given["title"], "body": given.get("body", ""), "branch": branch, "state": "open", "draft": str(given.get("draft")).lower() == "true", "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            return view(rows[-1])
        if path == "pulls":
            state, branch = wanted.get("state", "open"), wanted.get("head", "").split(":")[-1]
            return [view(r) for r in reversed(rows) if state in ("all", r["state"]) and branch in ("", r["branch"])]
        if found := re.fullmatch(r"(?:pulls|issues)/(\d+)(/.*)?", path):
            row = next((r for r in rows if r["number"] == int(found[1])), None)
            more = found[2] or ""
            if not row:
                raise SystemExit("HTTP 404: Not Found")
            if more == "/merge" and method == "PUT":
                return merge(row, given)
            if more == "/merge":
                raise SystemExit("HTTP 404: Not Found") if not row.get("merged_at") else SystemExit(0)
            if more == "/files":
                return [{"filename": f, "status": "modified"} for f in git("diff", "--name-only", f"main...{head(row)}").splitlines()]
            if more == "/commits":
                return [{"sha": x} for x in git("rev-list", f"main..{head(row)}").splitlines()]
            if more in ("/comments", "/reviews", "/ccr/review_threads"):
                return [] if method == "GET" else {"id": 1}
            if more == "/ccr/ready_for_review":
                row["draft"] = False
                return view(row)
            if not more:
                if method == "PATCH":
                    row.update({k: v for k, v in given.items() if k in ("title", "body", "state")})
                return view(row)
    if found := re.fullmatch(r"commits/([^/]+(?:/[^/]+)?)/(check-runs|status|check-suites)", path):
        sha = git("rev-parse", found[1], check=False).stdout.strip()
        if found[2] == "status":
            return {"state": test(sha)["conclusion"], "statuses": [], "total_count": 0}
        return {"total_count": 1, "check_runs": [test(sha)]} if found[2] == "check-runs" else {"total_count": 1, "check_suites": [{"status": "completed", "conclusion": test(sha)["conclusion"]}]}
    if (found := re.fullmatch(r"git/refs/heads/(.+)", path)) and method == "DELETE":
        git("update-ref", "-d", f"refs/heads/{found[1]}")
        return None
    if path.startswith("actions/"):
        return {"total_count": 0, "workflow_runs": []}
    raise SystemExit("HTTP 404: Not Found")


def main(args):
    if args[:1] != ["api"] or len(args) < 2 or "graphql" in args:
        raise SystemExit("HTTP 403: GitHub GraphQL is not available in this session; use gh api (REST)")
    path, method, given, query, rest = None, None, {}, None, iter(args[1:])
    for x in rest:
        name, joined, value = x.partition("=") if x.startswith("--") else (x, "", "")
        take = lambda: value if joined else next(rest)
        if name in ("-X", "--method"):
            method = take()
        elif name in ("-f", "-F", "--field", "--raw-field"):
            k, _, v = take().partition("=")
            given[k] = (sys.stdin.read() if v == "@-" else pathlib.Path(v[1:]).read_text(encoding="utf-8")) if name in ("-F", "--field") and v.startswith("@") else v
        elif name == "--input":
            v = take()
            given.update(json.loads(sys.stdin.read() if v == "-" else pathlib.Path(v).read_text(encoding="utf-8")))
        elif name in ("-q", "--jq"):
            query = take()
        elif name in ("-H", "--header", "-t", "--template", "--hostname", "--cache", "-p", "--preview"):
            take()
        elif not name.startswith("-"):
            path = x
    found = answer(path, (method or ("POST" if given else "GET")).upper(), given)
    text = "" if found is None else json.dumps(found, ensure_ascii=False)
    if query and text:
        r = subprocess.run(["jq", "-r", query], input=text, capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            raise SystemExit(r.stderr)
        text = r.stdout.rstrip("\n")
    print(text)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1:])
