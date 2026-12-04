"""R2 UI/UX design pass (issue #111, A31–A33) — the fast, browser-free gates.

The design layer is behavioral, not cosmetic-only: the pages must emit the
light+dark theme machinery (meta + toggle + tokens), a keyboard path (skip
link, focusable main, focus-visible styles), and designed empty/loading states
— while every selector and text the earlier slices' UI tests rely on stays
intact (the #110 thread UI is polished, not redesigned away). The static layer
stays zero-remote (the A18 posture: no CDN CSS/fonts/icons — vendored or
inlined only). The measured contrast/keyboard receipts live in
docs/evidence/R2-ui/a11y/ and are produced by scripts/run_r2_ui_a11y.py.
Fails while the design layer is missing (RED)."""
from __future__ import annotations

import json
import pathlib
import re

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
STATIC = PROJECT_ROOT / "src" / "folderchat" / "static"
KIT = STATIC / "ui"  # R3 (S9): the ui-build kit carries the tokens + components
CSS = KIT / "tokens.css"
COMPONENTS = KIT / "components.css"
APP_CSS = STATIC / "app.css"  # the app layer (layout only, no colour literals)
JS = STATIC / "app.js"
COPY = STATIC / "copy.json"  # R3 (A37): every visible string's single source
RECEIPTS = PROJECT_ROOT / "docs" / "evidence" / "R2-ui" / "a11y" / "contrast_receipts.json"
KEYBOARD = PROJECT_ROOT / "docs" / "evidence" / "R2-ui" / "a11y" / "keyboard_receipts.json"

REMOTE_RE = re.compile(r"https?://")


def _webapp():
    from folderchat import webapp

    return webapp


def _index_html() -> str:
    webapp = _webapp()
    return webapp._page("Ask", webapp._conv_root_html())


def _turn_html() -> str:
    webapp = _webapp()
    resolution = type("R", (), {"resolved": "What is the travel reimbursement limit for the 2024 one?",
                               "original": "and what about the 2024 one?"})()
    return webapp._turn_article("cid123", "and what about the 2024 one?", resolution,
                                "/ask/stream?q=x&mode=passages&cid=cid123&nonce=n1")


def test_index_has_the_theme_machinery():
    html = _index_html()
    assert 'name="color-scheme"' in html and "light dark" in html, \
        "the pages must declare both color schemes (dark is a first-class theme)"
    assert 'id="theme-toggle"' in html, "the theme toggle must be reachable in the header"
    btn = re.search(r'<button id="theme-toggle"[^>]*>', html)
    assert btn, "the theme toggle must be a button"
    assert "aria-pressed" in btn.group(0), "the toggle must expose its state (aria-pressed)"
    assert re.search(r'id="theme-toggle"[^>]*aria-label="[^"]+"', html), \
        "the toggle must have an accessible name"


def test_css_defines_a_coherent_light_and_dark_token_system():
    """R3 (S9): the tokens live in the ui-build kit (static/ui/tokens.css) and
    are docs/personality.json's approved palette verbatim."""
    css = CSS.read_text(encoding="utf-8")
    assert ":root" in css and "[data-theme=\"dark\"]" in css, \
        "the tokens must exist for both themes with a manual override"
    assert "@media (prefers-color-scheme: dark)" in css, \
        "the dark theme must follow the OS scheme when the user has not chosen"
    light = re.search(r":root\s*\{(.*?)\}", css, re.S)
    dark = re.search(r':root\[data-theme="dark"\]\s*\{(.*?)\}', css, re.S)
    assert light and dark, "both token blocks must exist"
    for var in ("--bg", "--surface", "--text", "--border", "--accent"):
        assert f"var({var})" in COMPONENTS.read_text(encoding="utf-8") \
            or f"var({var})" in APP_CSS.read_text(encoding="utf-8"), \
            f"components must be token-driven ({var})"
        assert var + ":" in light.group(1), f"the light theme must define {var}"
        assert var + ":" in dark.group(1), f"the dark theme must define {var}"
    def value(block: str, var: str) -> str:
        m = re.search(var + r":\s*([^;]+);", block)
        return m.group(1).strip() if m else ""
    assert value(light.group(1), "--text") != value(dark.group(1), "--text"), \
        "light and dark must be genuinely different systems"
    assert value(light.group(1), "--bg") != value(dark.group(1), "--bg")
    # and the palette is the APPROVED personality's, not a new invention
    pers = json.loads((PROJECT_ROOT / "docs" / "personality.json").read_text(encoding="utf-8"))
    assert value(light.group(1), "--accent") == pers["palette"]["light"]["accent"].lower()
    assert value(dark.group(1), "--accent") == pers["palette"]["dark"]["accent"].lower()


def test_css_has_designed_focus_and_motion():
    """R3 (S9): the focus ring lives in the kit's component layer; the app
    layer keeps the skip-link styling and the reduced-motion respect."""
    assert ":focus-visible" in COMPONENTS.read_text(encoding="utf-8"), \
        "keyboard focus must be designed, not default"
    assert "prefers-reduced-motion" in COMPONENTS.read_text(encoding="utf-8"), \
        "reduced motion must be respected"
    assert ".skip-link" in APP_CSS.read_text(encoding="utf-8"), \
        "the skip link must be styled (hidden until focused)"


def test_static_layer_stays_zero_remote():
    for asset in (CSS, JS):
        text = asset.read_text(encoding="utf-8")
        hits = REMOTE_RE.findall(text)
        assert not hits, \
            f"{asset.name} references remote origins {hits} — the UI must load no remote resource (A18)"


