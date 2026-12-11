"""PR の差分を、承認の画面の JSON の review.hunks に書き入れ、変わった所からの参照を確かめる。

書き入れる：gh pr diff <URL> | python3 hunks.py <承認の画面の JSON>
  差分のひと続きごとに、統一差分の形（消した行 − ・ 足した行 ＋ ・ 前後の変わらない行）で書き入れ、id ・ ファイル ・ 行の数 ・ 最初の変わった行を一覧で出す。
  変わった所（changes）の diffs には、この id と、見せる行の範囲（一覧の行の数の中で、1 から数える）を書く。
  id は、ファイルと最初の変わった行から作るので、PR にコミットが増えて実行し直しても、同じ所は同じ id になる。
  Markdown のファイル（.md）は、行ごとに描く形（見出し ・ 表の行 ・ 箇条 ・ 段落 ・ コード）と、消した行と足した行の対で変わった語の印を書き入れる。
  変わった行のひと続き（消した行と足した行が続く所）に、範囲の id（range）を付ける。
  変わった所（changes）の diffs の notes に、範囲の id ごとの理由 ・ 意図 ・ 根拠を書く。
確かめる：python3 hunks.py --check <承認の画面の JSON>
  差分の id と行の範囲 ・ 信じてよいかの対象 ・ 変わった所の id の重なり ・ その他の変更の理由を確かめ、
  shape と同じ形（ok ・ violations）で返す。違反があれば終了コード 1。描く前に実行する。
標準ライブラリだけを使う。
"""

import hashlib
import json
import re
import sys

import difflib

TOKEN = re.compile(r"[A-Za-z0-9_]+|\s+|.", re.S)
INLINE = re.compile(r"`[^`]+`|\*\*[^*]+\*\*")
LIST = re.compile(r"^(\s*)(?:[-*+]|\d+\.)\s+")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*$|^\s*(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{1,6})\s+")
SEPARATOR = re.compile(r"^\|?[\s:|-]+\|?$")
HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
NO_TEXT = "中身の差分なし（バイナリ ・ 名前の変更 ・ 権限の変更など）"


def strip_prefix(target):
    return target[2:] if target[:2] in ("a/", "b/") else target


def parse(text):
    files = []
    cur_file = None
    hunk = None
    old = new = old_left = new_left = 0

    for line in text.splitlines():
        in_body = hunk is not None and (old_left > 0 or new_left > 0)
        if in_body and line[:1] in ("-", "+", " ", ""):
            body = line[1:]
            if line[:1] == "-":
                hunk["lines"].append({"sign": "-", "n": old, "text": body})
                old += 1
                old_left -= 1
            elif line[:1] == "+":
                hunk["lines"].append({"sign": "+", "n": new, "text": body})
                new += 1
                new_left -= 1
            else:
                hunk["lines"].append({"sign": " ", "n": new, "text": body})
                old += 1
                new += 1
                old_left -= 1
                new_left -= 1
            continue
        if hunk is not None:
            hunk = None
        if line.startswith("\\"):
            continue
        if line.startswith("diff --git "):
            m = re.match(r"^diff --git a/(.+) b/(.+)$", line)
            cur_file = {"path": m.group(2) if m else line[11:], "hunks": []}
            files.append(cur_file)
        elif cur_file is not None and line.startswith("--- ") and not cur_file["hunks"]:
            source = line[4:].strip()
            if source != "/dev/null":
                cur_file["path"] = strip_prefix(source)
        elif cur_file is not None and line.startswith("+++ ") and not cur_file["hunks"]:
            target = line[4:].strip()
            if target != "/dev/null":
                cur_file["path"] = strip_prefix(target)
        elif cur_file is not None and line.startswith("@@"):
            m = HEADER.match(line)
            if not m:
                continue
            old, new = int(m.group(1)), int(m.group(3))
            old_left = int(m.group(2)) if m.group(2) is not None else 1
            new_left = int(m.group(4)) if m.group(4) is not None else 1
            hunk = {"lines": []}
            cur_file["hunks"].append(hunk)

    out, seen = [], {}
    for f in files:
        parts = f["hunks"] or [{"lines": [], "note": NO_TEXT}]
        for h in parts:
            first = next((x["text"] for x in h["lines"] if x["sign"] != " "), "")
            base = "h" + hashlib.sha1(f'{f["path"]}\n{first}'.encode("utf-8")).hexdigest()[:6]
            seen[base] = seen.get(base, 0) + 1
            hid = base if seen[base] == 1 else f"{base}-{seen[base]}"
            hunk = {"id": hid, "path": f["path"], **h}
            # 変わった行のひと続きごとに、範囲の id を付ける。ファイル ・ 前の行 ・ ひと続きの全部の行から作るので、
            # コミットが増えて上に別の変更ができても、同じ所は同じ id になる
            runs, cur = [], None
            for i, x in enumerate(hunk["lines"]):
                if x["sign"] == " ":
                    cur = None
                    continue
                if cur is None:
                    cur = [i]
                    runs.append(cur)
                else:
                    cur.append(i)
            taken = {}
            for run in runs:
                before = hunk["lines"][run[0] - 1]["text"] if run[0] > 0 else ""
                body = "\n".join(hunk["lines"][i]["sign"] + hunk["lines"][i]["text"] for i in run)
                base = "r" + hashlib.sha1(f'{f["path"]}\n{before}\n{body}'.encode("utf-8")).hexdigest()[:6]
                taken[base] = taken.get(base, 0) + 1
                for i in run:
                    hunk["lines"][i]["range"] = base if taken[base] == 1 else f"{base}-{taken[base]}"
            if f["path"].endswith(".md"):
                if markdown(hunk["lines"]) is not False:
                    hunk["view"] = "markdown"
            out.append(hunk)
    return out


