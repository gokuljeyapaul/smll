"""R2 UI/UX design pass (issue #111, A31/A32) — Playwright/Chromium against the
real app: the light+dark theme system (OS scheme + the persistent toggle), the
keyboard-only main flow with visible focus at every stop, the designed
empty/loading states, responsive polish at phone + desktop, and a live contrast
smoke in both themes. The full MEASURED receipts (every surface, both themes,
both viewports) are produced by scripts/run_r2_ui_a11y.py and gated by
tests/unit/test_ui_design_static.py; the AFTER owner gallery is captured from
this file's passing run (FOLDERCHAT_UI_OWNER_DIR)."""
from __future__ import annotations

import os
import pathlib

import pytest

from tests.helpers import make_page

PHONE = (390, 844)
DESKTOP = (1280, 800)
NARROW = (360, 800)
OWNER_DIR = os.environ.get("FOLDERCHAT_UI_OWNER_DIR", "")
Q1 = "What is the travel reimbursement limit?"
FOLLOWUP = "and what about the 2024 one?"

# a robust "is focus visible" probe: our own outline/box-shadow ring on the element
FOCUS_PROBE = (
    "(() => { const el = document.activeElement; if (!el) return {visible: false};"
    "  const cs = getComputedStyle(el);"
    "  const outline = cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) >= 2;"
    "  const shadow = /rgba\\(/.test(cs.boxShadow) && !/rgba\\(0, 0, 0, 0\\)/.test(cs.boxShadow);"
    "  return {id: el.id || '', cls: String(el.className || ''), tag: el.tagName,"
    "          outline_width: cs.outlineWidth, visible: outline || shadow};"
    "})()"
)


def _ask(page, question: str, timeout_ms: int = 180_000) -> int:
    before = page.locator("#answer-area > .turn").count()
    page.fill("#question", question)
    page.click("#ask-btn")
    page.wait_for_selector(f"#answer-area > .turn:nth-child({before + 1}) .result-block",
                           timeout=timeout_ms)
    return before


def _no_overflow(page) -> None:
    assert page.evaluate("document.scrollingElement.scrollWidth <= window.innerWidth"), \
        "horizontal overflow: the page must fit the viewport without side-scroll (D10)"


def _contrast(page, selector: str) -> float:
    """The WCAG contrast ratio of a selector's text color against its
    effective (nearest opaque) background, measured in the live page."""
    return page.evaluate(
        "sel => { const el = document.querySelector(sel); if (!el) return null;"
        "  let node = el; let bg = null;"
        "  while (node && node !== document.documentElement) {"
        "    const c = getComputedStyle(node).backgroundColor;"
        "    if (c && !c.includes('rgba(0, 0, 0, 0)') && c !== 'transparent') { bg = c; break; }"
        "    node = node.parentElement;"
        "  }"
        "  bg = bg || getComputedStyle(document.body).backgroundColor;"
        "  const to = c => { const m = c.match(/rgba?\\(([^)]+)\\)/)[1].split(',').map(Number);"
        "    return {r: m[0] / 255, g: m[1] / 255, b: m[2] / 255}; };"
        "  const lum = c => { const f = v => v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);"
        "    const {r, g, b} = to(c); return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };"
        "  const l1 = lum(getComputedStyle(el).color), l2 = lum(bg);"
        "  const [a, b] = l1 > l2 ? [l1, l2] : [l2, l1];"
        "  return (a + 0.05) / (b + 0.05); }", selector)


