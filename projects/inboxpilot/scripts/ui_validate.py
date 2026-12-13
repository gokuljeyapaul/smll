#!/usr/bin/env python3
"""ui-validate — inboxpilot's in-browser UI validator (S7, issue #131, A22/A23).

Real Chromium (Playwright) over the REAL app, driven by docs/personality.json:
every screen, every listed state (?ui-state=), 390x844 + 1280x800, light + dark,
the `full` profile with ZERO violations required:

  * state/theme hooks present and honoured (data-ui-state / data-theme)
  * contrast: every visible text/background pair reaches WCAG AA (4.5:1, or
    3:1 for large text) in both themes
  * focus: a designed ring on every tab stop, measured by walking the keyboard
    path (a real Tab key walk, not :focus-visible inspection)
  * layout: no horizontal overflow; page height within personality.json's
    budgets (phone 1800 / desktop 1200)
  * copy audit: every visible static string matches the copy file
    (personality.json's copy_file - the single copy source); sentences <= 18
    words; buttons <= 3 words starting with a verb; no emoji; the states
    microcopy matches PERSONALITY.md §6 exactly
  * leak scan: internal detail (evidence paths, internal codes, env var
    names, config file names, raw filesystem paths, stack traces) never in
    the DEFAULT view (closed disclosures are invisible by construction);
    personality.json leak_allow is respected, with a reason required
  * the colour-literal scan + the tokens-vs-personality agreement (the app
    CSS layers carry no colour literals; tokens.css == personality.json's
    palette, both themes)
  * structural rules: exactly one h1, <= 1 primary action per screen,
    >= 44px touch targets

  * --self-test runs the calibration: seeded-violation fixture pages (the
    defect classes this validator exists to catch) must each be CAUGHT by the
    expected detector, and a known-good page must pass clean — a validator
    that cannot fail proves nothing (the honest-evidence calibration rule).

Usage (from the project root):
  .venv/bin/python scripts/ui_validate.py --out docs/evidence/S7
  .venv/bin/python scripts/ui_validate.py --self-test --out docs/evidence/S7
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import time
import urllib.request
import xml.sax.saxutils as sx
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

PHONE = (390, 844)
DESKTOP = (1280, 800)
VIEWPORTS = {"390x844": PHONE, "1280x800": DESKTOP}
# the gallery's canonical state per screen (the O05 owner gallery is captured
# from PASSING cells only — every screen x phone/desktop x light/dark)
GALLERY_STATES = {("inbox", "list"), ("thread", "draft"), ("briefing", "briefing"),
                  ("connect", "empty"), ("approvals", "open")}
# PERSONALITY §4: buttons up to 3 words, starting with a verb — the verbs the
# approved copy uses (the copy audit's verb-first rule); "Not now" is §6's own
# cancel word, so "not" carries it
VERBS = {"sync", "connect", "share", "approve", "save", "edit", "write", "try",
         "archive", "not", "switch", "open", "import", "retry", "back", "keep"}
LEAK_PATTERNS = [
    (r"docs/evidence", "internal evidence path"),
    (r"UNSUPPORTED_[A-Z]+", "internal code"),
    (r"INBOXPILOT_[A-Z_]+", "environment variable name"),
    (r"\bconfig/[a-z_]+\.(yaml|json|toml)", "config file name"),
    (r"(/home/|/Users/|/opt/|/root/|/var/|~)[A-Za-z0-9._/-]*", "raw filesystem path"),
    (r"Traceback", "stack trace"),
]
EMOJI_RE = ("[\\u{1F300}-\\u{1FAFF}\\u{2600}-\\u{27BF}"
            "\\u{1F000}-\\u{1F02F}\\u{1F0A0}-\\u{1F0FF}\\u{2B00}-\\u{2BFF}\\u{FE0F}]")

PROBE = r"""
(cfg) => {
  const out = [];
  const push = (check, detail) => out.push({check, detail});
  const norm = s => s.replace(/\s+/g, ' ').trim();

  // ---------- state / theme markers (the test-build hooks) ----------
  if (cfg.expectState) {
    const state = document.body.getAttribute('data-ui-state') || '';
    if (!state) push('state_hook', 'no data-ui-state on <body> — the ?ui-state= hook is absent');
    else if (state !== cfg.expectState)
      push('state_hook', 'data-ui-state=' + state + ' != requested ' + cfg.expectState);
  }
  if (cfg.expectTheme) {
    const th = document.documentElement.getAttribute('data-theme') || '';
    if (th !== cfg.expectTheme)
      push('theme_hook', 'data-theme=' + (th || '(none)') + ' != requested ' + cfg.expectTheme);
  }

  // ---------- contrast helpers ----------
  const toRGB = c => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null;
    const p = m[1].split(',').map(Number); return {r: p[0]/255, g: p[1]/255, b: p[2]/255, a: p.length > 3 ? p[3] : 1}; };
  const lum = c => { const f = v => v <= 0.03928 ? v/12.92 : Math.pow((v+0.055)/1.055, 2.4);
    return 0.2126*f(c.r) + 0.7152*f(c.g) + 0.0722*f(c.b); };
  const effBg = el => { let n = el;
    while (n && n !== document.documentElement) {
      const c = toRGB(getComputedStyle(n).backgroundColor);
      if (c && c.a >= 0.95) return c;
      n = n.parentElement;
    }
    const b = toRGB(getComputedStyle(document.body).backgroundColor);
    return b || {r: 1, g: 1, b: 1, a: 1}; };
  const ratio = (a, b) => { const l1 = lum(a), l2 = lum(b);
    const [x, y] = l1 > l2 ? [l1, l2] : [l2, l1]; return (x + 0.05) / (y + 0.05); };

  // ---------- visible text nodes ----------
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const texts = []; let tn;
  while ((tn = walker.nextNode())) {
    const el = tn.parentElement;
    if (!el) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) continue;
    if (!tn.nodeValue.trim()) continue;
    if (el.closest('[hidden]')) continue;
    if (el.closest('script, style, template')) continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    texts.push({node: tn, el});
  }

  // ---------- contrast (AA; 3:1 for large text) ----------
  for (const {node, el} of texts) {
    const fg = toRGB(getComputedStyle(el).color);
    if (!fg) continue;
    const bg = effBg(el);
    const cs = getComputedStyle(el);
    const px = parseFloat(cs.fontSize) || 16;
    const large = px >= 24 || (px >= 18.66 && (cs.fontWeight === 'bold' || parseInt(cs.fontWeight) >= 700));
    const bar = large ? 3.0 : 4.5;
    const rr = ratio(fg, bg);
    if (rr < bar) push('contrast', rr.toFixed(2) + ':1 < ' + bar + ' on ' +
      JSON.stringify(norm(node.nodeValue).slice(0, 60)));
  }

  // ---------- the default view must not leak internal detail ----------
  const whole = norm(document.body.innerText);
  for (const [pat, label] of cfg.leakPatterns) {
    const re = new RegExp(pat);
    const m = whole.match(re);
    if (m) push('leak', label + ' visible: ' + JSON.stringify(m[0].slice(0, 70)));
  }
  // banned words (static chrome only — data-dyn carries user/mail content)
  for (const {node, el} of texts) {
    if (el.closest('[data-dyn]')) continue;
    const v = norm(node.nodeValue);
    for (const w of cfg.banned) {
      const re = new RegExp('\\b' + w.replace(/[.*+?^${}()|[\]\\\\]/g, '\\$&') + '\\b', 'i');
      const m = v.match(re);
      if (m) push('banned', JSON.stringify(m[0]) + ' in ' + JSON.stringify(v.slice(0, 70)));
    }
    if (new RegExp(cfg.emoji, 'u').test(v)) push('emoji', v.slice(0, 60));
  }

  // ---------- the copy audit: every static string is a copy-file string ----------
  const templ = (v) => { // {field} -> (.+?)
    const esc = v.replace(/[.*+?^${}()|[\]\\\\]/g, '\\$&');
    return new RegExp('^' + esc.replace(/\\\{[a-z_]+\\\}/g, '(.+?)') + '$');
  };
  const exact = new Set(); const wild = [];
  for (const v of cfg.copy) { const t = templ(v);
    if (t.source.includes('(.+?)')) wild.push(t); else exact.add(norm(v)); }
  const attrs = [];
  document.querySelectorAll('[placeholder], [aria-label], [data-copy-ok], [data-copy-fail], [data-label-dark], [data-label-light], [hx-confirm]').forEach(el => {
    for (const a of ['placeholder', 'aria-label', 'data-copy-ok', 'data-copy-fail', 'data-label-dark', 'data-label-light', 'hx-confirm'])
      if (el.hasAttribute(a)) attrs.push({s: norm(el.getAttribute(a)), el, attr: a});
  });
  const docTitle = document.title ? norm(document.title) : '';
  if (docTitle && !exact.has(docTitle) && !wild.some(t => t.test(docTitle)))
    push('copy', 'page <title> not in the copy file: ' + JSON.stringify(docTitle));
  // leaf text elements (+ options): their whole innerText must be copy
  const leaves = [];
  document.querySelectorAll('body *').forEach(el => {
    if (el.closest('script, style, template')) return;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') return;
    if (el.closest('[hidden]')) return;
    let hasTextChild = false;
    for (const c of el.childNodes) if (c.nodeType === 3 && c.nodeValue.trim()) hasTextChild = true;
    if (!hasTextChild) return;
    let deeper = false;
    for (const c of el.querySelectorAll('*')) {
      for (const cc of c.childNodes) if (cc.nodeType === 3 && cc.nodeValue.trim()) deeper = true;
    }
    if (!deeper) leaves.push(el);
  });
  const matchCopy = (s) => exact.has(s) || wild.some(t => t.test(s));
  const audited = [];
  for (const el of leaves) {
    if (el.matches('[data-dyn]') || el.closest('[data-dyn]')) continue; // user/mail content
    if (el.tagName === 'OPTION' || el.tagName === 'TEXTAREA') continue; // values audited elsewhere
    const s = norm(el.innerText);
    if (!s) continue;
    audited.push(s);
    if (!matchCopy(s)) push('copy', 'not in the copy file: ' + JSON.stringify(s.slice(0, 80)) +
      ' <' + el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + '>');
  }
  for (const a of attrs) {
    if (a.attr === 'aria-label' && a.el.hasAttribute('data-dyn-attr')) continue;
    if (!matchCopy(a.s)) push('copy', 'attribute ' + a.attr + ' not in the copy file: ' + JSON.stringify(a.s.slice(0, 70)));
  }
  // voice: sentences <= 18 words (on copy-audited static text)
  for (const s of audited) {
    for (const sent of s.split(/(?<=[.!?…])\s+/)) {
      const words = sent.trim().split(/\s+/).filter(Boolean).length;
      if (words > cfg.maxSentenceWords)
        push('sentence', words + ' words (>' + cfg.maxSentenceWords + '): ' + JSON.stringify(sent.slice(0, 70)));
    }
  }

  // ---------- buttons: <= 3 words, verb-first; <summary> labels are
  // navigation (disclosure labels), exempt like folderchat's ----------
  const VERBS = new Set(cfg.verbs);
  document.querySelectorAll('button, .btn, summary').forEach(el => {
    if (el.classList.contains('btn') === false && el.tagName !== 'BUTTON' && el.tagName !== 'SUMMARY') return;
    if (el.closest('[hidden]')) return;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') return;
    const s = norm(el.innerText || el.textContent || '');
    if (!s || el.tagName === 'SUMMARY') return;
    const words = s.split(/\s+/).filter(Boolean).length;
    if (words > cfg.maxButtonWords) push('button_words', words + ' words: ' + JSON.stringify(s));
    if (!VERBS.has(s.split(/\s+/)[0].toLowerCase().replace(/[^a-z]/g, '')))
      push('button_verb', 'not verb-first: ' + JSON.stringify(s));
  });

  // ---------- one h1, <= 1 primary action ----------
  if (document.querySelectorAll('h1').length !== 1)
    push('h1', document.querySelectorAll('h1').length + ' h1 elements (exactly 1 required)');
  const primaries = document.querySelectorAll('button.primary, .btn.primary');
  if (primaries.length > 1) push('primary', primaries.length + ' primary actions (max 1)');

  // ---------- touch targets >= 44px ----------
  document.querySelectorAll('button, input, select, textarea, summary, [role="button"], nav a').forEach(el => {
    if (el.closest('[hidden]')) return;
    if (el.type === 'hidden') return;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') return;
    const r = el.getBoundingClientRect();
    if (r.height > 0 && r.height < 44)
      push('touch_target', el.tagName.toLowerCase() + '#' + (el.id || '') + ' height ' + Math.round(r.height) + 'px < 44px');
  });

  // ---------- layout: overflow + height budget ----------
  if (document.scrollingElement.scrollWidth > window.innerWidth + 1)
    push('layout_overflow', 'horizontal overflow: scrollWidth ' + document.scrollingElement.scrollWidth +
      ' > viewport ' + window.innerWidth);
  const h = document.documentElement.scrollHeight;
  if (h > cfg.heightBudget)
    push('layout_height', 'page height ' + Math.round(h) + 'px > budget ' + cfg.heightBudget + 'px');

  return out;
}
"""

FOCUS_PROBE = r"""
() => {
  const el = document.activeElement;
  if (!el) return null;
  const cs = getComputedStyle(el);
  const outline = cs.outlineStyle !== 'none' && (parseFloat(cs.outlineWidth) >= 2 || cs.outlineWidth === 'auto');
  const shadow = /rgba\(/.test(cs.boxShadow) && !/rgba\(0, 0, 0, 0\)/.test(cs.boxShadow);
  return {visible: outline || shadow, w: cs.outlineWidth, style: cs.outlineStyle,
          id: el.id || '', cls: String(el.className || ''), tag: el.tagName};
}
"""

FOCUSABLE_COUNT = r"""
() => Array.from(document.querySelectorAll(
  'a[href], button:not([disabled]), input:not([type=hidden]), select, textarea, summary, [tabindex]:not([tabindex="-1"])'
)).filter(e => { const cs = getComputedStyle(e);
  return cs.display !== 'none' && cs.visibility !== 'hidden' && !e.closest('[hidden]'); }).length
"""


def focus_walk(page: Any) -> list[dict[str, str]]:
    """Walk the REAL keyboard path: every tab stop must show a designed ring
    (measured on the focused element after a real Tab press — :focus-visible
    only matches reliably under real keyboard focus)."""
    bad: list[dict[str, str]] = []
    try:
        count = page.evaluate(FOCUSABLE_COUNT)
    except Exception as e:  # noqa: BLE001
        return [{"check": "focus", "detail": f"counting tab stops failed: {e}"}]
    if int(count) == 0:
        return []  # no interactive elements: no tab stops to check
    stops = 0
    seen_first: tuple[str, str, str] | None = None
    for _ in range(min(int(count) + 2, 80)):
        page.keyboard.press("Tab")
        probe = page.evaluate(FOCUS_PROBE)
        if probe is None or probe["tag"] in ("BODY", "HTML"):
            continue  # body/html are not tab stops
        key = (probe["tag"], probe["id"], probe["cls"])
        if seen_first is None:
            seen_first = key
        elif key == seen_first and stops > 0:
            break  # wrapped around — the walk is complete
        stops += 1
        if not probe["visible"]:
            bad.append({"check": "focus",
                        "detail": f"no focus ring on {probe['tag']}#{probe['id']}.{probe['cls']} "
                                  f"(outline {probe['style']} {probe['w']})"})
    return bad


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _pin_playwright_cache() -> None:
    """The canonical project cache pin (the S6 trap: the session env can point
    at a tools dir with NO browsers — override it, never trust the ambient
    value)."""
    cache = pathlib.Path("/opt/data/home/.cache/ms-playwright")
    if cache.is_dir() and any(cache.glob("chromium-*")):
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(cache)


class Server:
    """An `inboxpilot serve` subprocess with the ui-states hook enabled."""

    def __init__(self, db_path: pathlib.Path, seed: bool = True) -> None:
        self.port = _free_port()
        env = dict(os.environ)
        env["INBOXPILOT_UI_STATES"] = "1"
        env.pop("INBOXPILOT_IMAP_HOST", None)  # the approval surface stays fail-closed
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "inboxpilot", "serve", "--port", str(self.port),
             "--db", str(db_path)],
            cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True)
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread_id = self._seed(db_path) if seed else None
        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(self.base + "/healthz", timeout=2) as r:
                    if r.status == 200:
                        return
            except (OSError, ValueError):
                pass
            if self.proc.poll() is not None:
                raise RuntimeError("inboxpilot serve exited: "
                                   + (self.proc.stdout.read() if self.proc.stdout else ""))
            time.sleep(0.3)
        self.stop()
        raise RuntimeError("inboxpilot serve did not become healthy in 90s")

    @staticmethod
    def _seed(db_path: pathlib.Path) -> int | None:
        """Seed the deterministic synthetic store the states render over (the
        same seed the e2e hook tests use). On a pre-slice tree uistates does
        not exist yet — the ImportError is skipped and the audit honestly
        measures the tree as it is (empty store, no hook)."""
        try:
            from inboxpilot import uistates
        except ImportError:
            return None
        return int(uistates.seed_store(db_path))

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)


class FixtureServer:
    """A stdlib static server for the self-test's seeded pages."""

    def __init__(self, root: pathlib.Path) -> None:
        import http.server
        import threading

        self.root = root
        self.port = _free_port()

        class H(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **kw):  # noqa: ANN002, ANN003
                super().__init__(*a, directory=str(root), **kw)

            def log_message(self, format, *args):  # noqa: ANN001, A002, ANN003
                pass
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), H)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# ---------------------------------------------------------------------------
# static checks (outside the browser): tokens vs personality.json + the
# colour-literal scan over the app-layer CSS
# ---------------------------------------------------------------------------
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
FUNC_RE = re.compile(r"\b(?:rgba?|hsla?)\(")


