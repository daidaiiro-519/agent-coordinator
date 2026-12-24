"""Claude Projects のクラウドのスレッド。

クラウドのスレッドは、1 つずつ別のコンテナで動く。中で背景のセッションは立てられない（コンテナの claude はサインインしていない）ので、立てる ・ 続きを頼む ・ 閉じるのは、プロジェクトのスレッドのツールが行う。
ここで扱うのは、クラウドのスレッドが結果を渡す PR（ブランチは claude/<名前>）。スレッドの名前は、ブランチの名前の claude/ から後ろ。
行の state は、PR の状態（open ・ merged ・ closed）。スレッドがいま作業しているかは、ここからは分からない。
"""
import datetime

import pulls

NAME = "projects"
PREFIX = "claude/"
FINISHED = 10  # マージ済みか閉じた物は、新しい順にこの数だけ返す（全部だと、一覧が長くなる）
TOOLS = "プロジェクトのスレッドのツール（プロジェクトの会話で使う）"


def rows(root):
    """クラウドの中でだけ、新しい順に 100 件の PR から、ブランチごとの最後の PR を返す（開いている物は全部、終わった物は FINISHED 件）。"""
    if not pulls.cloud():
        return []
    found, finished = {}, 0
    for p in pulls.api("repos/{owner}/{repo}/pulls?state=all&sort=created&direction=desc&per_page=100", cwd=root):
        head = p["head"]
        same = head.get("repo") and head["repo"]["full_name"] == p["base"]["repo"]["full_name"]
        if not same or not head["ref"].startswith(PREFIX) or head["ref"] in found:
            continue
        state = pulls.state(p)
        if state != "OPEN":
            finished += 1
            if finished > FINISHED:
                continue
        found[head["ref"]] = {
            "name": head["ref"][len(PREFIX):], "id": str(p["number"]), "sessionId": head["ref"], "state": state.lower(), "tool": NAME, "tree": None,
            "startedAt": datetime.datetime.fromisoformat(p["created_at"].replace("Z", "+00:00")).timestamp(),
            "pr": {"url": p["html_url"], "state": state}, "title": p["title"]}
    return list(found.values())


def start(root, name, agent, model, body):
    return None, f"クラウドでは、ここからスレッドを立てられない。{TOOLS}で、題名を「{name}: <目的>」、最初の指示をこの依頼文にして立ててください。"


def resume(root, row, body):
    return f"クラウドでは、ここから続きを頼めない。{TOOLS}で、スレッドに続きを頼んでください（{row['pr']['url']}）。"


def follow(row):
    return "send", f"クラウドのスレッドなので、{TOOLS}で続きを頼む（{row['pr']['url']}）。"


def report(root, row):
    return f"PR の説明文（{row['title']}）"


def activity(row):
    return None


def usage(row):
    return None


def end(root, row):
    return f"クラウドでは、ここからスレッドを閉じられない。{TOOLS}か、プロジェクトの画面で閉じてください（{row['pr']['url']}）。"
