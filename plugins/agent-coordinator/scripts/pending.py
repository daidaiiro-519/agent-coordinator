"""利用者の確認を待っている物（確認待ち）の保存と一覧。追記のみなので、終えるときも 1 行で足す。

頼んだときに pending、答えを受けたときに pending_end を足す。頼む内容は tool 列、開く場所は summary 列に入れる（列を足すと、前のバージョンが PC のログを回収できなくなる）。
確認のカードは、開く場所にカードのメッセージの id（cmsg_…）を入れる。答えの知らせに同じ id があるので、hook が終える。
"""
import datetime
import os
import re

import events

CARD = re.compile(r"cmsg_\w+")
ENDS = ("pending_end", "thread_end", "thread_merge")


def pendings(path, repo=None, session=None):
    """確認待ち。頼んだ順。戻り値: ([{key, ts, name（スレッド）, what, link, card（カードか）, mine}], 読めなかったスレッドの id)。範囲は events.claims と同じ。"""
    rows = events.read(path, f"WHERE kind IN ('pending', 'prompt', {', '.join(repr(k) for k in ENDS)})", unread=(unread := []))
    names, found = events.thread_names(rows), {}
    for r in rows:
        if r["kind"] == "pending" and not (r["source"] is None and repo and r["repo"] != repo):
            link = r["summary"] or ""
            found[events.said_key(r)] = dict(key=events.said_key(r), ts=r["ts"], name=events.name_of(r, names), what=r["tool"], link=link, card=bool(CARD.fullmatch(link)), mine=events.mine(r, session))
        elif r["kind"] == "pending_end":
            found.pop(r["summary"], None)
        elif r["kind"] in ENDS and r["thread"]:
            found = {k: p for k, p in found.items() if p["name"] != r["thread"]}
    return list(found.values()), unread


def save(repo, session, what, link=""):
    """確認待ちを保存する。同じ内容を、この会話でもう待っていれば、足さずに False を返す。"""
    what = events.clip(what)
    if any(p["mine"] and (p["what"], p["link"]) == (what, link) for p in pendings(events.db_path(), repo, session)[0]):
        return False
    events.record_here(repo=repo, session=session, thread=os.environ.get("AGENT_COORDINATOR_THREAD"), kind="pending", tool=what, summary=link)
    return True


def end(repo, session, key=None, card=None, name=None):
    """確認待ちを終える。key は番号、card はカードの id、name はスレッド（その全部）。どれも無ければ、この会話の全部。戻り値: 終えた物"""
    wanted = lambda p: p["key"] == key if key else p["link"] == card if card else p["name"] == name if name else p["mine"]
    ended = [p for p in pendings(events.db_path(), repo, session)[0] if wanted(p)]
    for p in ended:
        events.record_here(repo=repo, session=session, kind="pending_end", summary=p["key"])
    return ended


def place(name):
    """プロジェクトの画面で、スレッドを開くリンク。スレッドの id が分からなければ、空。"""
    found = CARD.match(str(name))
    return f"#{found.group(0)}" if found else ""


def link(p):
    """確認待ちを開くリンク。無ければ、空。"""
    thread = place(p["name"])
    return (f"{thread}/{p['link']}" if thread else "") if p["card"] else p["link"] or thread


def when(ts):
    return datetime.datetime.fromtimestamp(ts).astimezone().strftime("%m-%d %H:%M %Z")


def line(p):
    return f"「{p['what']}」、スレッド {p['name']}、依頼 {when(p['ts'])}" + (f"、リンク {link(p)}" if link(p) else "")


def item(text, href):
    """投稿に書く、一覧の 1 行。"""
    text = str(text).replace("[", "［").replace("]", "］")
    return f"- [{text}]({href})" if href else f"- {text}"