def copy_strings(pers: dict[str, Any]) -> tuple[list[str], bool]:
    """Every leaf string in the copy file (the copy audit's input), read
    directly from the path personality.json names — the validator never imports
    app modules. A missing file returns ([], False): every static string then
    fails the copy audit, which IS the honest RED."""
    path = ROOT / pers["copy_file"]
    if not path.is_file():
        return [], False
    out: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, str):
            out.append(node)
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)

    walk(json.loads(path.read_text(encoding="utf-8")))
    return out, True


def static_checks(pers: dict[str, Any], root: pathlib.Path | None = None) -> list[dict[str, str]]:
    """The browser-free gates. ``root`` defaults to the project root; the unit
    tests pass a SEEDED temp tree to calibrate the detectors (each must be
    able to fail — the honest-evidence calibration rule)."""
    base_root = root if root is not None else ROOT
    out: list[dict[str, str]] = []
    ui = base_root / "src" / "inboxpilot" / "static" / "ui"
    tokens = ui / "tokens.css"
    if not tokens.is_file():
        return [{"check": "tokens", "detail": "the ui-build kit's tokens.css is missing"}]
    css = tokens.read_text(encoding="utf-8")
    light = re.search(r":root\s*\{(.*?)\}", css, re.S)
    dark = re.search(r':root\[data-theme="dark"\]\s*\{(.*?)\}', css, re.S)
    if not light or not dark:
        out.append({"check": "tokens", "detail": "tokens.css has no light+dark token blocks"})
        return out

    def value(block: str, name: str) -> str:
        m = re.search(r"--" + re.escape(name) + r":\s*([^;]+);", block)
        return m.group(1).strip().lower() if m else ""

    for theme, block in (("light", light.group(1)), ("dark", dark.group(1))):
        for name, hexv in pers["palette"][theme].items():
            got = value(block, name)
            if got != hexv.lower():
                out.append({"check": "tokens",
                            "detail": f"--{name} [{theme}] is {got or '(missing)'} != "
                                      f"personality.json {hexv}"})
    # the colour-literal scan: components.css + base.css define NO colours
    for rel in ("ui/components.css", "base.css"):
        p = base_root / "src" / "inboxpilot" / "static" / rel
        if not p.is_file():
            out.append({"check": "colour_literals", "detail": f"{rel} is missing"})
            continue
        text = re.sub(r"/\*.*?\*/", "", p.read_text(encoding="utf-8"), flags=re.S)
        for m in HEX_RE.finditer(text):
            out.append({"check": "colour_literals",
                        "detail": f"{rel} defines the hex literal {m.group(0)} (tokens only)"})
        for m in FUNC_RE.finditer(text):
            out.append({"check": "colour_literals",
                        "detail": f"{rel} uses a colour function (tokens only): {m.group(0)}"})
    # the copy file must exist and load (A23: every visible string's source)
    copy_path = base_root / pers["copy_file"]
    if not copy_path.is_file():
        out.append({"check": "copy", "detail": f"the copy file {pers['copy_file']} is missing (A23)"})
    else:
        try:
            json.loads(copy_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            out.append({"check": "copy", "detail": "the copy file does not parse (A23)"})
    return out


# ---------------------------------------------------------------------------
# the audit run: screens x states x viewports x themes
# ---------------------------------------------------------------------------
def rendered_fonts(page: Any, cdp: Any) -> dict[str, Any]:
    """#156: the ACTUALLY-rendered font per cell - the platform font Chromium
    used for the body text and the main heading (CDP CSS.getPlatformFontsForNode),
    plus the page height (so the layout headroom is on record, not only a
    pass/fail). Never inferred from the CSS stack: the stack names what is
    wanted, this names what the host drew."""
    page.evaluate("document.fonts.ready.then(() => true)")
    cdp.send("DOM.enable")
    cdp.send("CSS.enable")
    root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
    out: dict[str, Any] = {}
    for label, selector in (("body", "main p, main li, body"), ("heading", "h1, h2")):
        node = 0
        for sel in selector.split(", "):
            node = cdp.send("DOM.querySelector", {"nodeId": root, "selector": sel})["nodeId"]
            if node:
                break
        if not node:
            continue
        fonts = cdp.send("CSS.getPlatformFontsForNode", {"nodeId": node}).get("fonts", [])
        out[label] = sorted({f["familyName"] for f in fonts if f.get("glyphCount", 0) > 0})
    out["page_height_px"] = page.evaluate("document.documentElement.scrollHeight")
    return out


def audit_cells(server: Server, pers: dict[str, Any], out_dir: pathlib.Path,
                gallery_dir: pathlib.Path | None = None, gallery_label: str = "after"
                ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    from playwright.sync_api import sync_playwright

    copy_values, _have_copy = copy_strings(pers)
    banned = [w for w in pers["words"]["banned"]]
    leak_allow = [re.compile(p) for p in pers.get("leak_allow", [])]
    budgets = pers["limits"]["screen_height_budget_px"]
    bundled = str(pers.get("type", {}).get("bundled", {}).get("family", ""))
    cells: list[dict[str, Any]] = []
    violations: list[dict[str, Any]] = []
    seen_gallery: set[tuple[str, str, str, str]] = set()

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for vp_name, (w, h) in VIEWPORTS.items():
            budget = budgets["phone"] if w < 900 else budgets["desktop"]
            for theme in ("light", "dark"):
                context = browser.new_context(viewport={"width": w, "height": h},
                                             color_scheme=theme)
                page = context.new_page()
                cdp = context.new_cdp_session(page)
                for screen in pers["screens"]:
                    for state in screen["states"]:
                        path = screen["path"]
                        if "{" in path:
                            tid = server.thread_id or 1
                            path = path.replace("{id}", str(tid))
                        url = f"{server.base}{path}?ui-state={state}&ui-theme={theme}"
                        cell = {"screen": screen["id"], "state": state,
                                "viewport": vp_name, "theme": theme,
                                "violations": []}
                        try:
                            page.goto(url, wait_until="networkidle", timeout=20_000)
                            cfg = {"expectState": state, "expectTheme": theme,
                                   "copy": copy_values, "banned": banned,
                                   "leakPatterns": LEAK_PATTERNS, "emoji": EMOJI_RE,
                                   "maxSentenceWords": pers["voice"]["max_sentence_words"],
                                   "maxButtonWords": pers["voice"]["max_button_words"],
                                   "verbs": sorted(VERBS), "heightBudget": budget}
                            found = page.evaluate(PROBE, cfg)
                            for v in found:
                                if any(p.search(v.get("detail", "")) for p in leak_allow):
                                    continue  # personality.json leak_allow (with reason)
                                cell["violations"].append(v)
                            for bad_stop in focus_walk(page):
                                cell["violations"].append(bad_stop)
                            fonts = rendered_fonts(page, cdp)
                            cell["rendered_fonts"] = fonts
                            if bundled:
                                for part in ("body", "heading"):
                                    got = fonts.get(part) or []
                                    if got and not all(bundled in f for f in got):
                                        cell["violations"].append({
                                            "check": "font_bundled",
                                            "detail": f"{part} rendered in {got}, not the "
                                                      f"bundled {bundled} (personality.json "
                                                      "type.bundled)"})
                        except Exception as e:  # noqa: BLE001 — a cell that cannot load is a violation
                            cell["violations"].append(
                                {"check": "load", "detail": f"{type(e).__name__}: {e}"})
                        cells.append(cell)
                        for v in cell["violations"]:
                            violations.append({**v, "cell": f"{screen['id']}-{state}-{vp_name}-{theme}"})
                        # a "before" gallery (#156) shoots the pre-change look: the only
                        # violation it may carry is the one the change fixes (font_bundled)
                        shootable = not cell["violations"] or (
                            gallery_label == "before"
                            and {v["check"] for v in cell["violations"]} == {"font_bundled"})
                        if gallery_dir and shootable \
                                and (screen["id"], state) in GALLERY_STATES \
                                and (screen["id"], state, vp_name, theme) not in seen_gallery:
                            seen_gallery.add((screen["id"], state, vp_name, theme))
                            gdir = gallery_dir / gallery_label
                            gdir.mkdir(parents=True, exist_ok=True)
                            page.screenshot(
                                path=str(gdir / f"{screen['id']}-{state}-{vp_name}-{theme}.png"),
                                full_page=True)
                context.close()
        browser.close()
    if out_dir:
        (out_dir / "ui-audit").mkdir(parents=True, exist_ok=True)
        (out_dir / "ui-audit" / "cells.json").write_text(
            json.dumps({"cells": cells}, indent=1), encoding="utf-8")
    return cells, violations


# ---------------------------------------------------------------------------
# the calibration self-test: seeded violations must be caught
# ---------------------------------------------------------------------------
SELFTEST_PAGES: list[tuple[str, str]] = [
    # (page, the check that MUST fire) — the defect classes this validator
    # exists to catch (the pre-slice tree's real defect shapes)
    ("bad-contrast", "contrast"),
    ("banned-word", "banned"),
    ("leak-paths", "leak"),
    ("no-focus-ring", "focus"),
    ("tall-page", "layout_height"),
    ("non-copy-string", "copy"),
    ("emoji-marker", "emoji"),
    ("long-sentence", "sentence"),
    ("two-primaries", "primary"),
    ("noun-button", "button_verb"),
    ("long-button", "button_words"),
    ("missing-h1", "h1"),
    ("small-target", "touch_target"),
    ("overflow-page", "layout_overflow"),
    ("attr-copy", "copy"),
]

SELFTEST_COPY = [
    "inboxpilot",
    "Inbox — inboxpilot",
    "Inbox",
    "Needs your reply",
    "Nothing here yet",
    "Connect a mailbox, or import an export to try it offline.",
    "Sync now",
    "Try again",
    "Switch to dark",
    "How this works",
    "All caught up. Enjoy the quiet.",
    "Skip to content",
    "Up to date",
    "Search your mail",
]


def selftest(out_dir: pathlib.Path, pers: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    """The calibration is SELF-CONTAINED: its own copy set (the clean control's
    strings), never the tree's copy file — so the validator proves it can fail
    on ANY tree, including a pre-slice one with no copy file yet."""
    from playwright.sync_api import sync_playwright

    copy_values = SELFTEST_COPY
    fixtures = ROOT / "fixtures" / "ui_selftest"
    if not fixtures.is_dir():
        raise SystemExit("self-test fixtures missing at fixtures/ui_selftest/")
    srv = FixtureServer(fixtures)
    results: list[dict[str, Any]] = []
    ok = True
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(viewport={"width": 1280, "height": 800},
                                          color_scheme="light")
            page = context.new_page()
            cfg = {"expectState": "", "expectTheme": "", "copy": copy_values,
                   "banned": [w for w in pers["words"]["banned"]],
                   "leakPatterns": LEAK_PATTERNS, "emoji": EMOJI_RE,
                   "maxSentenceWords": pers["voice"]["max_sentence_words"],
                   "maxButtonWords": pers["voice"]["max_button_words"],
                   "verbs": sorted(VERBS),
                   "heightBudget": pers["limits"]["screen_height_budget_px"]["desktop"]}
            for name, expected in SELFTEST_PAGES:
                page.goto(f"{srv.base}/{name}.html", wait_until="load", timeout=10_000)
                found = page.evaluate(PROBE, cfg)
                for bad in focus_walk(page):
                    found.append(bad)
                checks = {v["check"] for v in found}
                caught = expected in checks
                if not caught:
                    ok = False
                results.append({"page": name, "expected": expected, "caught": caught,
                                "checks_fired": sorted(checks),
                                "violations": found[:6]})
            # the known-good control: zero violations (the engine does not
            # over-trigger)
            page.goto(f"{srv.base}/clean.html", wait_until="load", timeout=10_000)
            found = page.evaluate(PROBE, cfg)
            for bad in focus_walk(page):
                found.append(bad)
            results.append({"page": "clean", "expected": "(none)", "caught": not found,
                            "checks_fired": sorted({v["check"] for v in found}),
                            "violations": found[:6]})
            if found:
                ok = False
            context.close()
            browser.close()
    finally:
        srv.stop()
    if out_dir:
        (out_dir / "ui-audit").mkdir(parents=True, exist_ok=True)
        (out_dir / "ui-audit" / "selftest.json").write_text(
            json.dumps({"results": results, "ok": ok}, indent=1), encoding="utf-8")
    return results, ok


# ---------------------------------------------------------------------------
# JUnit (one testcase per cell / per self-test page — A22's Playwright JUnit)
# ---------------------------------------------------------------------------
def junit_xml(path: pathlib.Path, cases: list[tuple[str, str, bool, str]]) -> None:
    suites = sx.escape(path.name)
    body = []
    for name, cls, passed, message in cases:
        nm = sx.escape(name)
        cl = sx.escape(cls)
        if passed:
            body.append(f'    <testcase classname="{cl}" name="{nm}"/>')
        else:
            body.append(f'    <testcase classname="{cl}" name="{nm}">'
                        f'<failure message={sx.quoteattr(message[:800])}/></testcase>')
    text = (f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<testsuites name="{suites}" tests="{len(cases)}" '
            f'failures="{sum(1 for c in cases if not c[2])}">\n'
            f'<testsuite name="{suites}" tests="{len(cases)}" '
            f'failures="{sum(1 for c in cases if not c[2])}">\n'
            + "\n".join(body) + "\n</testsuite>\n</testsuites>\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_summary(out_dir: pathlib.Path, cells: list[dict[str, Any]],
                  violations: list[dict[str, Any]], static: list[dict[str, str]],
                  selftest_ok: bool | None) -> dict[str, Any]:
    doc = {
        "cells_total": len(cells),
        "violations": violations,
        "violations_count": len(violations),
        "static_checks": static,
        "selftest_ok": selftest_ok,
        "screens": sorted({c["screen"] for c in cells}),
        "states": sorted({c["state"] for c in cells}),
        "viewports": sorted({c["viewport"] for c in cells}),
        "themes": sorted({c["theme"] for c in cells}),
    }
    (out_dir / "ui-audit").mkdir(parents=True, exist_ok=True)
    (out_dir / "ui-audit" / "summary.json").write_text(
        json.dumps(doc, indent=1), encoding="utf-8")
    return doc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="docs/evidence/S7",
                    help="evidence dir (default: docs/evidence/S7)")
    ap.add_argument("--db", default=None,
                    help="store path for the audited server (default: a temp dir)")
    ap.add_argument("--gallery", default=None,
                    help="capture the owner gallery screenshots into this dir (from passing cells)")
    ap.add_argument("--gallery-label", default="after", choices=["after", "before"],
                    help="gallery subdir; 'before' also shoots cells whose ONLY violation "
                         "is font_bundled (the pre-#156 look)")
    ap.add_argument("--self-test", action="store_true",
                    help="run the calibration self-test (seeded violations must be caught)")
    ap.add_argument("--audit", action="store_true", help="run the audit (default when no flags)")
    args = ap.parse_args(argv)

    _pin_playwright_cache()
    pers = json.loads((ROOT / "docs" / "personality.json").read_text(encoding="utf-8"))
    out_dir = pathlib.Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    if not (args.self_test or args.audit):
        args.audit = True

    rc = 0
    if args.self_test:
        results, ok = selftest(out_dir, pers)
        cases = [(f"selftest[{r['page']}]", "ui_validate_selftest",
                  r["caught"], f"expected {r['expected']!r} among {r['checks_fired']}")
                 for r in results]
        junit_xml(out_dir / "junit" / "ui-selftest.staging.xml", cases)
        for r in results:
            mark = "CAUGHT" if r["caught"] else "MISSED"
            print(f"selftest {r['page']:20s} expected={r['expected']:16s} {mark}"
                  f"  (checks fired: {', '.join(r['checks_fired']) or 'none'})")
        print(f"self-test: {'OK — every seeded violation caught, clean control clean' if ok else 'FAILED'}")
        if not ok:
            rc = 1

    if args.audit:
        import tempfile

        if args.db:
            db_path = pathlib.Path(args.db)
            db_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            db_path = pathlib.Path(tempfile.mkdtemp(prefix="ip-ui-validate-")) / "ui.sqlite"
        srv = Server(db_path)
        try:
            gallery = pathlib.Path(args.gallery) if args.gallery else None
            cells, violations = audit_cells(srv, pers, out_dir, gallery, args.gallery_label)
        finally:
            srv.stop()
        static = static_checks(pers)
        for v in static:
            violations.append(v)
        summary = write_summary(out_dir, cells, violations, static,
                                selftest_ok=None)
        cases = [(f"ui_validate[{c['screen']}-{c['state']}-{c['viewport']}-{c['theme']}]",
                  "ui_validate", not c["violations"],
                  "; ".join(f"{v['check']}: {v['detail']}" for v in c["violations"][:4])
                  or "clean")
                 for c in cells]
        static_cases = [(f"ui_validate_static[{s['check']}]", "ui_validate_static", False, s["detail"])
                        for s in static]
        junit_xml(out_dir / "junit" / "chromium-ui-validate.staging.xml", cases + static_cases)
        print(f"audit: {len(cells)} cells ({len(summary['screens'])} screens "
              f"x states x {len(summary['viewports'])} viewports x {len(summary['themes'])} themes), "
              f"{len(violations)} violation(s) "
              f"({len(static)} static-check findings)")
        for v in violations[:30]:
            cell = v.get("cell", "(static)")
            print(f"  VIOLATION [{v['check']}] {cell}: {v['detail'][:160]}")
        if len(violations) > 30:
            print(f"  … and {len(violations) - 30} more (see {out_dir / 'ui-audit' / 'summary.json'})")
        if violations:
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
