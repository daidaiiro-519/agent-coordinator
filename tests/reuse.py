"""実際のモデルで動かした会話の結果を保存し、条件が同じ会話では、モデルを動かさずに、保存した結果を戻す（talk.py と smoke_*.py が使う）。

判定だけを直して検証をやり直すときに、会話をもう一度動かさないため。判定は保存せず、毎回やり直す。
条件（Claude Code の版、プラグイン、依頼文、元のファイル、起動の引数、代わりのツール、前の会話など）のどれか 1 つでも違えば、必ず動かす。
verify.py が環境変数 SMOKE_STORE に保存先を渡したときだけ働く。smoke_*.py を直接動かすと、毎回モデルを動かす。
"""
import contextlib
import functools
import hashlib
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import threading
import time

LOCK = threading.Lock()
KEEP = 3  # 依頼 1 件につき残す結果の数。直した内容を戻したときにも使えるようにする
PROJECTS = pathlib.Path.home() / ".claude/projects"  # 会話の記録。続きの会話（--continue）が読む


def store():
    return pathlib.Path(os.environ["SMOKE_STORE"]) if os.environ.get("SMOKE_STORE") else None


@functools.cache
def version():
    return subprocess.run([shutil.which("claude"), "--version"], capture_output=True, text=True, encoding="utf-8", check=True, stdin=subprocess.DEVNULL).stdout.strip()


def slug(folder):
    return re.sub(r"[^A-Za-z0-9]", "-", str(folder))


def records(folder):
    """folder で動かした会話の記録の場所。中の worktree（.claude/worktrees）の会話も含める"""
    return [p for p in PROJECTS.glob(f"{slug(folder)}*") if p.name == slug(folder) or p.name.startswith(f"{slug(folder)}--")]


def room(name, home=True):
    """テストの一時フォルダを作る。結果を使い回すときは、会話の記録やログにフォルダの場所が入るので、毎回同じ場所にする。"""
    parent = pathlib.Path.home() if home else pathlib.Path(tempfile.gettempdir())
    if not store():
        return pathlib.Path(tempfile.mkdtemp(prefix=f"{name}-", dir=parent))
    root = parent / f"smoke-{name}"
    for old in (root, *PROJECTS.glob(f"{slug(root)}*")):
        shutil.rmtree(old, ignore_errors=True)
    root.mkdir()
    return root


def fill(text):
    """<<now>> と <<now-30>>（30 分前）を、動かすときの時刻にする。条件には、時刻でなく、この書き方が入る。"""
    return re.sub(r"<<now([+-]\d+)?>>", lambda m: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + int(m[1] or 0) * 60)), text)


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def contents(*places):
    """{ファイル: 内容のハッシュ}。動かすたびに変わる物（Git の中身、ログ、キャッシュ）は除く。"""
    found = {}
    for place in map(pathlib.Path, places):
        for f in sorted(place.rglob("*")) if place.is_dir() else [place]:
            inside = [place.name, *f.relative_to(place).parts]
            if any(x.endswith(".git") or x == "__pycache__" or ".db" in x for x in inside):
                continue
            if f.is_symlink() or f.is_file():
                found["/".join(inside)] = "link" if f.is_symlink() else digest(f.read_bytes())
    return found


def changed(old, new):
    """前に動かしたときと違う条件の説明"""
    if old["前の会話"] != new["前の会話"]:
        return "前の依頼"
    names = []
    for k in new:
        if old.get(k) == new[k]:
            continue
        if isinstance(new[k], dict) and isinstance(old.get(k), dict):
            files = sorted(f for f in old[k].keys() | new[k].keys() if old[k].get(f) != new[k].get(f))
            names.append(f"{k}（{'、'.join(files[:3])}{f' ほか {len(files) - 3} 件' if len(files) > 3 else ''}）")
        else:
            names.append(k)
    return "、".join(names)


