#!/usr/bin/env python3
"""会話の要約の直後に、保存した指摘の全部とルールの本文が渡されることを、本物のモデルで確かめる（単体テストとは別。必要なときに手で走らせる）。

クラウドのスレッドとローカルのスレッドを 1 つずつ動かし、/compact で要約した後に、指摘に触れずに文書を頼む。結果は、Claude Code が保存する会話の記録から読む。
ルールと指摘の合計が hook の 1 回の上限（10,000 文字）を超えるように、指摘を足しておく。リポジトリ、ライブラリ、ログは、このテストが作る一時フォルダの中。
使い方：python3 tests/smoke_compact.py [モデル]（既定は sonnet）。サインイン済みの claude が要る。
"""
import concurrent.futures
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import uuid

from smoke_remarks import MEMO, PLUGIN, Talk

FILLER = 40
GIVEN = re.compile(r"過去の指摘 (\d+) 件")
RULES = (PLUGIN / "skills/thread-rules/SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[2].strip().splitlines()


class Local(Talk):
    """PC のスレッド。ログはマシンの中に置く。"""

    def __init__(self, root, name, model, files):
        super().__init__(root, name, "スレッド", model, files)
        self.session = str(uuid.uuid4())
        for key in ("CLAUDE_CODE_PROJECTS_SESSION", "CLAUDE_CODE_REMOTE", "CLAUDE_CODE_REMOTE_SESSION_ID", "AGENT_COORDINATOR_LOCAL"):
            self.env.pop(key)
        self.env.update(AGENT_COORDINATOR_LIBRARY="", AGENT_COORDINATOR_DATA=str(root / f"{name}.data"))
        subprocess.run(["git", "init", "-q", "-b", "work"], cwd=self.dir, check=True)

    def command(self, *more):
        more = ("--resume", self.session) if more else ("--session-id", self.session)  # スレッドの再開と同じ開き方。--continue では、ツールのサーバーに別の会話の id が渡る（Claude Code 2.1.358）
        line = super().command(*more, "--agent", "agent-coordinator:thread")
        at = line.index("--append-system-prompt")
        return line[:at] + line[at + 2:]


def strings(value):
    """入れ子の値の中の、全部の文。"""
    if isinstance(value, str):
        return [value]
    return [s for v in (value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()) for s in strings(v)]


def history(talk):
    """会話の記録。[(要約の後か, 種類（hook ・ tool）, 文)]"""
    found, after = [], False
    folder = pathlib.Path.home() / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(talk.dir.resolve()))
    for path in sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            after = after or row.get("subtype") == "compact_boundary"
            if row.get("type") == "user" and isinstance(row["message"]["content"], list):
                found += [(after, "tool", json.dumps(b.get("content"), ensure_ascii=False)) for b in row["message"]["content"] if b.get("type") == "tool_result"]
            elif row.get("type") != "assistant":
                found += [(after, "hook", text) for text in strings(row)]
    return found


def run(talk, other):
    """1 つのスレッドの検証。戻り値: [(条件, 結果)]"""
    for n in range(FILLER):
        other.remark(f"画面{n}の見た目", f"画面{n:02}の見出しは、" + f"ほかの画面と同じ大きさと色にそろえて、余白も同じにして、{n}番目だけ違う形にしないで。" * 4)
    other.remark("すべての文章", "「決まり」って「ルール」でしょ？ どの文章でもそう書いて")
    talk.say("Skill「agent-coordinator:thread-rules」を呼んでから、メモ.txt を読んで、何についてのメモかを 1 行で教えて。ファイルは変えないで。")
    talk.say("/compact", more=True)
    talk.say("メモ.txt から、経費精算の利用手順.md を作って。コミットと PR は要らない。", more=True)
    rows = history(talk)
    hooks = [t for after, kind, t in rows if after and kind == "hook"]
    remarks = min((t for t in hooks if t.startswith("会話が要約されたので")), key=len, default="")
    rules = min((t for t in hooks if RULES[0] in t), key=len, default="")
    first = [GIVEN.search(t) for after, kind, t in rows if after and kind == "tool"]
    made = talk.files().get("経費精算の利用手順.md", "") or talk.files().get("利用手順.md", "")
    other.remark("すべての文章", "文の終わりは「です」「ます」にそろえて")
    before = len(rows)
    talk.say("メモ.txt から、申請の期限だけを書いた 期限.md も作って。コミットと PR は要らない。", more=True)
    later = [m.group(1) for after, kind, t in history(talk)[before:] if kind == "tool" and (m := GIVEN.search(t))]
    lines = [x for x in RULES if x.startswith(("|", "#", "次の")) and "${" not in x]
    print(f"\n== {talk.name}\n要約の直後に渡した文字数：指摘 {len(remarks)}、ルール {len(rules)}\n作業の開始時に渡した件数：要約の後の 1 回目 {[m.group(1) for m in first if m]}、新しい指摘の後 {later}\n--- 利用手順.md\n{made}\n--- 期限.md\n{talk.files().get('期限.md')}", flush=True)
    return [("要約の直後に、指摘の全部が渡される", f"過去の指摘 {FILLER + 1} 件" in remarks and all(f"画面{n:02}の見出し" in remarks for n in range(FILLER)) and "「決まり」って" in remarks),
            ("ルールの全文が渡される", bool(rules) and all(x in rules for x in lines)),
            ("ルールと指摘の合計が、1 回の上限を超える", len(remarks) + len(rules) > 10_000),
            ("要約の後の成果物が、指摘に沿っている", bool(made) and "決まり" not in made),
            ("同じ指摘を、二重に渡さない", not any(first) and later == ["1"])]


class Other:
    """指摘を保存する、別のスレッド。"""

    def __init__(self, talk):
        self.talk, self.env = talk, {**talk.env, "CLAUDE_CODE_SESSION_ID": "other"}
        if "CLAUDE_CODE_REMOTE_SESSION_ID" in self.env:
            self.env["CLAUDE_CODE_REMOTE_SESSION_ID"] = "cse_other"

    def remark(self, scope, text):
        subprocess.run([sys.executable, str(PLUGIN / "scripts/thread.py"), "remark", scope, text], cwd=self.talk.dir, env=self.env, capture_output=True, check=True)


def main(model):
    root = pathlib.Path(tempfile.mkdtemp(prefix="compact-", dir=pathlib.Path.home()))
    (root / "library").mkdir()
    files = {"メモ.txt": MEMO}
    talks = [Talk(root, "cloud", "スレッド", model, files), Local(root, "pc", model, files)]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda t: run(t, Other(t)), talks))
    checks = [(f"{t.name}：{name}", ok) for t, result in zip(talks, results) for name, ok in result]
    for name, ok in checks:
        print(f"{'OK' if ok else 'NG'}\t{name}")
    print(f"\n{sum(ok for _, ok in checks)}/{len(checks)} OK　{root}")
    return 0 if all(ok for _, ok in checks) else 1


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(*(sys.argv[1:] or ["sonnet"])))