def test_theme_toggle_is_wired_in_js():
    js = JS.read_text(encoding="utf-8")
    assert "theme-toggle" in js and "data-theme" in js, \
        "the toggle must actually switch the theme"
    assert "localStorage" in js, "the chosen theme must persist across reloads"


def test_index_has_a_keyboard_path():
    html = _index_html()
    assert re.search(r'class="skip-link"', html), "a skip link must exist before the header"
    assert re.search(r'<main id="main"[^>]*tabindex="-1"', html), \
        "main must be the skip target (focusable)"


def test_conv_root_has_a_designed_empty_state():
    webapp = _webapp()
    fresh = webapp._conv_root_html()
    assert 'id="thread-empty"' in fresh and "empty-state" in fresh, \
        "the fresh conversation must show a designed empty state, not a blank area"
    assert re.search(r'id="thread-empty"[^>]*>\s*<', fresh), "the empty state must carry guidance text"
    # the empty state must NOT render when the thread restores with turns
    from folderchat.conversation import Conversation, Turn

    conv = Conversation(session_id="sid")
    conv.turns.append(Turn(role="user", text="q1", resolved="q1"))
    restored = webapp._restored_thread(conv)
    assert 'id="thread-empty"' not in webapp._conv_root_html(restored=restored), \
        "a restored thread must not show the empty state"
    # and the JS must retire it the moment the first turn lands
    assert "thread-empty" in JS.read_text(encoding="utf-8"), \
        "the empty state must be retired when the first turn arrives"


def test_existing_ui_contract_survives_the_design_pass():
    """Every selector and marker the earlier slices' UI tests + flows rely on
    still resolves on the emitted pages (polish, not redesign)."""
    webapp = _webapp()
    index = _index_html()
    for marker in ('id="question"', 'id="mode"', 'id="ask-btn"', 'id="answer-area"',
                   'id="end-btn"', 'id="conv-root"', 'id="conv-cid"', 'id="end-cid"',
                   'aria-live="polite"', 'maxlength="1000"'):
        assert marker in index, f"the ask page must keep {marker}"
    turn = _turn_html()
    for marker in ('class="turn"', "sse-connect", "sse-swap", "Interpreted as",
                   'class="msg user"', 'class="msg assistant"'):
        assert marker in turn, f"the thread turn must keep {marker}"
    p = {"chunk_id": 7, "file": "travel_policy_2026.md", "page": 3, "heading": "", "text": "quoted"}
    assert 'class="passage"' in webapp._passage_card(1, p)
    assert "cite-link" in webapp._citation_li({"n": 1, "chunk_id": 7, "file": "f.md",
                                               "page": 1, "heading": "", "quote": "q"})
    final = webapp._final_block("share", mode_note="m")
    for marker in ('class="result-block"', 'class="share-text"', 'id="share-btn"',
                   'id="os-share-btn"'):
        assert marker in final, f"the final block must keep {marker}"
    src = (PROJECT_ROOT / "src" / "folderchat" / "webapp.py").read_text(encoding="utf-8")
    for marker in ('id="upload-form"', 'id="upload-input"', 'id="upload-btn"',
                   'id="uploads-area"', 'id="drive-area"', 'id="sources-area"',
                   'id="cited"', "not-found"):
        assert marker in src, f"the web app must keep {marker}"
    # R3 (A37): the human string lives in the copy file now, referenced by key
    assert "sources.uploads_heading" in src, "the web app must keep the uploads section"
    assert "Phone uploads" in COPY.read_text(encoding="utf-8"), \
        "the copy file must carry the uploads heading"


def test_committed_a11y_receipts():
    """The measured receipts (scripts/run_r2_ui_a11y.py) are committed: every
    text/background pair in BOTH themes and BOTH viewports meets WCAG AA, and
    the keyboard receipts record a visible-focus stop for every interactive
    element on the main flow."""
    if not RECEIPTS.is_file():
        pytest.fail("the a11y contrast receipts are not committed "
                    "(scripts/run_r2_ui_a11y.py must run on the final tree)")
    doc = json.loads(RECEIPTS.read_text(encoding="utf-8"))
    themes = {s.get("theme") for s in doc.get("surfaces", [])}
    assert themes == {"light", "dark"}, f"receipts must cover both themes (got {themes})"
    viewports = {s.get("viewport") for s in doc.get("surfaces", [])}
    assert viewports == {"390x844", "1280x800"}, "receipts must cover phone + desktop"
    pairs = doc.get("pairs_measured", 0)
    assert pairs >= 200, f"the receipts must measure a real surface set (got {pairs} pairs)"
    violations = doc.get("violations", [])
    assert not violations, f"contrast violations: {violations[:5]}"
    for surface in doc.get("surfaces", []):
        assert surface.get("pairs", 0) > 0, f"surface {surface.get('page')} measured nothing"
    bgs = doc.get("body_background", {})
    assert bgs, "the receipts must record the measured body background per theme"
    for vp in ("390x844", "1280x800"):
        assert bgs.get(f"{vp}-light") != bgs.get(f"{vp}-dark"), \
            f"the receipts show the dark scheme rendering the light background at {vp} " \
            "— the theme system was not honored"
    kb = json.loads(KEYBOARD.read_text(encoding="utf-8"))
    stops = kb.get("stops", [])
    assert stops, "the keyboard receipts must record the tab sequence"
    for stop in stops:
        assert stop.get("focus_visible") is True, \
            f"invisible focus on {stop.get('element')!r} — keyboard users cannot see where they are"
        assert stop.get("outline_width_px", 0) >= 2
    ids = " ".join(s.get("element", "") for s in stops)
    for expected in ("skip-link", "theme-toggle", "question", "ask-btn", "cite-link"):
        assert expected in ids, f"the keyboard flow must pass through {expected}"