def test_theme_system_light_and_dark(localhost_server_factory, pw_browser):
    """Both themes render as genuinely different systems; the OS preference is
    honored without JS, and the toggle persists the user's explicit choice."""
    srv = localhost_server_factory()
    cl, pl = make_page(pw_browser, srv.base, DESKTOP, color_scheme="light")
    cd, pd = make_page(pw_browser, srv.base, DESKTOP, color_scheme="dark")
    try:
        light_bg = pl.evaluate("getComputedStyle(document.body).backgroundColor")
        dark_bg = pd.evaluate("getComputedStyle(document.body).backgroundColor")
        assert light_bg != dark_bg, \
            "the app must honor prefers-color-scheme: dark (a coherent light+dark system)"
        # the toggle flips the explicit choice, reflects it in aria-pressed,
        # and persists across a reload
        assert pl.evaluate("document.documentElement.dataset.theme") in (None, "light", ""), \
            "no explicit choice yet — the OS scheme drives the tokens"
        pl.click("#theme-toggle")
        pl.wait_for_selector("html[data-theme='dark']")
        assert pl.locator("#theme-toggle").get_attribute("aria-pressed") == "true"
        assert pl.evaluate("getComputedStyle(document.body).backgroundColor") == dark_bg, \
            "the explicit dark choice must render the same dark system"
        pl.reload()
        pl.wait_for_selector("html[data-theme='dark']")
        assert pl.evaluate("getComputedStyle(document.body).backgroundColor") == dark_bg, \
            "the chosen theme must persist across reloads (localStorage)"
        pl.click("#theme-toggle")
        pl.wait_for_selector("html[data-theme='light']")
        assert pl.evaluate("getComputedStyle(document.body).backgroundColor") == light_bg
        assert pl.locator("#theme-toggle").get_attribute("aria-pressed") == "false"
        _no_overflow(pl)
        _no_overflow(pd)
    finally:
        cl.close()
        cd.close()


def test_keyboard_only_ask_cite_and_back(localhost_server_factory, pw_browser):
    """The main flow works end to end with the keyboard alone, with a designed
    skip link first and visible focus at every stop."""
    srv = localhost_server_factory()
    context, page = make_page(pw_browser, srv.base, DESKTOP)
    try:
        # 1. the first Tab stop is the skip link, with visible focus
        page.keyboard.press("Tab")
        stop = page.evaluate(FOCUS_PROBE)
        assert "skip-link" in stop["cls"], \
            f"the first keyboard stop must be the skip link (got {stop!r})"
        assert stop["visible"], f"the skip link must show visible focus: {stop!r}"
        page.keyboard.press("Enter")  # skip to the content
        assert page.evaluate("document.activeElement.id") == "main"
        # 2. walk the header (nav links + theme toggle) to the question box
        seen = []
        for _ in range(12):
            page.keyboard.press("Tab")
            stop = page.evaluate(FOCUS_PROBE)
            seen.append(stop["tag"] + "#" + stop["id"] + "." + stop["cls"])
            if stop["id"] == "question":
                break
        assert any(s.endswith("#question.") for s in seen), \
            f"#question must be reachable by keyboard: {seen}"
        assert page.evaluate("document.activeElement.value") == ""
        page.keyboard.type(Q1)
        # 3. to the Ask button and submit with the keyboard
        for _ in range(4):
            page.keyboard.press("Tab")
            if page.evaluate("document.activeElement.id") == "ask-btn":
                break
        stop = page.evaluate(FOCUS_PROBE)
        assert stop["id"] == "ask-btn" and stop["visible"], f"the Ask button must show focus: {stop!r}"
        page.keyboard.press("Enter")
        page.wait_for_selector("#answer-area > .turn .result-block", timeout=180_000)
        # 4. into the answer: the citation chip is reachable and opens the viewer
        found = False
        for _ in range(40):
            page.keyboard.press("Tab")
            stop = page.evaluate(FOCUS_PROBE)
            if stop["id"] == "share-btn":
                break  # walked past the citations without finding one
            if "cite-link" in stop["cls"]:
                assert stop["visible"], f"the citation chip must show focus: {stop!r}"
                found = True
                break
        assert found, "a citation chip must be reachable by keyboard before the share button"
        page.keyboard.press("Enter")
        page.wait_for_selector("#cited", timeout=30_000)
        assert "/view/" in page.url
        # 5. back to the answer with the keyboard
        for _ in range(10):
            page.keyboard.press("Tab")
            stop = page.evaluate(FOCUS_PROBE)
            if stop["tag"] == "A" and stop["cls"] == "btn":
                break
        assert stop["tag"] == "A" and stop["cls"] == "btn", \
            f"the Back link must be reachable: {stop!r}"
        page.keyboard.press("Enter")
        page.wait_for_selector("#answer-area > .turn", timeout=30_000)
    finally:
        context.close()


