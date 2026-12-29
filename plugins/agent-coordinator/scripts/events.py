"""イベントの記録（SQLite、追記のみ）。hooks/record_event.py と scripts/thread.py が使う。

記録は、運用とハーネスの改善に使うデータとして残す。ここでは保存と取り出しだけを行い、集計や効果の判断はしない（取り出した行をもとに、AI が行う）。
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
STOP_MAX = 5000  # hook が止めた操作の内容（JSON。中の文は stops.py が短くする）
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
ADDED = ("version", "error")  # 0.47.0 で足した列。前のバージョンのファイルには無い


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
        fields["summary"] = clip(fields["summary"], {"accept": ACCEPT_MAX, "said": SAID_MAX, "hook_stop": STOP_MAX, "standards": STOP_MAX}.get(fields.get("kind"), SUMMARY_MAX))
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


CLOCK_GAP = 120  # PC とクラウドの時計のずれとして許す秒数
PROJECT_CHAT = "project"  # プロジェクトの会話。スレッドの id が無い


def key_of(r):
    """行の番号。find の after と、担当の終了に渡す。"""
    return f"{r['source'] or r['session']}:{int(r['ts'] * 1000)}"


def repeated(rows, names):
    """同じ発言が、もう 1 つの会話にも残っている、PC の発言の行の番号。

    PC で動かすスレッドには、始めた会話に届いた発言も渡されるので、PC のログにも同じ発言が残る。
    PC の行のスレッドが分かれば、そのスレッドとプロジェクトの会話の行だけと比べる。ほかのスレッドの短い同じ文（「お願い」など）で、PC だけに残った発言を消さないため。クラウドの行どうしは比べない。別の機会に書いた同じ文だから。"""
    cloud, out = {}, set()
    talks = [(r, name_of(r, names), str(r["source"]).startswith("pc-")) for r in rows if r["kind"] == "said"]
    for r, name, pc in talks:
        if not pc:
            for place in (name if name.startswith("cmsg_") else PROJECT_CHAT, None):  # None は、すべての会話
                cloud.setdefault((place, r["summary"]), r["ts"])  # いちばん古い時刻。渡された発言は、それより後に PC に届く
    for r, name, pc in talks:
        places = (name.removesuffix("（PC）"), PROJECT_CHAT) if name.endswith("（PC）") else (None,)
        if pc and any(cloud.get((place, r["summary"]), float("inf")) < r["ts"] + CLOCK_GAP for place in places):
            out.add(key_of(r))
    return out


def find(path, count=30, kind=None, thread=None, text=None, failed=False, after=None, repo=None):
    """条件に合うログの行。古い順で、新しい方から count 件（after があれば、その行の後の、同じ会話の行を、古い方から count 件）。

    kind は行の種類、thread はスレッドの id か名前、text は要約 ・ エラー ・ ツールの名前に含まれる語、repo はリポジトリのパス（ライブラリでは使わない）。渡さなければ、全部のスレッドの分。
    戻り値: ([行（name はスレッドの名前、key は番号）], 条件に合う全部の件数, 読めなかったスレッドの id)。after の行が無ければ、件数は None。"""
    rows = read(path, unread=(unread := []))
    names = thread_names(rows)
    skip = repeated(rows, names)
    if after:
        at = next((i for i, r in enumerate(rows) if key_of(r) == after), None)
        if at is None:
            return [], None, unread
        where = lambda r: r["source"] or r["session"]
        rows = [r for r in rows[at + 1:] if where(r) == where(rows[at])]
    out = []
    for r in rows:
        name, error = name_of(r, names), plain(r.get("error"))
        if kind and r["kind"] != kind or failed and r["success"] != 0 or thread and thread not in (name, name.removesuffix("（PC）"), r["source"], r["session"]):
            continue
        if text and text not in "\n".join(filter(None, (r["summary"], error, r["tool"]))) or r["source"] is None and repo and r["repo"] != repo or key_of(r) in skip and r["kind"] == "said":
            continue
        out.append({**r, "name": name, "key": key_of(r), "error": error})
    return out[:count] if after else out[-count:], len(out), unread


def collected(path):
    """回収済みの PC のログ。{PC の id: 最後の行の id}"""
    last = {}
    for r in read(path, "WHERE id = (SELECT MAX(id) FROM events)"):
        if str(r["source"]).startswith("pc-"):
            pc = r["source"].split("-")[1]
            last[pc] = max(last.get(pc, 0), r["id"])
    return last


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
    if r["kind"] == "usage":  # ほかのスレッドのセッションログを読んだ会話が、そのスレッドの分として保存した行
        return names.get(r["session"], r["session"])
    return names.get(r["source"], r["source"]) if r["source"] else r["thread"] or names.get(r["session"]) or r["session"] or "-"


def rules_read(path, session):
    """この会話で呼んだ、agent-coordinator の Skill の名前。サブエージェントが呼んだ物は含まない。"""
    rows = read(path, "WHERE kind = 'tool' AND tool = 'Skill' AND success = 1 AND agent_id IS NULL AND summary LIKE 'agent-coordinator:%'", own=True)
    return {r["summary"].split(":", 1)[1] for r in rows if mine(r, session)}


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


# プロジェクトの指示の「守ること」。指示の変更は、動作中のスレッドに届かない（会話の要約の後も、始めた時点の指示のまま）。
# そこで、コーディネーターが書き換えたときに保存し、変更の前に始まった会話に、hook が渡す。
def standards_in(text):
    """指示の全文から、見出し「守ること」の節の行を取り出す。次の、同じか上の階層の見出しまで。"""
    found = re.search(r"^(#{1,6})[ \t]*守ること[ \t]*$", str(text or ""), re.M)
    if not found:
        return []
    rest = re.split(rf"^#{{1,{len(found.group(1))}}}[ \t]", text[found.end():], maxsplit=1, flags=re.M)[0]
    return [line.rstrip() for line in rest.splitlines() if line.strip()]


def save_standards(repo, session, text):
    """「守ること」が前と変わったときだけ保存する。"""
    if not isinstance(text, str) or not library():
        return False
    lines, before = standards_in(text), read(db_path(), "WHERE kind = 'standards'", unread=[])
    if lines == (json.loads(before[-1]["summary"]) if before else []):
        return False
    record_here(repo=repo, session=session, kind="standards", summary=json.dumps(lines, ensure_ascii=False))
    return True


def standards_due(compact=False):
    """この会話に渡す「守ること」の行。会話が始まった後の変更だけが対象で、同じ内容は、要約（compact）までに 1 回だけ渡す。要らないときは None、無くなったときは空。"""
    saved = read(db_path(), "WHERE kind = 'standards'", unread=[]) if library() else []
    if not saved:
        return None
    new = saved[-1]
    own = [r for r in read(db_path(), "WHERE kind = 'standards_shown' OR id = (SELECT MIN(id) FROM events)", own=True) if r["source"] == cloud_session()]
    if not own or own[0]["ts"] > new["ts"]:
        return None
    if not compact and (new["source"] == cloud_session() or any(r["kind"] == "standards_shown" and r["ts"] > new["ts"] for r in own)):
        return None
    return json.loads(new["summary"])


# 端末の色などの制御文字（ESC [ … m など）。clip_error が途中で切った物は、終わりの文字か、ESC が無い
TERMINAL = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]?|(?<=\n…\n)\[[\d;:]*m")


def plain(text):
    """表示のために、端末の制御文字を除く。保存したログは変えない。"""
    return TERMINAL.sub("", text) if text else text


# スレッドが担当している作業。始めるときに claim、終えるときに claim_end を足す。対象は tool 列、内容は summary 列に入れる。
def mine(r, session):
    """この会話の行か。クラウドのライブラリでは、1 つのファイルが 1 つの会話。"""
    return r["source"] == cloud_session() if r["source"] is not None else bool(session) and r["session"] == session


def when(ts):
    return datetime.datetime.fromtimestamp(ts).astimezone().strftime("%m-%d %H:%M %Z")


def claims(path, repo=None, session=None):
    """担当中の作業。始めた順。戻り値: ([{key, ts, name（スレッド）, target, work, last（スレッドの最後の操作の時刻。マシンの中の記録では None）, mine}], 読めなかったスレッドの id)

    終えた作業と、終わったローカルのスレッド（マージか片づけをした物）の作業は含まない。マシンの中の記録では、repo のリポジトリの分。"""
    rows = read(path, "WHERE kind IN ('claim', 'claim_end', 'prompt', 'thread_end', 'thread_merge') OR id = (SELECT MAX(id) FROM events)", unread=(unread := []))
    names, found, last = thread_names(rows), {}, {}
    for r in rows:
        if r["source"] is not None:
            last[r["source"]] = r["ts"]
        if r["kind"] == "claim" and not (r["source"] is None and repo and r["repo"] != repo):
            found[key_of(r)] = dict(key=key_of(r), ts=r["ts"], name=name_of(r, names), target=r["tool"], work=r["summary"], source=r["source"], mine=mine(r, session))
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
    return f"対象「{c['target']}」、内容「{c['work']}」、スレッド {c['name']}、開始 {when(c['ts'])}" + (f"、最後の操作 {when(c['last'])}" if c["last"] else "")


# 確認のカード。出したときに card、回答か取り下げで card_end を足す。質問は tool 列、カードの id は summary 列に入れる。
# Claude Projects の一覧は、カードを出した後に別の作業が続くと、回答の無いカードを「Waiting on you」に出さないことがあるため、ここで分かるようにする。
CARD = re.compile(r"cmsg_\w+")
ANSWERED = re.compile(r"<system-note>decision_id=(cmsg_\w+)</system-note>")


def card_rows(data):
    """hook の入力から、カードの投稿、回答、取り下げの行を作る。"""
    tool, given, text = str(data.get("tool_name")), data.get("tool_input") or {}, str(data.get("prompt") or "")
    if data.get("hook_event_name") == "UserPromptSubmit":
        return [dict(kind="card_end", summary=card) for card in dict.fromkeys(ANSWERED.findall(text))] if '<wake reason="decision-chosen"' in text else []
    if data.get("hook_event_name") != "PostToolUse":
        return []
    if tool.endswith(("__request_decision", "__ask_decision")):
        found = CARD.search(json.dumps(data.get("tool_response"), ensure_ascii=False))
        return [dict(kind="card", tool=clip(given.get("question")), summary=found.group(0))] if found else []
    if tool.endswith("__close_decision") and given.get("message_id"):
        return [dict(kind="card_end", summary=given["message_id"])]
    if tool.endswith("__set_thread_resolved") and str(given.get("resolved")).lower() == "true":
        return [dict(kind="card_end", summary=c["card"]) for c in cards(db_path(), data.get("session_id")) if (c["name"] == given["thread_id"] if given.get("thread_id") else c["mine"])]
    return []


def cards(path, session=None):
    """回答の無いカード。出した順。同じカードは、1 件だけ。戻り値: [{card, ts, name（スレッド）, question, mine}]"""
    rows = read(path, "WHERE kind IN ('card', 'card_end', 'prompt')", unread=[])
    names, ended = thread_names(rows), {r["summary"] for r in rows if r["kind"] == "card_end"}
    return list({r["summary"]: dict(card=r["summary"], ts=r["ts"], name=name_of(r, names), question=r["tool"], mine=mine(r, session)) for r in rows if r["kind"] == "card" and r["summary"] not in ended}.values())


def card_line(c):
    link = f"、リンク #{c['name']}/{c['card']}" if CARD.fullmatch(c["name"]) else ""
    return f"質問「{c['question']}」、スレッド {c['name']}、投稿 {when(c['ts'])}{link}"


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


