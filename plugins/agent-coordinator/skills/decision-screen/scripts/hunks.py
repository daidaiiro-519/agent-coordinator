"""PR の差分を、承認の画面の JSON の review.hunks に書き入れ、変わった所からの参照を確かめる。

書き入れる：gh pr diff <URL> | python3 hunks.py <承認の画面の JSON>
  差分のひと続きごとに、前 | 後を並べた行で書き入れ、id ・ ファイル ・ 行の数 ・ 最初の変わった行を一覧で出す。
  変わった所（changes）の diffs には、この id と、見せる行の範囲（一覧の行の数の中で、1 から数える）を書く。
  id は、ファイルと最初の変わった行から作るので、PR にコミットが増えて実行し直しても、同じ所は同じ id になる。
確かめる：python3 hunks.py --check <承認の画面の JSON>
  差分の id と行の範囲 ・ 信じてよいかの対象 ・ 変わった所の id の重なり ・ その他の変更の理由を確かめ、
  shape と同じ形（ok ・ violations）で返す。違反があれば終了コード 1。描く前に実行する。
標準ライブラリだけを使う。
"""

import hashlib
import json
import re
import sys

HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
NO_TEXT = "中身の差分なし（バイナリ ・ 名前の変更 ・ 権限の変更など）"


def strip_prefix(target):
    return target[2:] if target[:2] in ("a/", "b/") else target


def parse(text):
    files = []
    cur_file = None
    hunk = None
    old = new = old_left = new_left = 0
    minus, plus = [], []

    def flush():
        for i in range(max(len(minus), len(plus))):
            hunk["rows"].append({"before": minus[i] if i < len(minus) else None, "after": plus[i] if i < len(plus) else None})
        minus.clear()
        plus.clear()

    for line in text.splitlines():
        in_body = hunk is not None and (old_left > 0 or new_left > 0)
        if in_body and line[:1] in ("-", "+", " ", ""):
            body = line[1:]
            if line[:1] == "-":
                minus.append({"n": old, "text": body, "changed": True})
                old += 1
                old_left -= 1
            elif line[:1] == "+":
                plus.append({"n": new, "text": body, "changed": True})
                new += 1
                new_left -= 1
            else:
                flush()
                hunk["rows"].append({"before": {"n": old, "text": body, "changed": False}, "after": {"n": new, "text": body, "changed": False}})
                old += 1
                new += 1
                old_left -= 1
                new_left -= 1
            continue
        if hunk is not None:
            flush()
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
            hunk = {"rows": []}
            cur_file["hunks"].append(hunk)
    if hunk is not None:
        flush()

    out, seen = [], {}
    for f in files:
        parts = f["hunks"] or [{"rows": [], "note": NO_TEXT}]
        for h in parts:
            first = next(((r["after"] or r["before"])["text"] for r in h["rows"] if (r["after"] or r["before"])["changed"]), "")
            base = "h" + hashlib.sha1(f'{f["path"]}\n{first}'.encode("utf-8")).hexdigest()[:6]
            seen[base] = seen.get(base, 0) + 1
            hid = base if seen[base] == 1 else f"{base}-{seen[base]}"
            out.append({"id": hid, "path": f["path"], **h})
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
                span = d.get("rows")
                if span and not (1 <= span[0] <= span[1] <= len(h["rows"])):
                    found.append(violation(f"{at}/diffs/{j}/rows", f"行の範囲 {span} が、差分 {h['id']} の行（1〜{len(h['rows'])}）に収まっていない", path))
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
        first = next((r for r in h["rows"] if (r["after"] or r["before"])["changed"]), None)
        side = (first["after"] or first["before"]) if first else {"n": 0, "text": h.get("note", "")}
        print(f'{h["id"]}\t{h["path"]}:{side["n"]}\t{len(h["rows"])} 行\t{side["text"].strip()[:60]}')


if __name__ == "__main__":
    main()