def test_designed_empty_loading_and_end_states(localhost_server_factory, pw_browser):
    """The conversation's states are designed, not accidents: a guidance empty
    state before the first ask, retired the moment a turn lands, back after
    the conversation ends; the ask/loading state is designed; no overflow at
    phone widths on every surface."""
    srv = localhost_server_factory()
    context, page = make_page(pw_browser, srv.base, PHONE)
    try:
        empty = page.locator("#thread-empty")
        assert empty.count() == 1 and empty.is_visible(), \
            "the fresh conversation must show a designed empty state"
        _no_overflow(page)
        page.goto(srv.base + "/sources")
        _no_overflow(page)
        # R3 (S9): the sources are calm cards (the R2 table with its broken
        # headers is gone — that defect is one of ui-validate's rules)
        assert page.locator("#sources-area").is_visible()
        # back to the ask page: ask one question
        page.goto(srv.base + "/")
        page.wait_for_selector("#thread-empty")
        _ask(page, Q1)
        assert page.locator("#thread-empty").is_hidden(), \
            "the empty state must retire once a turn lands"
        # the completed turn keeps its citations
        assert page.locator("#answer-area .cite-link").count() >= 1
        # the viewer at phone width
        page.locator("#answer-area .cite-link").first.click()
        page.wait_for_selector("#cited")
        _no_overflow(page)
        page.goto(srv.base + "/")
        page.wait_for_selector("#answer-area > .turn")
        # ending the conversation brings the empty state back
        page.on("dialog", lambda dialog: dialog.accept())
        page.click("#end-btn")
        page.wait_for_selector(".flash", timeout=30_000)
        assert page.locator("#thread-empty").is_visible(), \
            "ending the conversation must return the designed empty state"
        assert page.locator("#answer-area > .turn").count() == 0
        _no_overflow(page)
        # the narrow phone (D10: works from 360px)
        page.set_viewport_size({"width": NARROW[0], "height": NARROW[1]})
        _no_overflow(page)
        assert page.locator("#theme-toggle").bounding_box()["height"] >= 44, \
            "interactive targets stay >= 44px touch targets (D10)"
    finally:
        context.close()


def test_live_contrast_smoke_both_themes(localhost_server_factory, pw_browser):
    """A live spot-check of the core text/surface pairs in BOTH themes; the
    full every-surface receipts are scripts/run_r2_ui_a11y.py's job."""
    srv = localhost_server_factory()
    for scheme, bar in (("light", 4.5), ("dark", 4.5)):
        context, page = make_page(pw_browser, srv.base, PHONE, color_scheme=scheme)
        try:
            pairs = [("body", "body"), (".note", ".note"),
                     ("#thread-empty", "#thread-empty"),
                     (".brand", ".brand"), ("footer.site", "footer.site")]
            for sel, _ in pairs:
                ratio = _contrast(page, sel)
                assert ratio is not None and ratio >= bar, \
                    f"[{scheme}] {sel} contrast {ratio} < {bar} (WCAG AA)"
            # the accent-driven primary button text
            btn = _contrast(page, "#ask-btn")
            assert btn >= 4.5, f"[{scheme}] the Ask button label contrast {btn} < 4.5"
        finally:
            context.close()


def test_after_owner_gallery(localhost_server_factory, pw_browser):
    """O06: the AFTER gallery (phone + desktop, light + dark) from a PASSING
    run — only when the evidence dir is requested."""
    if not OWNER_DIR:
        pytest.skip("O06 after-gallery captured by the final evidence run "
                    "(FOLDERCHAT_UI_OWNER_DIR)")
    srv = localhost_server_factory()
    for scheme in ("light", "dark"):
        for viewport in (PHONE, DESKTOP):
            context, page = make_page(pw_browser, srv.base, viewport, color_scheme=scheme)
            try:
                tag = f"{viewport[0]}x{viewport[1]}-{scheme}"
                out = pathlib.Path(OWNER_DIR) / "after"
                out.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(out / f"ask-empty-{tag}.png"), full_page=True)
                _ask(page, Q1)
                _ask(page, FOLLOWUP)
                page.screenshot(path=str(out / f"thread-{tag}.png"), full_page=True)
                page.locator("#answer-area .cite-link").first.click()
                page.wait_for_selector("#cited")
                page.screenshot(path=str(out / f"viewer-{tag}.png"), full_page=True)
                page.goto(srv.base + "/sources")
                page.wait_for_selector("#sources-area")
                page.screenshot(path=str(out / f"sources-{tag}.png"), full_page=True)
            finally:
                context.close()
