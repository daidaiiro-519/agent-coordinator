"""決める画面の HTML を実ブラウザで描き、崩れを測る。

使い方：uv run --with playwright python tests/measure_layout.py <HTML>
幅 320 ・ 390 ・ 768 ・ 1024 ・ 1280 ・ 1440 ・ 1920 と、ライト ・ ダークで描き、次を数えて JSON で返す。
  overflow：要素が親の枠の外へはみ出す（はみ出しを許す要素は除く）、または中身が要素の幅を超える
  clipped：文字が枠で切れる（overflow が hidden の要素で、中身が枠を超える。読み上げだけに残す要素は除く）
  text：文字（パス ・ URL ・ 長い語）が折り返されず、入っている要素の枠の外へ出る
  overlap：同じ親の中で、文字の要素どうしが重なる
  svg_text：SVG の文字が、それを囲む箱（rect）の外へはみ出す、図の外へ出る、または描いた大きさが 13px より小さい
崩れが 1 件でもあれば終了コード 1。
"""

import json
import sys

from playwright.sync_api import sync_playwright

WIDTHS = [320, 390, 768, 1024, 1280, 1440, 1920]

PROBE = r"""
() => {
  const found = {overflow: [], clipped: [], text: [], overlap: [], svg_text: []};
  const hidden = (e) => { const s = getComputedStyle(e); return s.clipPath !== "none" || s.clip !== "auto" || (e.offsetWidth <= 1 && e.offsetHeight <= 1); };
  const name = (e) => e.tagName.toLowerCase() + (e.className && typeof e.className === "string" ? "." + e.className.trim().split(/\s+/).join(".") : "");
  const text = (e) => (e.textContent || "").trim().slice(0, 40);
  const html = document.documentElement;
  if (html.scrollWidth > html.clientWidth) found.overflow.push({el: "html", by: html.scrollWidth - html.clientWidth});
  for (const e of document.body.querySelectorAll("*")) {
    if (e.closest("svg") || e.closest("details:not([open])") || hidden(e)) continue;
    const s = getComputedStyle(e);
    if (s.display === "none" || s.visibility === "hidden" || s.position === "fixed") continue;
    const r = e.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    const scroll = ["auto", "scroll"].includes(s.overflowX);
    if (!scroll && e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0 && s.display !== "inline") {
      (["hidden", "clip"].includes(s.overflowX) ? found.clipped : found.overflow).push({el: name(e), text: text(e), by: e.scrollWidth - e.clientWidth});
    }
    const p = e.parentElement;
    if (p && p !== document.body) {
      const ps = getComputedStyle(p);
      if (!["auto", "scroll"].includes(ps.overflowX)) {
        const q = p.getBoundingClientRect();
        const bl = parseFloat(ps.borderLeftWidth), br = parseFloat(ps.borderRightWidth);
        if (r.right > q.right - br + 1 || r.left < q.left + bl - 1) found.overflow.push({el: name(e), parent: name(p), text: text(e), by: Math.round(Math.max(r.right - (q.right - br), (q.left + bl) - r.left))});
      }
    }
  }
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = walker.nextNode()); ) {
    const host = n.parentElement;
    if (!n.textContent.trim() || host.closest("svg") || host.closest("details:not([open])") || hidden(host)) continue;
    let box = host;
    while (box && getComputedStyle(box).display === "inline") box = box.parentElement;
    const range = document.createRange();
    range.selectNodeContents(n);
    const b = range.getBoundingClientRect(), q = box.getBoundingClientRect();
    if (b.right > q.right + 1 || b.left < q.left - 1) found.text.push({el: name(box), text: n.textContent.trim().slice(0, 40), by: Math.round(Math.max(b.right - q.right, q.left - b.left))});
  }
  const leaves = [...document.body.querySelectorAll("*")].filter((e) => !e.closest("svg") && !e.closest("details:not([open])") && e.children.length === 0 && (e.textContent || "").trim() && getComputedStyle(e).display !== "none");
  const byParent = new Map();
  for (const e of leaves) { const k = e.parentElement; if (!byParent.has(k)) byParent.set(k, []); byParent.get(k).push(e); }
  for (const list of byParent.values()) {
    for (let i = 0; i < list.length; i++) for (let j = i + 1; j < list.length; j++) {
      // 折り返した文字は、行ごとの箱（getClientRects）で比べる
      const hit = [...list[i].getClientRects()].some((a) => [...list[j].getClientRects()].some((b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1));
      if (hit) found.overlap.push({a: text(list[i]), b: text(list[j])});
    }
  }
  for (const svg of document.querySelectorAll("svg")) {
    const vb = svg.viewBox.baseVal;
    const rects = [...svg.querySelectorAll("rect")].map((r) => r.getBBox());
    const scale = svg.getBoundingClientRect().width / vb.width;
    for (const t of svg.querySelectorAll("text")) {
      const size = parseFloat(getComputedStyle(t).fontSize) * scale;
      if (size < 12.9) { found.svg_text.push({text: text(t), where: "小さい", px: Math.round(size * 10) / 10}); break; }
    }
    for (const t of svg.querySelectorAll("text")) {
      const b = t.getBBox();
      if (b.x < vb.x - 1 || b.y < vb.y - 1 || b.x + b.width > vb.x + vb.width + 1 || b.y + b.height > vb.y + vb.height + 1) { found.svg_text.push({text: text(t), where: "図の外"}); continue; }
      const cx = b.x + 2, cy = b.y + b.height / 2;
      const host = rects.filter((r) => cx >= r.x && cx <= r.x + r.width && cy >= r.y && cy <= r.y + r.height).sort((p, q) => p.width * p.height - q.width * q.height)[0];
      if (host && (b.x + b.width > host.x + host.width - 2 || b.y < host.y - 1 || b.y + b.height > host.y + host.height + 1)) found.svg_text.push({text: text(t), where: "箱の外", by: Math.round(b.x + b.width - (host.x + host.width - 2))});
    }
  }
  return found;
}
"""


def main():
    page_path = sys.argv[1]
    result, total = {}, 0
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for scheme in ("light", "dark"):
            for width in WIDTHS:
                page = browser.new_page(viewport={"width": width, "height": 900}, color_scheme=scheme)
                page.goto("file://" + page_path)
                page.evaluate("document.querySelectorAll('details').forEach((d) => d.open = true)")
                found = page.evaluate(PROBE)
                page.close()
                count = sum(len(v) for v in found.values())
                total += count
                result[f"{scheme}-{width}"] = {k: v[:5] for k, v in found.items() if v}
        browser.close()
    print(json.dumps({"ok": total == 0, "count": total, "widths": WIDTHS, "found": {k: v for k, v in result.items() if v}}, ensure_ascii=False, indent=1))
    sys.exit(0 if total == 0 else 1)


if __name__ == "__main__":
    main()
