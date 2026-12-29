"""イベントの記録（SQLite、追記のみ）。hooks/record_event.py と scripts/thread.py が使う。

記録は、回し方の改善（トークン量、性能）のために残す。分析はここではしない。
保存先は、プラグインの保存場所（公式の `${CLAUDE_PLUGIN_DATA}` = `~/.claude/plugins/data/<プラグインの id>/`）の `events.db` 1 つ。
Claude Projects のクラウドでは、スレッドごとにマシンが分かれ、マシンはスレッドと一緒に消える。そこで、プロジェクトのライブラリに、スレッドごとに 1 つのファイルで保存し、読むときに全部を合わせる。
リポジトリごとの区別は `repo` 列（worktree は本体のリポジトリの絶対パス）で行う。hook には CLAUDE_PLUGIN_DATA が渡るが、Bash には渡らないので、無いときは同じパスを組み立てる。
記録の失敗は、本来の作業を止めない（呼び出し側が無視する）。
"""
import base64
import datetime
import hashlib
import html
import json
import os
import pathlib
import sqlite3
import subprocess
import re
import socket
import sys
import time
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import pulls  # noqa: E402

SUMMARY_MAX = 200
ACCEPT_MAX = 1000  # 受け入れの指摘は、一覧の本文なので、長めに残す
SAID_MAX = 1000  # 利用者の発言の本文
REMARK_MAX = 1000  # 利用者の指摘の原文
EFFECT_MAX = 5000  # hook が止めた操作の内容と、変わった箇所（JSON。中の文は effects.py が短くする）
ERROR_MAX = 1000  # 失敗したときのエラーの内容。前と後ろを残す（原因は、後ろに出ることが多い）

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
  context_tokens INTEGER,
  version TEXT,
  error TEXT
);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
"""

COLUMNS = ("repo", "session", "role", "agent_id", "thread", "kind", "tool", "summary", "success", "duration_ms", "model",
           "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "context_tokens", "version", "error")
NOT_OPERATIONS = ("usage", "said", "remark", "remark_cancel", "remark_check", "claim", "claim_end", "claim_shown", "claim_check", "handoff_check", "need_check", "pending", "pending_end", "pending_check", "pending_shown", "hook_stop", "hook_after", "progress_ask")  # 操作ではない行。usage は別のスレッドのトークン、said は発言の本文（届いた知らせは prompt で数える）、remark… は利用者の指摘、claim… はスレッドの担当、handoff_check は PC に渡す物の提示、need_check は確認の必要性の照合、pending… は利用者の確認を待っている物（pending.py）、hook_… は hook が止めた操作と、その後の結果、progress_ask は進捗の連絡を促したこと（effects.py）
ADDED = ("version", "error")  # 0.47.0 で足した列。前のバージョンのファイルには無い
TOKENS = ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens")


PLUGIN_DATA_ID = "agent-coordinator-agent-coordinator"


def repo_root(cwd):
    """cwd のリポジトリ（worktree なら本体）の絶対パス。git の外なら cwd。"""
    r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return str(pathlib.Path(r.stdout.strip()).parent) if r.returncode == 0 and r.stdout.strip() else str(pathlib.Path(cwd).resolve())


def session_id():
    """この会話の id。Claude Code が CLAUDE_CODE_SESSION_ID で渡す。"""
    return os.environ.get("CLAUDE_CODE_SESSION_ID")


LIBRARY = "/mnt/project-files"  # Claude Projects のクラウドのスレッドが共有する、プロジェクトのファイルの保存場所
LOGS = "agent-coordinator-logs"


def library():
    """クラウドのスレッドの記録を置く、ライブラリのフォルダ。クラウドでないか、ライブラリが無ければ None。場所は環境変数 AGENT_COORDINATOR_LIBRARY で変えられる（空なら使わない）。"""
    root = os.environ.get("AGENT_COORDINATOR_LIBRARY", LIBRARY)
    return pathlib.Path(root) / LOGS if root and pulls.cloud() and os.path.isdir(root) else None


def cloud_session():
    """クラウドのスレッドの id。コンテナの中のどのプロセスでも同じ。"""
    return re.sub(r"[^A-Za-z0-9_-]", "", os.environ.get("CLAUDE_CODE_REMOTE_SESSION_ID", ""))


def db_path():
    """記録の保存先。環境変数 AGENT_COORDINATOR_DATA があれば、そのフォルダの events.db（保存先を変えたいとき）。
    Claude Projects のクラウドなら、ライブラリの、スレッドごとのファイル。ほかは、マシンの中の events.db。"""
    if os.environ.get("AGENT_COORDINATOR_DATA"):
        return pathlib.Path(os.environ["AGENT_COORDINATOR_DATA"]) / "events.db"
    shared = library()
    if shared and cloud_session():
        return shared / f"{cloud_session()}.db"
    return local_path()


def local_path():
    """マシンの中の events.db。
    hook は CLAUDE_PLUGIN_DATA（プラグインの入れ方で id が変わる）を使う。Bash の thread.py には渡らないので、
    保存場所の下の events.db のうち、最後に書かれたものを使う。無ければ既定の id の場所。
    AGENT_COORDINATOR_LOCAL は、テストで、マシンの本物のデータを読まないためのフォルダ。"""
    if os.environ.get("AGENT_COORDINATOR_LOCAL"):
        return pathlib.Path(os.environ["AGENT_COORDINATOR_LOCAL"]) / "events.db"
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
    have = {c[1] for c in con.execute("PRAGMA table_info(events)")}
    for column in ADDED:
        if column not in have:
            try:
                con.execute(f"ALTER TABLE events ADD COLUMN {column} TEXT")
            except sqlite3.OperationalError as problem:
                if "duplicate column" not in str(problem):  # 同時に動く別のプロセスが、先に足した
                    raise
    return con


def version():
    """動いている agent-coordinator のバージョン。読めなければ None。"""
    try:
        return json.loads((pathlib.Path(__file__).resolve().parents[1] / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return None


def clip(text, n=SUMMARY_MAX):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def clip_error(text):
    text = str(text or "").strip()
    head = ERROR_MAX * 3 // 10
    return text if len(text) <= ERROR_MAX else f"{text[:head]}\n…\n{text[-(ERROR_MAX - head - 3):]}"


def record(path, **fields):
    unknown = set(fields) - {"ts", *COLUMNS}
    if unknown:
        raise ValueError(f"未知の列: {sorted(unknown)}")
    if "summary" in fields:
        fields["summary"] = clip(fields["summary"], {"accept": ACCEPT_MAX, "said": SAID_MAX, "remark": REMARK_MAX, "hook_stop": EFFECT_MAX, "hook_after": EFFECT_MAX, "remark_check": EFFECT_MAX}.get(fields.get("kind"), SUMMARY_MAX))
    if fields.get("error"):
        fields["error"] = clip_error(fields["error"])
    fields.setdefault("version", version())
    ts = fields.pop("ts", None) or time.time()
    cols = ["ts"] + list(fields)
    con = connect(path)
    try:
        with con:
            con.execute(f"INSERT INTO events ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [ts] + list(fields.values()))
    finally:
        con.close()


def record_here(**fields):
    """今の保存先に足す。ライブラリに書けなかったときは、マシンの中に足す。"""
    path = db_path()
    try:
        record(path, **fields)
    except (OSError, sqlite3.Error):
        if path == local_path():
            raise
        record(local_path(), **fields)


def sources(path):
    """読むファイル [(スレッドの id, パス)]。ライブラリでは、全部のスレッドのファイルと、ライブラリに書けなかったときのマシンの中のファイル。"""
    path = pathlib.Path(path)
    shared = library()
    if not shared or path.parent != shared:
        return [(None, path)] if path.exists() else []
    found = [(p.stem.split("--")[0], p) for p in sorted(shared.glob("*.db"))]
    return found + ([(cloud_session(), local_path())] if local_path().exists() else [])


def read(path, where="", args=(), limit=None, unread=None, own=False):
    """記録の行を、古い順に返す（limit があれば、新しい方からその件数）。source は、スレッドの id（ライブラリのとき）。

    ほかのスレッドが書いている最中のファイルは、読めないことがある。そのファイルは飛ばして、id を unread に足す（ファイルが 1 つのときは、失敗をそのまま上げる）。own なら、この会話のファイルだけを読む。"""
    files, rows = [f for f in sources(path) if not own or f[0] in (None, cloud_session())], []
    for source, file in files:
        sql = f"SELECT * FROM events {where} ORDER BY id DESC" + (" LIMIT ?" if limit else "")
        for left in (1, 0):
            try:
                con = sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
                try:
                    con.row_factory = sqlite3.Row
                    rows += [dict(r, source=source) for r in reversed(con.execute(sql, [*args, *([limit] if limit else [])]).fetchall())]
                finally:
                    con.close()
                break
            except (OSError, sqlite3.Error):
                if source is None:
                    raise
                if left:
                    time.sleep(0.2)
                elif unread is not None:
                    unread.append(source)
    if len(files) > 1:
        seen = set()  # PC のログは、別々のクラウドの会話が、同じ行を回収することがある
        rows = [r for r in rows if not str(r["source"]).startswith("pc-") or not ((k := (r["source"], r["id"])) in seen or seen.add(k))]
        rows.sort(key=lambda r: r["ts"])  # 同じ時刻の行は、ファイルの中の順のまま
    return rows[-limit:] if limit else rows


def recent(path, limit=30, repo=None):
    return read(path, "WHERE repo = ?" if repo else "", [repo] if repo else [], limit)


# プロジェクトから PC で動かしたスレッドのログは、PC の events.db に残る（PC からは、ライブラリに書けない）。
# クラウドの Claude が PC のツール export を呼び、結果をクラウドの hook（hooks/collect_export.py）がライブラリに保存する。
PACK = "agent-coordinator-export:"
PACK_MAX = 30000  # 1 回の結果の文字数の目安。50,000 文字を超える MCP の結果は、Claude Code がファイルに移す
OVERLAP = 100  # 同時に動くセッションの行を落とさないように、前回の最後より少し前から送る（保存済みの行は、保存の側で飛ばす）


def project_sessions(rows, project):
    """プロジェクトのスレッドとして動いたセッションの id。プロジェクトの会話から届く知らせ（wake）が、最初の依頼にある。"""
    mark = f'<project id="{project}"'
    return {r["session"] for r in rows if r["session"] and r["kind"] == "prompt" and str(r["summary"]).startswith("<wake ") and mark in r["summary"]}


def export(path, project, after=0):
    """PC のログのうち、project のスレッドの行だけを、送れる文にする。戻り値: (文, 送った行の数, 残りの行の数, 次の after)"""
    path = pathlib.Path(path)
    rows = read(path) if path.exists() else []
    wanted = project_sessions(rows, project)
    rows = [r for r in rows if r["session"] in wanted and r["id"] > after - OVERLAP]
    pc = hashlib.sha256(f"{socket.gethostname()} {path}".encode()).hexdigest()[:8]
    size = len(rows)
    while True:
        part = rows[:size]
        body = {"pc": pc, "columns": ["id", "ts", *COLUMNS], "rows": [[r["id"], r["ts"], *(r.get(c) for c in COLUMNS)] for r in part]}
        text = PACK + base64.b64encode(zlib.compress(json.dumps(body, ensure_ascii=False).encode())).decode()
        if len(text) <= PACK_MAX or size <= OVERLAP + 1:
            return text, len(part), len(rows) - len(part), part[-1]["id"] if part else after
        size = max(size // 2, OVERLAP + 1)


def collect(text):
    """export の文の行を、ライブラリに、PC のセッションごとのファイルで保存する。

    1 つのファイルに書くマシンは 1 つにする（共有のフォルダでは、別のマシンとのロックに頼れない）。そこで、回収した会話ごとにファイルを分け、重なりは読むときに除く。戻り値: (受け取った行の数, 新しく保存した行の数)"""
    shared = library()
    if not shared:
        raise OSError("ライブラリが無い")
    body = json.loads(zlib.decompress(base64.b64decode(text[len(PACK):], validate=True)))
    columns, session = body["columns"], body["columns"].index("session")
    if not re.fullmatch(r"[0-9a-f]{8}", body["pc"]) or not set(columns) <= {"id", "ts", *COLUMNS}:
        raise ValueError("形式が違う")
    files, new = {}, 0
    for r in body["rows"]:
        files.setdefault(re.sub(r"[^A-Za-z0-9_-]", "", str(r[session])), []).append(r)
    for name, rows in files.items():
        con = connect(shared / f"pc-{body['pc']}-{name}--{cloud_session()}.db")
        try:
            with con:
                before = con.total_changes
                con.executemany(f"INSERT OR IGNORE INTO events ({','.join(columns)}) VALUES ({','.join('?' * len(columns))})", rows)
                new += con.total_changes - before
        finally:
            con.close()
    return len(body["rows"]), new


def collected(rows):
    """回収済みの PC のログ。{PC の id: 最後の行の id}"""
    last = {}
    for r in rows:
        if str(r["source"]).startswith("pc-"):
            pc = r["source"].split("-")[1]
            last[pc] = max(last.get(pc, 0), r["id"])
    return last


def from_other_thread(text):
    """プロジェクトの会話（コーディネーター）だけに届く知らせか。書かれているスレッドの id は、受け取った会話の物ではない。"""
    return str(text).lstrip().startswith(tuple(f'<wake reason="{r}"' for r in ("thread-activity", "thread-message", "project-activity")))


def said_in(text):
    """会話に届いた知らせ（wake）から、利用者がこの会話に書いた発言の本文を取り出す。カードでの選択も含む。

    知らせには、ほかのスレッドの Claude の連絡や、参考として付く前の発言もある。trigger="true" で、人（from="human"、trust="principal"）が書いたものだけを返す。
    コーディネーターに届く、ほかのスレッドの発言の知らせは、そのスレッドの側で保存するので、返さない。"""
    text = str(text or "")
    if not text.lstrip().startswith("<wake ") or from_other_thread(text):
        return []
    found = []
    for attributes, body in re.findall(r"<message\b([^>]*)>(.*?)</message>", text, re.S):
        a = dict(re.findall(r'([\w-]+)="([^"]*)"', attributes))
        if (a.get("trigger"), a.get("from"), a.get("trust")) == ("true", "human", "principal") and body.strip():
            found.append(html.unescape(body).strip())
    return found


def thread_names(rows):
    """セッションかファイルの id から、スレッドの名前（プロジェクトのスレッドの id か、ローカルのスレッドの名前）への対応。"""
    names, coordinators = {}, {r["source"] for r in rows if from_other_thread(r["summary"])}
    for r in rows:
        if str(r["source"]).startswith("pc-") and (found := re.search(r'<thread ts="(cmsg_\w+)"', str(r["summary"]))) and r["kind"] == "prompt":
            names.setdefault(r["source"], found.group(1) + "（PC）")
        elif r["source"] and str(r["thread"]).startswith("cmsg_") and r["source"] not in coordinators:
            names.setdefault(r["source"], r["thread"])
        elif not r["source"] and r["session"] and r["thread"]:
            names.setdefault(r["session"], r["thread"])
    return names


def name_of(r, names):
    return names.get(r["source"], r["source"]) if r["source"] else r["thread"] or names.get(r["session"]) or r["session"] or "-"


def totals(path):
    """スレッドごとの、記録の件数と時間。リポジトリは分けない。

    tokens は、入力 ・ キャッシュの読み ・ キャッシュの書き ・ 出力の合計（保存していなければ None）。versions は、バージョンごとの件数と失敗。
    戻り値: {"threads": [{name, count, failed, start, end, tool_ms, tokens}], "versions": [{version, count, failed}], "unread": [読めなかったスレッドの id], "pcs": {PC の id: 最後に回収した行の id}}
    クラウドでは 1 つのファイルが 1 つのスレッド。name は、プロジェクトのスレッドの id（cmsg_…）で、分からなければ（プロジェクトの会話など）セッションの id。"""
    unread = []
    rows = read(path, unread=unread)
    names = thread_names(rows)
    out, versions, spent = {}, {}, tokens(rows)
    for r in rows:
        if r["kind"] in NOT_OPERATIONS:
            continue
        v = versions.setdefault(r.get("version"), dict(version=r.get("version"), count=0, failed=0))
        v["count"] += 1
        v["failed"] += r["success"] == 0
        name = name_of(r, names)
        t = out.setdefault(name, dict(name=name, count=0, failed=0, start=r["ts"], end=r["ts"], tool_ms=0, tokens=None))
        t["count"] += 1
        t["failed"] += r["success"] == 0
        t["end"] = r["ts"]
        t["tool_ms"] += r["duration_ms"] or 0
    for key, (ts, used) in spent.items():
        name = names.get(key, key)
        t = out.setdefault(name, dict(name=name, count=0, failed=0, start=ts, end=ts, tool_ms=0, tokens=None))  # 実行ログを残す前に終わったスレッド
        t["tokens"] = [a + b for a, b in zip(t["tokens"] or [0] * 4, used)]
    return {"threads": sorted(out.values(), key=lambda t: t["start"]), "versions": sorted(versions.values(), key=lambda v: [int(n) for n in re.findall(r"\d+", v["version"] or "")]), "unread": sorted(set(unread)), "pcs": collected(rows)}


def tokens(rows):
    """スレッドかセッションごとの、トークンの合計。{id: (時刻, [入力, キャッシュの読み, キャッシュの書き, 出力])}

    クラウドのスレッドは、セッションログから保存した行（kind = usage、累積）のうち、モデルごとの最後の行を足す。
    PC のスレッドは、停止の行（累積）のうち、セッションとサブエージェントごとの最後の行を足す。"""
    last = {}
    for r in rows:
        if r["input_tokens"] is None:
            continue
        if r["kind"] == "usage":
            key, part, at = r["session"], ("usage", r["model"]), str(r["summary"])
        elif r["kind"] in ("stop", "subagent_stop"):
            key, part, at = r["source"] or r["session"], (r["kind"], r["agent_id"] if r["kind"] == "subagent_stop" else r["session"]), r["ts"]
        else:
            continue
        kept = last.setdefault(key, {})
        if part not in kept or at >= kept[part][0]:
            kept[part] = (at, r)
    out = {}
    for key, parts in last.items():
        if not key:
            continue
        only = [p for p in parts if p[0] == "usage"] or list(parts)  # usage は、サブエージェントの分も含む
        used = [parts[p][1] for p in only]
        out[key] = (max(r["ts"] for r in used), [sum(r[c] or 0 for r in used) for c in TOKENS])
    return out


def usage_rows(session, response):
    """セッションログを取得したツール（list_events）の結果から、トークンの累積を、モデルごとの 1 行にする。会話の内容は残さない。

    結果は {"ccr": {"data": [{"created_at", "result": {… "modelUsage": {モデル: …}}}]}} の JSON で、前後に説明の文が付く。summary は、累積の時刻（新しい行を選ぶため）。"""
    session = re.sub(r"^session_", "cse_", str(session or ""))
    text = response if isinstance(response, str) else "\n".join(c.get("text") or "" for c in response if isinstance(c, dict)) if isinstance(response, list) else json.dumps(response)
    if not re.fullmatch(r"cse_[A-Za-z0-9]+", session) or '"modelUsage"' not in text or (start := text.find('{"ccr"')) < 0:
        return []
    found = {}
    for e in json.JSONDecoder().raw_decode(text[start:])[0]["ccr"]["data"]:
        body = e.get("result") or {}
        for model, u in ((body.get("internal_anthropic_catchall") or body).get("modelUsage") or {}).items():
            if model not in found or e["created_at"] >= found[model]["summary"]:
                found[model] = dict(kind="usage", session=session, model=model, summary=e["created_at"], input_tokens=u.get("inputTokens"),
                                    cache_read_tokens=u.get("cacheReadInputTokens"), cache_write_tokens=u.get("cacheCreationInputTokens"), output_tokens=u.get("outputTokens"))
    return list(found.values())


# 端末の色などの制御文字（ESC [ … m など）。clip_error が途中で切った物は、終わりの文字か、ESC が無い
TERMINAL = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]?|(?<=\n…\n)\[[\d;:]*m")


def plain(text):
    """表示のために、端末の制御文字を除く。保存したログは変えない。"""
    return TERMINAL.sub("", text) if text else text


def failures(path):
    """失敗した操作を、ツールとエラーの内容ごとにまとめる。端末の制御文字は、除いてからまとめる。リポジトリは分けない。新しい順。

    戻り値: ([{tool, error, count, last（最後の行）, threads}], 読めなかったスレッドの id)。error が None の行は、エラーの内容を残す前のバージョンの分。"""
    rows = read(path, unread=(unread := []))
    names, out = thread_names(rows), {}
    for r in rows:
        if r["success"] != 0:
            continue
        error = plain(r.get("error"))
        g = out.setdefault((r["tool"], error), dict(tool=r["tool"], error=error, count=0, threads=[]))
        g["count"] += 1
        g["last"] = r
        if (name := name_of(r, names)) not in g["threads"]:
            g["threads"].append(name)
    return sorted(out.values(), key=lambda g: -g["last"]["ts"]), unread


def said_key(r):
    """発言の番号。said_after に渡す。"""
    return f"{r['source'] or r['session']}:{int(r['ts'] * 1000)}"


CLOCK_GAP = 120  # PC とクラウドの時計のずれとして許す秒数
PROJECT_CHAT = "project"  # プロジェクトの会話。スレッドの id が無い


def said(path):
    """利用者の発言。新しい順。戻り値: ([{key, ts, name（スレッド）, text}], 読めなかったスレッドの id)

    PC で動かすスレッドには、始めた会話に届いた発言も渡されるので、PC のログにも同じ発言が残る。クラウドのログに同じ文があれば、その PC の行は返さない。
    PC の行のスレッドが分かれば、そのスレッドとプロジェクトの会話の行だけと比べる。ほかのスレッドの短い同じ文（「お願い」など）で、PC だけに残った発言を消さないため。クラウドの行どうしは比べない。別の機会に書いた同じ文だから。"""
    rows = read(path, unread=(unread := []))
    names, out, cloud = thread_names(rows), [], {}
    talks = [(r, name_of(r, names), str(r["source"]).startswith("pc-")) for r in rows if r["kind"] == "said"]
    for r, name, pc in talks:
        if not pc:
            for place in (name if name.startswith("cmsg_") else PROJECT_CHAT, None):  # None は、すべての会話
                cloud.setdefault((place, r["summary"]), r["ts"])  # いちばん古い時刻。渡された発言は、それより後に PC に届く
    for r, name, pc in talks:
        places = (name.removesuffix("（PC）"), PROJECT_CHAT) if name.endswith("（PC）") else (None,)
        if pc and any(cloud.get((place, r["summary"]), float("inf")) < r["ts"] + CLOCK_GAP for place in places):
            continue
        out.append(dict(key=said_key(r), ts=r["ts"], name=name, text=r["summary"]))
    return out[::-1], unread


def said_after(path, key):
    """発言の後、同じ会話で次の発言が届くまでの操作。古い順。戻り値: (発言の行, 操作の行)。番号の発言が無ければ (None, [])"""
    rows = read(path)
    at = next((i for i, r in enumerate(rows) if r["kind"] == "said" and said_key(r) == key), None)
    if at is None:
        return None, []
    talk, tools, moved = rows[at], [], False
    for r in rows[at + 1:]:
        if (r["source"] or r["session"]) != (talk["source"] or talk["session"]):
            continue
        if r["kind"] == "said" and moved:  # 1 つの知らせに入った、続きの発言では止めない
            break
        moved = moved or r["kind"] != "said"
        if r["kind"] == "tool":
            tools.append(r)
    return talk, tools


# 利用者の指摘。追記のみなので、取り消しも 1 行で足す。適用範囲は tool 列に入れる（列を足すと、前のバージョンが PC のログを回収できなくなる）。
SCOPES = " ／ "  # まとめた適用範囲の区切り


def same_text(text):
    """同じ原文かを比べる形。改行と空白の違いは無視する。"""
    return "".join(str(text or "").split())


def remarks(path, repo=None, session=None):
    """取り消していない、利用者の指摘。新しい順。戻り値: ([{key, keys（まとめた全部の番号）, ts, name（スレッド）, text, scope, mine（この会話で保存したか）}], 読めなかったスレッドの id)

    ライブラリでは、プロジェクトの全部のスレッドの分。マシンの中の記録では、repo のリポジトリの分。
    同じ発言が 2 つのスレッドに届くと、それぞれが保存する。同時に保存すると、保存の前には分からないので、ここで 1 件にまとめ、適用範囲は全部を残す。"""
    rows = read(path, "WHERE kind IN ('remark', 'remark_cancel', 'prompt')", unread=(unread := []))
    names, found = thread_names(rows), {}
    gone = {r["summary"] for r in rows if r["kind"] == "remark_cancel"}
    for r in rows:
        if r["kind"] != "remark" or said_key(r) in gone or (r["source"] is None and repo and r["repo"] != repo):
            continue
        one = found.setdefault(same_text(r["summary"]), dict(key=said_key(r), keys=[], ts=r["ts"], name=name_of(r, names), text=r["summary"], scope=[], mine=False))
        one["keys"].append(said_key(r))
        if r["tool"] not in one["scope"]:
            one["scope"].append(r["tool"])
        one["mine"] = one["mine"] or mine(r, session)
    return [{**one, "scope": SCOPES.join(map(str, one["scope"]))} for one in found.values()][::-1], unread


def rules_read(path, session):
    """この会話で呼んだ、agent-coordinator の Skill の名前。サブエージェントが呼んだ物は含まない。"""
    rows = read(path, "WHERE kind = 'tool' AND tool = 'Skill' AND success = 1 AND agent_id IS NULL AND summary LIKE 'agent-coordinator:%'", own=True)
    return {r["summary"].split(":", 1)[1] for r in rows if mine(r, session)}


REMARKS_MAX = 9000  # 1 回に渡す、指摘の文字数


def new_remarks(repo, session, again=False):
    """この会話にまだ渡していない指摘。新しい順。返した物は、渡した物として保存する。

    渡した指摘と、この会話で保存した指摘は、会話の中に残っている。要約（compact）の後は残っていないことがあるので、もう一度、全部を返す。
    again=True（要約の直後）では、前に渡したかに関わらず、全部を返す。"""
    path = db_path()
    mark = lambda r: hashlib.sha256(f"{r['scope']}\n{r['text']}".encode()).hexdigest()[:8]
    rows = [r for r in read(path, "WHERE kind IN ('remark_check', 'compact')", own=True) if mine(r, session)]
    since = max((r["ts"] for r in rows if r["kind"] == "compact"), default=0)
    known = {m for r in rows if r["kind"] == "remark_check" and r["ts"] >= since for m in (r["summary"] or "").split()}
    found = [r for r in remarks(path, repo, session)[0] if again or mark(r) not in known and not (r["mine"] and r["ts"] >= since)]
    if found:
        record_here(repo=repo, session=session, kind="remark_check", summary=" ".join([f"指摘 {len(found)} 件を提示", *map(mark, found)]))
    return found


def remark_lines(found, room):
    """指摘の一覧の行。room 文字を超えるときは、古い物を省く。"""
    lines = []
    for n, r in enumerate(found):
        lines.append(f"- 適用範囲「{r['scope']}」：{r['text']}")
        if sum(map(len, lines)) > room:
            return [*lines[:-1], f"- ほか {len(found) - n} 件は、ツール remarks で読む"]
    return lines


def remarks_text(found):
    """会話に渡す、指摘の一覧。hook が 1 回に返せる 10,000 文字に収める。"""
    head = f"過去の指摘 {len(found)} 件（ユーザーの発言の原文、新しい順）。この作業に当てはまる物を選び、反しないように進める。終える前に、成果物をもう一度照合する"
    return "\n".join([head, *remark_lines(found, REMARKS_MAX)])


def save_remark(repo, scope, text, ts=None):
    """指摘を保存する。同じ原文と範囲の指摘がもうあれば、足さずに False を返す。"""
    path = db_path()
    text, scope = clip(text, REMARK_MAX), clip(scope)
    if any(same_text(r["text"]) == same_text(text) and scope in r["scope"].split(SCOPES) for r in remarks(path, repo)[0]):
        return False
    ts = ts or time.time()
    used = {int(r["ts"] * 1000) for r in read(path, "WHERE kind = 'remark'")}
    while int(ts * 1000) in used:  # 番号は時刻で決まるので、同じ時刻の指摘をずらす
        ts += 0.001
    record_here(repo=repo, session=session_id(), kind="remark", tool=scope, summary=text, ts=ts)
    return True


def cancel_remark(repo, key):
    """指摘を取り消す。戻り値: 取り消した指摘。その番号の指摘が無ければ None。同じ原文の指摘は、まとめて取り消す。"""
    found = next((r for r in remarks(db_path(), repo)[0] if key in r["keys"]), None)
    for each in found["keys"] if found else ():
        record_here(repo=repo, session=session_id(), kind="remark_cancel", summary=each)
    return found


# スレッドが担当している作業。始めるときに claim、終えるときに claim_end を足す。対象は tool 列、内容は summary 列に入れる。
def mine(r, session):
    """この会話の行か。クラウドのライブラリでは、1 つのファイルが 1 つの会話。"""
    return r["source"] == cloud_session() if r["source"] is not None else bool(session) and r["session"] == session


def claims(path, repo=None, session=None):
    """担当中の作業。始めた順。戻り値: ([{key, ts, name（スレッド）, target, work, last（スレッドの最後の操作の時刻。マシンの中の記録では None）, mine}], 読めなかったスレッドの id)

    終えた作業と、終わったローカルのスレッド（マージか片づけをした物）の作業は含まない。マシンの中の記録では、repo のリポジトリの分。"""
    rows = read(path, "WHERE kind IN ('claim', 'claim_end', 'prompt', 'thread_end', 'thread_merge') OR id = (SELECT MAX(id) FROM events)", unread=(unread := []))
    names, found, last = thread_names(rows), {}, {}
    for r in rows:
        if r["source"] is not None:
            last[r["source"]] = r["ts"]
        if r["kind"] == "claim" and not (r["source"] is None and repo and r["repo"] != repo):
            found[said_key(r)] = dict(key=said_key(r), ts=r["ts"], name=name_of(r, names), target=r["tool"], work=r["summary"], source=r["source"], mine=mine(r, session))
        elif r["kind"] == "claim_end":
            found.pop(r["summary"], None)
        elif r["kind"] in ("thread_end", "thread_merge") and r["thread"]:
            found = {k: c for k, c in found.items() if c["name"] != r["thread"]}
    return [{**c, "last": last.get(c.pop("source"))} for c in found.values()], unread


def save_claim(repo, session, target, work):
    """この会話の担当を保存する。同じ対象をもう担当していれば、足さずに False を返す。"""
    target = clip(target)
    if any(c["mine"] and c["target"] == target for c in claims(db_path(), repo, session)[0]):
        return False
    record_here(repo=repo, session=session, thread=os.environ.get("AGENT_COORDINATOR_THREAD"), kind="claim", tool=target, summary=work)
    return True


def end_claims(repo, session, key=None, name=None):
    """担当を終える。key があればその番号、name があればそのスレッドの全部、どちらも無ければこの会話の全部。戻り値: 終えた担当"""
    ended = [c for c in claims(db_path(), repo, session)[0] if (c["key"] == key if key else c["name"] == name if name else c["mine"])]
    for c in ended:
        record_here(repo=repo, session=session, kind="claim_end", summary=c["key"])
    return ended


def claim_line(c):
    when = lambda ts: datetime.datetime.fromtimestamp(ts).astimezone().strftime("%m-%d %H:%M %Z")
    return f"対象「{c['target']}」、内容「{c['work']}」、スレッド {c['name']}、開始 {when(c['ts'])}" + (f"、最後の操作 {when(c['last'])}" if c["last"] else "")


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


THREAD_KINDS = ("thread_start", "thread_resume", "accept", "accept_done", "thread_merge", "thread_end")


def _thread_rows(path, repo):
    return read(path, f"WHERE repo = ? AND kind IN ({','.join('?' * len(THREAD_KINDS))})", [repo, *THREAD_KINDS])


def acceptance(path, repo, thread):
    """スレッドの受け入れの一覧 [(番号, 指摘, 確認済みか)]。番号は、accept の行の順（1 から）。thread の最後の start より前の行は数えない。"""
    rows = [r for r in _thread_rows(path, repo) if r["thread"] == thread]
    start = max((i for i, r in enumerate(rows) if r["kind"] == "thread_start"), default=-1)
    rows = rows[start + 1:]
    items = [r["summary"] for r in rows if r["kind"] == "accept"]
    done = {r["summary"] for r in rows if r["kind"] == "accept_done"}
    return [(n, text, str(n) in done) for n, text in enumerate(items, 1)]


def open_threads(path, repo):
    """開始か再開のあと、merge か end がまだ無いスレッド [(名前, 最後の記録の時刻, 未確認の受け入れの件数)]。"""
    last = {}
    for r in _thread_rows(path, repo):
        if r["thread"] and r["kind"] in ("thread_start", "thread_resume", "thread_merge", "thread_end"):
            last[r["thread"]] = r
    out = []
    for name, r in last.items():
        if r["kind"] in ("thread_start", "thread_resume"):
            pending = sum(1 for _, _, done in acceptance(path, repo, name) if not done)
            out.append((name, r["ts"], pending))
    return out


def context_text(path, repo, now=None, rows=20, width=80, threads_max=10):
    """コーディネーターの会話に入れる、記録の要約。入れるものが無ければ空文字。"""
    now = time.time() if now is None else now
    threads = open_threads(path, repo)
    ops = [r for r in _thread_rows(path, repo) if r["kind"] in ("thread_start", "thread_resume", "accept", "thread_merge", "thread_end")][-rows:]
    if not threads and not ops:
        return ""
    lines = ["## 記録から（スレッドの操作。全体は thread.py events で読める）"]
    if threads:
        lines.append("未完のスレッド：")
        threads = sorted(threads, key=lambda x: -x[1])
        for name, ts, pending in threads[:threads_max]:
            extra = f"、受け入れの未確認 {pending} 件" if pending else ""
            lines.append(f"- {name}（最後の操作 {int((now - ts) // 60)} 分前{extra}）")
        if len(threads) > threads_max:
            lines.append(f"- ほか {len(threads) - threads_max} 件（thread.py list で読める）")
    if ops:
        lines.append("最近の操作：")
        for r in ops:
            when = time.strftime("%m-%d %H:%M", time.localtime(r["ts"]))
            lines.append(f"- {when} {r['kind']} {r['thread'] or '-'} {clip(r['summary'], width)}")
    return "\n".join(lines)


# 費用の換算（基準入力トークン。読み 0.1、書き 2（1 時間のキャッシュ）、出力 5）。実測と公式の料金比に基づく目安。
COST_WEIGHT = dict(input=1.0, read=0.1, write=2.0, output=5.0)


def _cost(i, r, w, o):
    return i * COST_WEIGHT["input"] + r * COST_WEIGHT["read"] + w * COST_WEIGHT["write"] + o * COST_WEIGHT["output"]


def projects_dir():
    """Claude Code の会話の記録の保存先。"""
    root = os.environ.get("CLAUDE_CONFIG_DIR")
    return pathlib.Path(root) / "projects" if root else pathlib.Path.home() / ".claude" / "projects"


def first_turn_write(session, projects=None):
    """セッションの会話の記録で、最初の応答が書いたキャッシュ（初回の文脈を読み込ませた分）のトークン数。記録が読めなければ None。

    停止の記録は、スレッドが 1 回のターンで終わると 1 件しか無く、「初回」と「全体」を分けられない。そのため、会話の記録から読む。
    """
    if not session or "/" in session:
        return None
    for path in (projects or projects_dir()).glob(f"*/{session}.jsonl"):
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    m = json.loads(line).get("message") or {}
                except ValueError:
                    continue
                u = m.get("usage")
                if m.get("role") == "assistant" and isinstance(u, dict):
                    return (u.get("cache_creation_input_tokens") or 0) + (u.get("input_tokens") or 0)
        except (OSError, ValueError):
            return None
    return None


def expired_rewrites(session, projects=None, ttl=3600):
    """セッションの会話の記録で、前の応答から ttl 秒（キャッシュの期限。実測で 1 時間）を超えてあいた後の、最初の応答が書いたキャッシュ。

    再開や、長い待ちの後に、同じ文脈を読み直した量にあたる。戻り値は (回数, 書き込みトークン数)。記録が読めなければ None。
    """
    if not session or "/" in session:
        return None
    for path in (projects or projects_dir()).glob(f"*/{session}.jsonl"):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, ValueError):
            return None
        count, written, prev = 0, 0, None
        seen = set()
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            m = d.get("message") or {}
            u = m.get("usage")
            if m.get("role") != "assistant" or not isinstance(u, dict) or m.get("id") in seen:
                continue
            seen.add(m.get("id"))
            try:
                at = datetime.datetime.fromisoformat(str(d.get("timestamp")).replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            if prev is not None and at - prev > ttl:
                count += 1
                written += (u.get("cache_creation_input_tokens") or 0) + (u.get("input_tokens") or 0)
            prev = at
        return count, written
    return None


def _thread_row(name, tools):
    """実績の 1 行。tool は、スレッドの実行環境（記録に無い古いスレッドは claude）。tokens_known は、トークンを記録しているか。"""
    return dict(name=name, tool=tools.get(name, "claude"), tokens_known=True, model=None, sessions=0, prs=0, accepts=0, tokens=[0, 0, 0, 0], cost=0.0, first_write=None, first_base=0.0, unknown=0, expired=0, expired_write=0.0)


def cost_report(path, repo, reuse_window=3600, projects=None):
    """スレッドごとの実績。トークンは、セッションごとの最後の停止の累積と、サブエージェントごとの最後の停止の累積を足す。

    戻り値: {"threads": [{name, model, sessions, prs, accepts, tokens(i, r, w, o), cost, first_write}], "total_cost", "first_write_cost",
             "reused": [(新しく始めたスレッド, 前のスレッド, 間隔の秒)]}
    expired は、前の応答から 1 時間を超えてあいた後の最初の応答の数（キャッシュの期限切れで、文脈を読み直した回数）、expired_write は、その書き込み。
    first_write は、各セッションの最初の応答が書いたキャッシュ（初回の文脈を読み込ませた分。会話の記録から読む）。読めないセッションは数えず、
    first_base は、読めたセッションの費用（割合の分母）。unknown は、読めなかったセッション数。
    reused は、あるスレッドの merge か end から reuse_window 秒以内に、別のスレッドを新しく始めた組（同じ文脈を読み直した可能性がある）。
    """
    rows = read(path, "WHERE repo = ?", [repo])
    if not rows:
        return {"threads": [], "total_cost": 0.0, "first_write_cost": 0.0, "first_base_cost": 0.0, "unknown": 0, "reused": [], "expired": 0, "expired_write_cost": 0.0}
    session_thread, tools = {}, {}
    for r in rows:
        if r["thread"] and r["kind"] in ("thread_start", "thread_resume") and r["summary"]:
            for part in r["summary"].split():
                if part.startswith("session="):
                    session_thread[part[8:]] = r["thread"]
                elif part.startswith("tool="):
                    tools[r["thread"]] = part[5:]
    for r in rows:
        if r["thread"] and r["session"]:
            session_thread.setdefault(r["session"], r["thread"])
    last, first = {}, {}
    for r in rows:
        if r["kind"] not in ("stop", "subagent_stop") or r["input_tokens"] is None:
            continue
        key = ("a", r["agent_id"]) if r["kind"] == "subagent_stop" else ("s", r["session"])
        r = dict(r, thread=r["thread"] or session_thread.get(r["session"]))
        last[key] = r
        first.setdefault(key, r)
    threads = {}
    for key, r in last.items():
        name = r["thread"]
        if not name:
            continue
        th = threads.setdefault(name, _thread_row(name, tools))
        vals = [r["input_tokens"] or 0, r["cache_read_tokens"] or 0, r["cache_write_tokens"] or 0, r["output_tokens"] or 0]
        th["tokens"] = [a + b for a, b in zip(th["tokens"], vals)]
        th["cost"] += _cost(*vals)
        if key[0] == "s":
            th["sessions"] += 1
            th["model"] = th["model"] or r["model"]
            ex = expired_rewrites(key[1], projects)
            if ex is not None:
                th["expired"] += ex[0]
                th["expired_write"] += ex[1] * COST_WEIGHT["write"]
            written = first_turn_write(key[1], projects)
            if written is None:
                th["unknown"] += 1
            else:
                th["first_write"] = (th["first_write"] or 0.0) + written * COST_WEIGHT["write"]
                th["first_base"] += _cost(*vals)
    for name, where in tools.items():
        # トークンの記録が無いスレッド（0.60.0 より前の、Codex のスレッドなど）も、実行環境 ・ マージ ・ 受け入れの指摘を数える行を足す
        if where != "claude" and name not in threads:
            threads[name] = dict(_thread_row(name, tools), tokens_known=False)
    for r in rows:
        if r["thread"] in threads:
            if r["kind"] == "thread_merge":
                threads[r["thread"]]["prs"] += 1
            elif r["kind"] == "accept":
                threads[r["thread"]]["accepts"] += 1
    ended, reused, started = {}, [], {}
    for r in rows:
        if not r["thread"]:
            continue
        if r["kind"] in ("thread_merge", "thread_end"):
            ended[r["thread"]] = r["ts"]
        elif r["kind"] == "thread_start" and r["thread"] not in started:
            started[r["thread"]] = r["ts"]
            prior = [(n, ts) for n, ts in ended.items() if n != r["thread"] and 0 <= r["ts"] - ts <= reuse_window]
            if prior:
                n, ts = max(prior, key=lambda x: x[1])
                reused.append((r["thread"], n, int(r["ts"] - ts)))
    ordered = sorted(threads.values(), key=lambda x: -x["cost"])
    return {"threads": ordered, "total_cost": sum(x["cost"] for x in ordered),
            "first_write_cost": sum(x["first_write"] or 0.0 for x in ordered), "first_base_cost": sum(x["first_base"] for x in ordered),
            "unknown": sum(x["unknown"] for x in ordered), "reused": reused,
            "expired": sum(x["expired"] for x in ordered), "expired_write_cost": sum(x["expired_write"] for x in ordered)}
