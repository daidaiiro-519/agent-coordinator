"""決める画面の HTML を実ブラウザで描き、崩れを測る。

使い方：uv run --with playwright python tests/measure_layout.py <HTML>
幅 320 ・ 390 ・ 768 ・ 1024 ・ 1280 ・ 1440 ・ 1920 と、ライト ・ ダークで描き、次を数えて JSON で返す。
  overflow：要素が親の枠の外へはみ出す（はみ出しを許す要素は除く）、または中身が要素の幅を超える
  clipped：文字が枠で切れる（overflow が hidden の要素で、中身が枠を超える。読み上げだけに残す要素は除く）
  text：文字（パス ・ URL ・ 長い語）が折り返されず、入っている要素の枠の外へ出る
  overlap：同じ親の中で、文字の要素どうしが重なる
  svg_text：SVG の文字が、それを囲む箱（rect）の外へはみ出す、図の外へ出る、または描いた大きさが 13px より小さい
  emphasis：1 つの図に、強調した箱が 2 つ以上ある
  link：図のつながり（data-links）に矢印が無い、矢印の始点か終点が元か先の箱の辺から 1px より離れる、または矢印が文字の上を通る
  measure：折り返す本文の 1 行が、画面の幅で入る字数（25 字か、左右の余白 16px を除いた幅に入る字数の少ない方）の 9 割に届かない
崩れが 1 件でもあれば終了コード 1。
"""

import json
import sys

from playwright.sync_api import sync_playwright

WIDTHS = [320, 390, 768, 1024, 1280, 1440, 1920]

PROBE = r"""
() => {
  const found = {overflow: [], clipped: [], text: [], overlap: [], svg_text: [], emphasis: [], link: [], measure: []};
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
  const vw = document.documentElement.clientWidth;
  for (const e of document.querySelectorAll("p, li, .sen")) {
    if (e.closest(".vh") || e.querySelector(".sen") || e.textContent.trim().length < 30) continue;
    const s = getComputedStyle(e), fs = parseFloat(s.fontSize);
    if (fs < 15.5) continue;  // 注記や小さい文字は本文として数えない
    const r = document.createRange(); r.selectNodeContents(e);
    if (new Set([...r.getClientRects()].map((x) => Math.round(x.top))).size < 2) continue;  // 折り返していない
    const chars = (e.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight)) / fs;
    const need = Math.min(25, (vw - 32) / fs) * 0.9;
    if (chars < need) found.measure.push({el: e.tagName.toLowerCase() + "." + e.className, text: text(e), chars: Math.round(chars * 10) / 10, need: Math.round(need * 10) / 10});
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
  for (const svg of document.querySelectorAll("svg")) {
    const hot = svg.querySelectorAll("rect.hi, rect.tmh");
    if (hot.length > 1) found.emphasis.push({svg: svg.getAttribute("aria-label"), count: hot.length});
    const near = (pt, id) => {
      const el = svg.querySelector("#" + CSS.escape(id)); if (!el) return false;
      const b = el.getBBox();
      const inside = pt.x >= b.x - 1 && pt.x <= b.x + b.width + 1 && pt.y >= b.y - 1 && pt.y <= b.y + b.height + 1;
      return inside && Math.min(Math.abs(pt.x - b.x), Math.abs(pt.x - b.x - b.width), Math.abs(pt.y - b.y), Math.abs(pt.y - b.y - b.height)) <= 1;
    };
    const texts = [...svg.querySelectorAll("text")].map((t) => [t, t.getBBox()]);
    for (const pair of (svg.getAttribute("data-links") || "").split(/\s+/).filter(Boolean)) {
      const [a, b] = pair.split(">");
      const path = svg.querySelector(`path[data-from="${a}"][data-to="${b}"]`);
      if (!path) { found.link.push({link: pair, where: "矢印が無い"}); continue; }
      const len = path.getTotalLength(), p0 = path.getPointAtLength(0), p1 = path.getPointAtLength(len);
      if (!near(p0, a)) found.link.push({link: pair, where: "始点が元の箱の辺に無い", at: [p0.x, p0.y]});
      if (!near(p1, b)) found.link.push({link: pair, where: "終点が先の箱の辺に無い", at: [p1.x, p1.y]});
      for (let d = 2; d < len - 2; d += 2) {
        const q = path.getPointAtLength(d);
        const over = texts.find(([, r]) => q.x >= r.x && q.x <= r.x + r.width && q.y >= r.y && q.y <= r.y + r.height);
        if (over) { found.link.push({link: pair, where: "文字の上を通る", text: text(over[0])}); break; }
      }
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
