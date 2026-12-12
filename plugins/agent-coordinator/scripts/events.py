"""イベントの記録（SQLite、追記のみ）。hooks/record_event.py と scripts/thread.py が使う。

記録は、回し方の改善（トークン量、性能）のために残す。分析はここではしない。
置き場所は、プラグインの保存場所（公式の `${CLAUDE_PLUGIN_DATA}` = `~/.claude/plugins/data/<プラグインの id>/`）の `events.db` 1 つ。
リポジトリごとの区別は `repo` 列（worktree は本体のリポジトリの絶対パス）で行う。hook には CLAUDE_PLUGIN_DATA が渡るが、Bash には渡らないので、無いときは同じパスを組み立てる。
記録の失敗は、本来の作業を止めない（呼び出し側が握りつぶす）。
"""
import json
import os
import pathlib
import sqlite3
import subprocess
import time

SUMMARY_MAX = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  repo TEXT,
  session TEXT,
  role TEXT,
  agent_id TEXT,
  thread TEXT,
  kind TEXT NOT NULL,
  tool TEXT,
  summary TEXT,
  success INTEGER,
  duration_ms INTEGER,
  model TEXT,
  input_tokens INTEGER,
  cache_read_tokens INTEGER,
  cache_write_tokens INTEGER,
  output_tokens INTEGER,
  context_tokens INTEGER
);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
"""

COLUMNS = ("repo", "session", "role", "agent_id", "thread", "kind", "tool", "summary", "success", "duration_ms", "model",
           "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "context_tokens")


PLUGIN_DATA_ID = "agent-coordinator-agent-coordinator"


def repo_root(cwd):
    """cwd のリポジトリ（worktree なら本体）の絶対パス。git の外なら cwd。"""
    r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=cwd, capture_output=True, text=True)
    return str(pathlib.Path(r.stdout.strip()).parent) if r.returncode == 0 and r.stdout.strip() else str(pathlib.Path(cwd).resolve())


def db_path():
    """hook は CLAUDE_PLUGIN_DATA（プラグインの入れ方で id が変わる）を使う。Bash の thread.py には渡らないので、
    保存場所の下の events.db のうち、最後に書かれたものを使う。無ければ既定の id の場所。"""
    if os.environ.get("CLAUDE_PLUGIN_DATA"):
        return pathlib.Path(os.environ["CLAUDE_PLUGIN_DATA"]) / "events.db"
    root = pathlib.Path.home() / ".claude" / "plugins" / "data"
    found = sorted(root.glob("agent-coordinator-*/events.db"), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else root / PLUGIN_DATA_ID / "events.db"


def connect(path):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=5)
    con.executescript(SCHEMA)
    return con


def clip(text, n=SUMMARY_MAX):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def record(path, **fields):
    unknown = set(fields) - set(COLUMNS)
    if unknown:
        raise ValueError(f"未知の列: {sorted(unknown)}")
    if "summary" in fields:
        fields["summary"] = clip(fields["summary"])
    cols = ["ts"] + list(fields)
    con = connect(path)
    try:
        with con:
            con.execute(f"INSERT INTO events ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [time.time()] + list(fields.values()))
    finally:
        con.close()


def recent(path, limit=30, repo=None):
    if not pathlib.Path(path).exists():
        return []
    con = connect(path)
    try:
        con.row_factory = sqlite3.Row
        where, args = ("WHERE repo = ?", [repo]) if repo else ("", [])
        rows = con.execute(f"SELECT * FROM events {where} ORDER BY id DESC LIMIT ?", args + [limit]).fetchall()
    finally:
        con.close()
    return [dict(r) for r in reversed(rows)]


def usage_totals(transcript):
    """transcript の assistant の usage を、メッセージの id ごとに 1 回だけ数えて合計する。最後のメッセージの文脈の大きさも返す。"""
    seen, total, context = set(), dict(i=0, r=0, w=0, o=0), None
    try:
        lines = pathlib.Path(transcript).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return None
    for line in lines:
        try:
            m = json.loads(line).get("message") or {}
        except ValueError:
            continue
        u = m.get("usage")
        if m.get("role") != "assistant" or not isinstance(u, dict):
            continue
        mid = m.get("id")
        if mid in seen:
            continue
        seen.add(mid)
        i, r, w, o = (u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))
        total["i"] += i; total["r"] += r; total["w"] += w; total["o"] += o
        context = i + r + w
    if not seen:
        return None
    return dict(input_tokens=total["i"], cache_read_tokens=total["r"], cache_write_tokens=total["w"], output_tokens=total["o"], context_tokens=context)
