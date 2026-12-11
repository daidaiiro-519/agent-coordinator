"""PR の差分（統一形式）を読み、承認の画面の JSON の review.hunks に、前 | 後を並べた行で書き入れる。

使い方：gh pr diff <URL> | python3 hunks.py <承認の画面の JSON>
書き入れたあと、差分ごとの id ・ ファイル ・ 最初の変わった行を一覧で出す。変更（changes）の diffs には、この id を書く。
標準ライブラリだけを使う。
"""

import json
import re
import sys

HEADER = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$")


def parse(text):
    hunks, path, cur = [], None, None
    old = new = 0
    minus, plus = [], []

    def flush_pairs():
        for i in range(max(len(minus), len(plus))):
            cur["rows"].append({
                "before": minus[i] if i < len(minus) else None,
                "after": plus[i] if i < len(plus) else None,
            })
        minus.clear()
        plus.clear()

    for line in text.splitlines():
        if line.startswith("diff --git "):
            if cur:
                flush_pairs()
            cur = None
            path = None
        elif line.startswith("+++ "):
            target = line[4:].strip()
            path = target[2:] if target.startswith("b/") else target
        elif line.startswith("--- "):
            source = line[4:].strip()
            if source != "/dev/null" and path is None:
                path = source[2:] if source.startswith("a/") else source
        elif line.startswith("@@"):
            if cur:
                flush_pairs()
            m = HEADER.match(line)
            if not m or path is None:
                cur = None
                continue
            old, new = int(m.group(1)), int(m.group(2))
            cur = {"id": f"h{len(hunks) + 1}", "path": path, "rows": []}
            hunks.append(cur)
        elif cur is not None and line[:1] in ("-", "+", " "):
            body = line[1:]
            if line[0] == "-":
                minus.append({"n": old, "text": body, "changed": True})
                old += 1
            elif line[0] == "+":
                plus.append({"n": new, "text": body, "changed": True})
                new += 1
            else:
                flush_pairs()
                cur["rows"].append({"before": {"n": old, "text": body, "changed": False}, "after": {"n": new, "text": body, "changed": False}})
                old += 1
                new += 1
    if cur:
        flush_pairs()
    return hunks


def main():
    if len(sys.argv) != 2 or sys.stdin.isatty():
        sys.exit("使い方：gh pr diff <URL> | python3 hunks.py <承認の画面の JSON>（JSON に review が無ければ、先に review を書く）")
    path = sys.argv[1]
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if not isinstance(doc.get("review"), dict):
        sys.exit(f"{path} に review がありません。review を書いてから、もう一度実行してください")
    hunks = parse(sys.stdin.read())
    if not hunks:
        sys.exit("差分を読めませんでした。gh pr diff <URL> の出力を渡しているか確かめてください")
    doc["review"]["hunks"] = hunks
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    for h in hunks:
        first = next((r for r in h["rows"] if (r["after"] or r["before"])["changed"]), h["rows"][0])
        side = first["after"] or first["before"]
        print(f'{h["id"]}\t{h["path"]}:{side["n"]}\t{side["text"].strip()[:60]}')


if __name__ == "__main__":
    main()