def marks(a, b):
    """2 つの行で、変わった文字の位置（語は英数字のまとまり、ほかは 1 字ずつ）を返す。"""
    ta, tb = TOKEN.findall(a), TOKEN.findall(b)
    ma, mb = [False] * len(a), [False] * len(b)
    pa = [0]
    for x in ta:
        pa.append(pa[-1] + len(x))
    pb = [0]
    for x in tb:
        pb.append(pb[-1] + len(x))
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
        if op != "equal":
            for k in range(pa[i1], pa[i2]):
                ma[k] = True
            for k in range(pb[j1], pb[j2]):
                mb[k] = True
    return ma, mb


def parts(text, start, end, mark):
    """text[start:end] を、コード ・ 太字 ・ 地の文と、変わった印で分けた部分の列にする。記号（` と **）は除く。"""
    out = []

    def add(s, e, style):
        k = s
        while k < e:
            m = mark[k] if mark else False
            j = k
            while j < e and (mark[j] if mark else False) == m:
                j += 1
            part = {"text": text[k:j]}
            if style:
                part[style] = True
            if m:
                part["mark"] = True
            out.append(part)
            k = j

    k = start
    for m in INLINE.finditer(text, start, end):
        add(k, m.start(), None)
        if m.group().startswith("`"):
            add(m.start() + 1, m.end() - 1, "code")
        else:
            add(m.start() + 2, m.end() - 2, "bold")
        k = m.end()
    add(k, end, None)
    for x in out:
        x["text"] = x["text"].replace("\\|", "|")  # 表の中で逃がした縦線は、縦線として見せる
    return [x for x in out if x["text"]]


