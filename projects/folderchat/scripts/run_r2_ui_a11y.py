#!/usr/bin/env python3
"""R2-ui a11y receipts (issue #111, A32): MEASURED contrast + keyboard proof.

Contrast: for every surface of the real app (ask-empty, a two-turn thread,
sources, the viewer, the --lan refused page), at phone (390x844) and desktop
(1280x800), in BOTH themes (the OS light/dark scheme emulation — the no-JS
path of the theme system), every visible text/background pair's WCAG ratio is
computed from the live computed styles. Bars: >= 4.5 normal text, >= 3.0 large
text (>= 24px, or >= 18.66px bold). Violations fail the run (exit 1) and are
printed; the receipts are committed to docs/evidence/R2-ui/a11y/.

Keyboard: the main flow is driven with Tab/Enter only (skip link -> header ->
question -> Ask -> citation chip -> viewer -> Back), recording every stop with
its focus visibility. A stop without visible focus fails the run.

The tool must be able to FAIL: --negative-control loads a seeded
low-contrast scratch page and exits 0 only when the detector catches the
planted violation (the receipts are never vacuously green).

Usage (from the project root):
  .venv/bin/python scripts/run_r2_ui_a11y.py                    # full receipts
  .venv/bin/python scripts/run_r2_ui_a11y.py --negative-control # detector control
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from datetime import UTC, datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from tests.helpers import cli_run, free_port, start_server, stop_server  # noqa: E402

OUT_DIR = ROOT / "docs" / "evidence" / "R2-ui" / "a11y"
SCRATCH = ROOT / ".cache" / "r2-ui-a11y"
PHONE = (390, 844)
DESKTOP = (1280, 800)
Q1 = "What is the travel reimbursement limit?"
FOLLOWUP = "and what about the 2024 one?"
BAR_NORMAL = 4.5
BAR_LARGE = 3.0

# in-page pair collection: every element whose own text is visible, with its
# computed color, the nearest opaque ancestor background, and its type size
PAIRS_JS = """
(() => {
  const opaque = (c) => c && c !== 'transparent' && !/rgba\\(0, 0, 0, 0\\)/.test(c);
  const bgOf = (el) => {
    let node = el;
    while (node && node !== document.documentElement) {
      const c = getComputedStyle(node).backgroundColor;
      if (opaque(c)) return c;
      node = node.parentElement;
    }
    return getComputedStyle(document.body).backgroundColor;
  };
  const lum = (c) => {
    const m = c.match(/rgba?\\(([^)]+)\\)/)[1].split(',').map(Number);
    const f = (v) => v <= 0.03928 ? v / 12.92 : Math.pow((v / 255 + 0.055) / 1.055, 2.4);
    return 0.2126 * f(m[0]) + 0.7152 * f(m[1]) + 0.0722 * f(m[2]);
  };
  const ratio = (a, b) => { const [x, y] = lum(a) > lum(b) ? [a, b] : [b, a];
    return (lum(x) + 0.05) / (lum(y) + 0.05); };
  const out = [];
  for (const el of document.body.querySelectorAll('*')) {
    if (el.closest('[hidden]') || el.hidden) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) continue;
    if (el.disabled) continue;  // WCAG exempts disabled controls
    let own = '';
    for (const n of el.childNodes) if (n.nodeType === 3) own += n.textContent;
    own = own.trim();
    const isInputText = (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') && el.value && el.value.trim();
    if (!own && !isInputText) continue;
    const text = own || el.value.trim();
    const size = parseFloat(cs.fontSize);
    const bold = parseInt(cs.fontWeight, 10) >= 700;
    const large = size >= 24 || (size >= 18.66 && bold);
    const fg = cs.color, bg = bgOf(el);
    const cls = (el.className && typeof el.className === 'string')
      ? '.' + el.className.trim().split(/\\s+/).join('.') : '';
    out.push({sel: el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + cls,
              text: text.slice(0, 60), fg, bg, px: size, bold,
              large, ratio: Math.round(ratio(fg, bg) * 100) / 100});
  }
  return out;
})()
"""

FOCUS_JS = """
(() => { const el = document.activeElement; if (!el) return null;
  const cs = getComputedStyle(el);
  const outline = cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) >= 2;
  const shadow = /rgba\\(/.test(cs.boxShadow) && !/rgba\\(0, 0, 0, 0\\)/.test(cs.boxShadow);
  return {tag: el.tagName, id: el.id || '', cls: String(el.className || ''),
          outline_width: cs.outlineWidth, outline_color: cs.outlineColor,
          focus_visible: outline || shadow};
})()
"""


def _bar(pair: dict) -> float:
    return BAR_LARGE if pair["large"] else BAR_NORMAL


def _collect(pairs: list[dict], page_name: str, theme: str, viewport: str) -> list[dict]:
    violations = []
    for p in pairs:
        if p["ratio"] < _bar(p):
            violations.append({**p, "page": p.get("page", page_name),
                               "theme": p.get("theme", theme),
                               "viewport": p.get("viewport", viewport),
                               "bar": _bar(p)})
    return violations


def _ensure_corpus(data_dir: pathlib.Path) -> None:
    if not (data_dir / "index.db").is_file():
        proc = cli_run(data_dir, ["add", "fixtures/corpus"])
        if proc.returncode != 0:
            raise SystemExit(f"indexing the fixture corpus failed: {proc.stderr[-500:]}")


def _ask(page, question: str) -> None:
    before = page.locator("#answer-area > .turn").count()
    page.fill("#question", question)
    page.click("#ask-btn")
    page.wait_for_selector(f"#answer-area > .turn:nth-child({before + 1}) .result-block",
                           timeout=180_000)


def _keyboard_flow(page) -> list[dict]:
    """Drive the main flow with the keyboard alone; record every stop."""
    stops: list[dict] = []
    flow: list[str] = []

    def record(step: str) -> None:
        info = page.evaluate(FOCUS_JS)
        assert info is not None, "focus lost during the keyboard flow"
        stops.append({"step": len(stops) + 1, "flow": step,
                      "element": (info["tag"] + ("#" + info["id"] if info["id"] else "")
                                  + ("." + info["cls"].strip().replace("  ", ".") if info["cls"] else "")).lower(),
                      "focus_visible": bool(info["focus_visible"]),
                      "outline_width_px": float(info["outline_width"].replace("px", "") or 0)})
        flow.append(step)

    page.keyboard.press("Tab")          # the skip link
    info = page.evaluate(FOCUS_JS)
    if "skip-link" not in info["cls"]:
        raise AssertionError(
            "the first keyboard stop is not the skip link — the keyboard path is "
            f"missing (got {info['tag']}#{info['id']}.{info['cls']})")
    record("skip-link")
    # walk the header BEFORE skipping: the nav links and the theme toggle are
    # keyboard stops too (every interactive element must show visible focus)
    for _ in range(6):
        page.keyboard.press("Tab")
        info = page.evaluate(FOCUS_JS)
        record("header" if info["id"] != "theme-toggle" else "theme-toggle")
        if info["id"] == "question":
            break
    if page.evaluate("document.activeElement.id") != "question":
        # go back and demonstrate the skip link's jump (the question box is
        # reached either way; the toggle stop is recorded above)
        for _ in range(6):
            page.keyboard.press("Shift+Tab")
            if "skip-link" in page.evaluate(FOCUS_JS)["cls"]:
                break
        page.keyboard.press("Enter")        # skip to content
        flow.append("skip-to-main")
        assert page.evaluate("document.activeElement.id") == "main", \
            "the skip link must move focus to the content"
        page.keyboard.press("Tab")
        info = page.evaluate(FOCUS_JS)
        record("header")
    assert page.evaluate("document.activeElement.id") == "question", \
        "the keyboard flow never reached the question box"
    page.keyboard.type(Q1)
    found_ask = False
    for _ in range(4):
        page.keyboard.press("Tab")
        if page.evaluate("document.activeElement.id") == "ask-btn":
            record("ask-btn")
            found_ask = True
            break
    assert found_ask, "the keyboard flow never reached the Ask button"
    page.keyboard.press("Enter")
    page.wait_for_selector("#answer-area > .turn .result-block", timeout=180_000)
    flow.append("ask-submitted")
    found_cite = False
    for _ in range(40):                 # into the answer's citation chip
        page.keyboard.press("Tab")
        info = page.evaluate(FOCUS_JS)
        if "cite-link" in info["cls"]:
            record("cite-link")
            found_cite = True
            break
        if info["id"] == "share-btn":
            raise AssertionError("walked past the citations without a cite-link stop")
    assert found_cite, "a citation chip was never reached by keyboard"
    page.keyboard.press("Enter")
    page.wait_for_selector("#cited", timeout=30_000)
    flow.append("viewer-opened")
    found_back = False
    for _ in range(12):                 # the back link
        page.keyboard.press("Tab")
        info = page.evaluate(FOCUS_JS)
        if info["tag"] == "A" and "btn" in info["cls"]:
            record("viewer-back")
            found_back = True
            break
    assert found_back, "the viewer's Back link was never reached by keyboard"
    page.keyboard.press("Enter")
    page.wait_for_selector("#answer-area > .turn", timeout=30_000)
    flow.append("returned-to-answer")
    return stops


def run_negative_control(browser) -> int:
    """A seeded low-contrast pair MUST be caught — the detector can fail."""
    context = browser.new_context()
    page = context.new_page()
    page.set_content('<body style="background:#ffffff; color:#1b1e24; font-size:16px">'
                    '<p style="color:#999999">quiet low contrast text on white</p>'
                    '<p style="color:#1b1e24">good contrast text on white</p></body>')
    pairs = page.evaluate(PAIRS_JS)
    context.close()
    bad = _collect(pairs, "seeded-scratch", "light", "control")
    print(f"-- negative control: {len(pairs)} pairs measured on the seeded scratch page, "
          f"{len(bad)} violation(s) planted-and-caught")
    for v in bad:
        print(f"   caught: {v['sel']} ratio {v['ratio']} < {v['bar']}")
    if not bad:
        print("   DETECTOR FAILED TO TRIP: the seeded violation was NOT caught — "
              "receipts would be vacuously green")
        return 1
    print("-- negative control exit 0 = the detector ran, tripped, and caught it")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--negative-control", action="store_true",
                    help="run only the seeded-violation detector control")
    ap.add_argument("--data-dir", default=str(SCRATCH / "data"),
                    help="a pre-indexed data dir (indexed when absent)")
    args = ap.parse_args()

    if pathlib.Path("/opt/data/home/.cache/ms-playwright").is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = "/opt/data/home/.cache/ms-playwright"
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            if args.negative_control:
                return run_negative_control(browser)

            data_dir = pathlib.Path(args.data_dir)
            _ensure_corpus(data_dir)
            srv = start_server(data_dir)
            lan = start_server(data_dir, lan=True, port=free_port())
            receipts = {"generated": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "tool": "scripts/run_r2_ui_a11y.py",
                        "bar": {"normal_text": BAR_NORMAL, "large_text": BAR_LARGE},
                        "pairs_measured": 0, "violations": [], "surfaces": [], "worst": [],
                        "body_background": {}}
            kb_doc: dict = {}
            try:
                all_pairs: list[dict] = []
                for theme in ("light", "dark"):
                    for vp, vp_name in ((PHONE, "390x844"), (DESKTOP, "1280x800")):
                        context, page = None, None
                        try:
                            context = browser.new_context(
                                viewport={"width": vp[0], "height": vp[1]},
                                color_scheme=theme, is_mobile=vp[0] < 500,
                                has_touch=vp[0] < 500)
                            page = context.new_page()
                            # ask-empty
                            page.goto(srv.base + "/")
                            receipts["body_background"][f"{vp_name}-{theme}"] = \
                                page.evaluate("getComputedStyle(document.body).backgroundColor")
                            pairs = page.evaluate(PAIRS_JS)
                            receipts["surfaces"].append(
                                {"page": "ask-empty", "theme": theme, "viewport": vp_name,
                                 "pairs": len(pairs)})
                            all_pairs += [dict(p, page="ask-empty", theme=theme, viewport=vp_name)
                                          for p in pairs]
                            # a two-turn thread (the real ask flow)
                            _ask(page, Q1)
                            _ask(page, FOLLOWUP)
                            pairs = page.evaluate(PAIRS_JS)
                            receipts["surfaces"].append(
                                {"page": "thread", "theme": theme, "viewport": vp_name,
                                 "pairs": len(pairs)})
                            all_pairs += [dict(p, page="thread", theme=theme, viewport=vp_name)
                                          for p in pairs]
                            # the sources page
                            page.goto(srv.base + "/sources")
                            pairs = page.evaluate(PAIRS_JS)
                            receipts["surfaces"].append(
                                {"page": "sources", "theme": theme, "viewport": vp_name,
                                 "pairs": len(pairs)})
                            all_pairs += [dict(p, page="sources", theme=theme, viewport=vp_name)
                                          for p in pairs]
                            # the viewer (through a citation)
                            page.goto(srv.base + "/")
                            _ask(page, Q1)
                            page.locator("#answer-area .cite-link").first.click()
                            page.wait_for_selector("#cited")
                            pairs = page.evaluate(PAIRS_JS)
                            receipts["surfaces"].append(
                                {"page": "viewer", "theme": theme, "viewport": vp_name,
                                 "pairs": len(pairs)})
                            all_pairs += [dict(p, page="viewer", theme=theme, viewport=vp_name)
                                          for p in pairs]
                            # the --lan refused page (a designed error state)
                            page.goto(lan.base + "/")
                            pairs = page.evaluate(PAIRS_JS)
                            receipts["surfaces"].append(
                                {"page": "lan-refused", "theme": theme, "viewport": vp_name,
                                 "pairs": len(pairs)})
                            all_pairs += [dict(p, page="lan-refused", theme=theme, viewport=vp_name)
                                          for p in pairs]
                        finally:
                            if context:
                                context.close()
                # the keyboard flow, once, on the desktop light context
                context = browser.new_context(viewport={"width": DESKTOP[0], "height": DESKTOP[1]},
                                              color_scheme="light")
                page = context.new_page()
                page.goto(srv.base + "/")
                stops = _keyboard_flow(page)
                context.close()
                kb_doc = {"generated": receipts["generated"],
                          "tool": "scripts/run_r2_ui_a11y.py",
                          "stops": stops}
            finally:
                stop_server(srv)
                stop_server(lan)

            receipts["pairs_measured"] = len(all_pairs)
            receipts["violations"] = _collect(all_pairs, "", "", "")
            receipts["worst"] = sorted(all_pairs, key=lambda p: p["ratio"])[:12]
            # the dark scheme must be genuinely honored (the measured receipt):
            # a "dark" surface identical to light means the UI ignored the scheme
            for vp_name in ("390x844", "1280x800"):
                light_bg = receipts["body_background"].get(f"{vp_name}-light")
                dark_bg = receipts["body_background"].get(f"{vp_name}-dark")
                if light_bg == dark_bg:
                    print(f"THEME NOT HONORED at {vp_name}: the dark-scheme page renders the "
                          f"light background ({light_bg}) — the receipts cannot be produced")
                    return 1
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            (OUT_DIR / "contrast_receipts.json").write_text(
                json.dumps(receipts, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            (OUT_DIR / "keyboard_receipts.json").write_text(
                json.dumps(kb_doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"[a11y] {receipts['pairs_measured']} text/background pairs measured across "
                  f"{len(receipts['surfaces'])} surfaces (both themes, phone+desktop); "
                  f"{len(receipts['violations'])} violation(s)")
            print("[a11y] worst pairs: "
                  + "; ".join(f"{p['sel']} {p['ratio']}" for p in receipts["worst"][:5]))
            print(f"[a11y] keyboard: {len(kb_doc.get('stops', []))} recorded stops, "
                  f"{sum(1 for s in kb_doc.get('stops', []) if not s['focus_visible'])} invisible")
            for v in receipts["violations"][:10]:
                print(f"VIOLATION: [{v['page']} {v['theme']} {v['viewport']}] {v['sel']} "
                      f"ratio {v['ratio']} < {v['bar']}: {v['text']!r}")
            invisible = [s for s in kb_doc.get("stops", []) if not s["focus_visible"]]
            for s in invisible:
                print(f"INVISIBLE FOCUS at step {s['step']} ({s['flow']}): {s['element']}")
            if receipts["violations"] or invisible:
                return 1
            print(f"[a11y] receipts -> {OUT_DIR}/contrast_receipts.json + keyboard_receipts.json")
            return 0
        finally:
            browser.close()


if __name__ == "__main__":
    raise SystemExit(main())