def shift(file, seconds):
    """保存したログの時刻を、今に合わせてずらす。続きの会話で、長い時間がたったことにならないようにする。"""
    with contextlib.closing(sqlite3.connect(file, timeout=5)) as con, con:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'events'").fetchone():
            return
        con.execute("DROP TRIGGER IF EXISTS events_no_update")  # ログは追記だけなので、ずらす間だけ外す。次に書くときに戻る
        con.execute("UPDATE events SET ts = ts + ?", [seconds])


def note(**line):
    """動かしたか、使い回したかを、verify.py に伝える"""
    if os.environ.get("SMOKE_REPORT"):
        with LOCK, open(os.environ["SMOKE_REPORT"], "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")


class Kept:
    """1 つの会話の、結果の保存と使い回し。続きの依頼は、前の依頼の条件も引き継ぐ。"""

    def __init__(self, name):
        self.name, self.turn, self.key, self.did, self.at = name, 0, "", [], time.time()

    def step(self, *what):
        """ファイルに表れない準備（ログの変更、Git の操作など）を、条件に加える。"""
        self.did.append([str(x) for x in what])

    def after(self, *others):
        """ほかの会話の結果を使う会話で、その会話の条件も加える。準備だけをして、まだ動かしていない会話の分も入る。"""
        self.did.append([[o.key, *o.did] for o in others])

    def run(self, parts, folder, places, call):
        """parts（条件）が前と同じなら、保存した結果を戻す。違えば call() を動かし、(成功したか, 戻り値) を受け取って保存する。
        folder は会話を動かすフォルダ、places は会話が変えるファイルとフォルダ（無い物も書ける）。戻り値: call の戻り値"""
        self.turn += 1
        parts = {"Claude Code の版": version(), **parts, "ファイル": contents(*(p for p in places() if p.exists())), "準備": self.did, "前の会話": self.key}
        self.did, self.key = [], digest([self.name, self.turn, parts])
        box = store() and store() / f"{self.name}-{self.turn}"
        kept = box and box / f"{self.key}.tar.gz"
        if kept and kept.exists():
            saved = json.loads(kept.with_name(f"{self.key}.json").read_text(encoding="utf-8"))
            self.restore(kept, saved, (*places(), *records(folder)))
            print(f"[{self.name}] {self.turn} 件目の依頼：条件が同じなので、保存した結果を使う", flush=True)
            note(name=self.name, turn=self.turn, reused=True)
            return saved["value"]
        old = sorted(box.glob("*.json"), key=lambda p: json.loads(p.read_text(encoding="utf-8"))["at"]) if box and box.exists() else []
        why = "変わった物：" + changed(json.loads(old[-1].read_text(encoding="utf-8"))["parts"], parts) if old else "保存した結果が無い"
        if box:
            print(f"[{self.name}] {self.turn} 件目の依頼：動かす（{why}）", flush=True)
        note(name=self.name, turn=self.turn, reused=False, why=why)
        ok, value = call()
        self.at = time.time()
        if kept and ok:
            self.save(kept, {"at": self.at, "parts": parts, "value": value}, (*places(), *records(folder)))
        return value

    def save(self, kept, saved, places):
        kept.parent.mkdir(parents=True, exist_ok=True)
        half = kept.with_suffix(".half")
        with tarfile.open(half, "w:gz") as tar:
            for p in {p for p in places if p.exists()}:
                tar.add(p, arcname=str(p.relative_to("/")))
        kept.with_name(f"{self.key}.json").write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        for old in sorted(kept.parent.glob("*.json"), key=lambda p: json.loads(p.read_text(encoding="utf-8"))["at"])[:-KEEP]:
            old.unlink()
            old.with_name(f"{old.stem}.tar.gz").unlink(missing_ok=True)
        half.rename(kept)  # 途中で止まった保存を、次の検証で使わない

    def restore(self, kept, saved, places):
        for p in places:
            shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
        with tarfile.open(kept) as tar:
            tar.extractall("/", filter="tar")
            logs = [pathlib.Path("/", n) for n in tar.getnames() if n.endswith(".db")]
        for log in logs:
            shift(log, time.time() - saved["at"])
        self.at = saved["at"]