def markdown(lines):
    """Markdown の行に、描く形（block ・ level ・ cells）を書き入れる。消した行と足した行は、並んだ順に対にして変わった語に印を付ける。
    対の無い行（足しただけ ・ 消しただけ）には語の印を付けない。描くと消える記号（見出しの # ・ 箇条の印 ・ 表の区切り ・ コードの囲み ・ 空の行）だけが
    変わった対の行は、書いたままの行（raw）で見せる。差分のひと続きがコードの囲みの途中から始まるかもしれない（最初の囲みの行に言語が無い）ときは、
    描かずに False を返す（統一差分で見せる）。囲みの行が 1 つも無いひと続きは、囲みの外とみなす（差分だけでは、長い囲みの中かを知れない）。"""
    first = next((x["text"].strip() for x in lines if FENCE.match(x["text"])), None)
    if first is not None and FENCE.fullmatch(first):
        return False
    pair, partner = {}, {}
    i = 0
    while i < len(lines):
        if lines[i]["sign"] == "-":
            j = i
            while j < len(lines) and lines[j]["sign"] == "-":
                j += 1
            k = j
            while k < len(lines) and lines[k]["sign"] == "+":
                k += 1
            for a, b in zip(range(i, j), range(j, k)):
                pair[a], pair[b] = marks(lines[a]["text"], lines[b]["text"])
                partner[a], partner[b] = b, a
            i = k
        else:
            i += 1
    # コードの囲み（```）の内か外かを、前（− と変わらない行）と後（＋ と変わらない行）で別に数える。
    # 差分のひと続きは囲みの外から始まるとみなす（囲みの途中から始まると、囲みの内と外が逆に見える）
    fence = {"-": False, "+": False}
    for i, x in enumerate(lines):
        sides = ("-", "+") if x["sign"] == " " else (x["sign"],)
        text = x["text"]
        mark = pair.get(i)  # 対の無い行は、行の印（＋ ・ − と地）だけで示す
        if FENCE.match(text):
            for side in sides:
                fence[side] = not fence[side]
            x.update(block="fence", cells=[])
            continue
        if fence[sides[-1]]:
            x.update(block="code", cells=[[{"text": text}]])
            continue
        stripped = text.strip()
        h, li = HEADING.match(text), LIST.match(text)
        if not stripped:
            x.update(block="blank", cells=[])
        elif stripped.startswith("|") and SEPARATOR.match(stripped):
            x.update(block="separator", cells=[])
        elif stripped.startswith("|"):
            s = text.index("|") + 1
            e = text.rindex("|") if text.rstrip().endswith("|") and text.rindex("|") >= s else len(text)
            cells, k = [], s
            for m in re.finditer(r"(?<!\\)\|", text[s:e] + "|"):
                end = s + m.start()
                cells.append(parts(text, k, end, mark))
                k = end + 1
            x.update(block="row", cells=cells)
        elif h:
            x.update(block="heading", level=len(h.group(1)), cells=[parts(text, h.end(), len(text), mark)])
        elif li:
            x.update(block="item", level=len(li.group(1)) // 2, cells=[parts(text, li.end(), len(text), mark)])
        else:
            x.update(block="text", cells=[parts(text, 0, len(text), mark)])
    raw = []
    for i, x in enumerate(lines):
        if x["sign"] == " ":
            continue
        if i not in partner:
            continue  # 対の無い行は、もとの形のまま（区切り ・ 囲み ・ 空の行は描かない）
        other = lines[partner[i]]
        shown = [p["text"] for c in x["cells"] for p in c]
        if x["block"] in ("fence", "separator", "blank") or other["block"] != x["block"] or x.get("level") != other.get("level") or [p["text"] for c in other["cells"] for p in c] == shown:
            raw.append(i)
    for i in raw:  # 決めてから書き換える（対の片方を先に書き換えると、もう片方の比べる相手が変わる）
        lines[i].update(block="raw", cells=[parts_raw(lines[i]["text"], pair.get(i))])
        lines[i].pop("level", None)
    return lines


def parts_raw(text, mark):
    """書いたままの行を、変わった印だけで分けた部分の列にする（記号を除かない）。"""
    out, k = [], 0
    while k < len(text):
        m = mark[k] if mark else False
        j = k
        while j < len(text) and (mark[j] if mark else False) == m:
            j += 1
        out.append({"text": text[k:j], **({"mark": True} if m else {})})
        k = j
    return out


def violation(location, reason, path):
    return {"location": location, "reason": reason, "next_action": f"{path} の {location} を直し、python3 hunks.py --check {path} をもう一度実行する"}


def check(doc, path):
    r = doc.get("review") or {}
    hunks = {h["id"]: h for h in r.get("hunks", [])}
    found, used, ids = [], set(), {}
    for part in ("behavior", "structure"):
        for i, c in enumerate((r.get(part) or {}).get("changes", [])):
            at = f"/review/{part}/changes/{i}"
            if c.get("id") in ids:
                found.append(violation(f"{at}/id", f"変わった所の id {c.get('id')} が {ids[c['id']]} と重なっている", path))
            ids.setdefault(c.get("id"), at)
            for j, d in enumerate(c.get("diffs", [])):
                h = hunks.get(d.get("hunk"))
                if h is None:
                    found.append(violation(f"{at}/diffs/{j}/hunk", f"差分 {d.get('hunk')} が review.hunks に無い（hunks.py を実行し直したら、一覧の id を書き直す）", path))
                    continue
                used.add(h["id"])
                span = d.get("lines")
                if span and not (1 <= span[0] <= span[1] <= len(h["lines"])):
                    found.append(violation(f"{at}/diffs/{j}/lines", f"行の範囲 {span} が、差分 {h['id']} の行（1〜{len(h['lines'])}）に収まっていない", path))
                    continue
                shown = h["lines"][span[0] - 1:span[1]] if span else h["lines"]
                hidden = ("blank", "separator", "fence") if h.get("view") == "markdown" else ()
                ranges = {x["range"] for x in shown if "range" in x and x.get("block") not in hidden}  # 画面に出る範囲だけ
                seen = set()
                for k, note in enumerate(d.get("notes", [])):
                    if note.get("range") not in ranges:
                        found.append(violation(f"{at}/diffs/{j}/notes/{k}/range", f"範囲 {note.get('range')} が、見せる行の中に無い（見せる行にある範囲：{sorted(ranges) or 'なし'}）", path))
                    if note.get("range") in seen:
                        found.append(violation(f"{at}/diffs/{j}/notes/{k}/range", f"範囲 {note.get('range')} の理由が 2 つある（1 つにまとめる）", path))
                    seen.add(note.get("range"))
    for i, t in enumerate(r.get("trust", [])):
        for j, target in enumerate(t.get("for", [])):
            if target != "全体" and target not in ids:
                found.append(violation(f"/review/trust/{i}/for/{j}", f"対象 {target} の変わった所が無い", path))
    rest = [h for h in hunks if h not in used]
    if rest and not r.get("other"):
        found.append(violation("/review", f"どの変わった所にも結びつかない差分（{len(rest)} 件）があるのに、その他の変更の理由（other）が無い", path))
    if not rest and r.get("other"):
        found.append(violation("/review/other", "どの差分も変わった所に結びついているので、その他の変更の理由（other）は書かない", path))
    return found


def main():
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    if len(args) == 2 and args[0] == "--check":
        with open(args[1], encoding="utf-8") as f:
            found = check(json.load(f), args[1])
        print(json.dumps({"ok": not found, "violations": found}, ensure_ascii=False, indent=2))
        sys.exit(1 if found else 0)
    if len(args) != 1 or sys.stdin.isatty():
        sys.exit("使い方：gh pr diff <URL> | python3 hunks.py <承認の画面の JSON>。確かめるだけなら python3 hunks.py --check <承認の画面の JSON>")
    path = args[0]
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if not isinstance(doc.get("review"), dict):
        sys.exit(f"{path} に review がありません。review を書いてから、もう一度実行してください")
    text = sys.stdin.read()
    if "diff --git " not in text:
        sys.exit("差分を読めませんでした。gh pr diff <URL> の出力を渡しているか確かめてください")
    hunks = parse(text)
    doc["review"]["hunks"] = hunks
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    for h in hunks:
        first = next((x for x in h["lines"] if x["sign"] != " "), None) or {"n": 0, "text": h.get("note", "")}
        print(f'{h["id"]}\t{h["path"]}:{first["n"]}\t{len(h["lines"])} 行\t{first["text"].strip()[:60]}')
        for k in dict.fromkeys(x["range"] for x in h["lines"] if "range" in x):
            rows = [i + 1 for i, x in enumerate(h["lines"]) if x.get("range") == k]
            text = next(x["text"] for x in h["lines"] if x.get("range") == k and x["sign"] == "+") if any(x.get("range") == k and x["sign"] == "+" for x in h["lines"]) else next(x["text"] for x in h["lines"] if x.get("range") == k)
            print(f'  範囲 {k}\t行 {rows[0]}〜{rows[-1]}\t{text.strip()[:60]}')


if __name__ == "__main__":
    main()
