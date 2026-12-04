"""R3 personality gates (issue #118, plan slice S9, A36/A37) — the fast,
browser-free checks. The MEASURED in-browser evidence lives in
docs/evidence/R3-ui/ (ui-audit receipts + the calibration self-test, produced
by scripts/ui_validate.py against real Chromium) and is gated here; the copy
audit's rules are enforced directly on the copy file so CI re-verifies them on
every run. Fails while the round-3 personality layer is missing (RED)."""
from __future__ import annotations

import json
import pathlib
import re

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = PROJECT_ROOT / "src"
STATIC = SRC / "folderchat" / "static"
KIT = STATIC / "ui"
PERS = json.loads((PROJECT_ROOT / "docs" / "personality.json").read_text(encoding="utf-8"))
COPY = json.loads((STATIC / "copy.json").read_text(encoding="utf-8"))
EV = PROJECT_ROOT / "docs" / "evidence" / "R3-ui"
AUDIT = EV / "ui-audit"

REMOTE_RE = re.compile(r"https?://")
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
FUNC_RE = re.compile(r"\b(?:rgba?|hsla?)\(")
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF\uFE0F]")
WORD_RE = re.compile(r"\b(banned-word-must-never-match)\b")

# PERSONALITY §6: the exact state microcopy the copy file must carry
STATE_MICROCOPY = {
    "empty": {"title": "Ask anything about your files",
              "body": "Every answer quotes the exact passage it came from.",
              "action": "Add folder"},
    "loading": {"title": "Reading your files…"},
    "error": {"title": "That file wouldn't open",
              "body": "It may be damaged or locked. Try another, or remove it.",
              "action": "Try again"},
    "offline": {"title": "You're offline",
                "body": "Asking still works. Share links wait until you're back."},
    "not_found": {"title": "Not in your files",
                  "body": "None of your files answer that. Try other words, or add a folder."},
    "success": {"title": "Folder added. Ask away."},
    "confirm_destructive": {"title": "Remove this folder?",
                            "body": "Its quotes leave folderchat. The files stay where they are.",
                            "action": "Remove", "cancel": "Keep it"},
}


def _strings(node) -> list[str]:
    out: list[str] = []
    if isinstance(node, str):
        out.append(node)
    elif isinstance(node, dict):
        for v in node.values():
            out.extend(_strings(v))
    return out


ALL_COPY = _strings(COPY)


# ---------------------------------------------------------------------------
# A37: the copy file — the single source of every visible string
# ---------------------------------------------------------------------------
def test_the_copy_file_carries_the_exact_state_microcopy():
    states = COPY.get("states", {})
    for state, fields in STATE_MICROCOPY.items():
        assert state in states, f"copy.json states must carry {state!r}"
        for field, value in fields.items():
            assert states[state].get(field) == value, \
                f"states.{state}.{field} must be PERSONALITY §6's exact {value!r}"


def test_the_copy_file_never_says_the_banned_words():
    banned = [w for w in PERS["words"]["banned"]]
    for s in ALL_COPY:
        for w in banned:
            assert not re.search(r"\b" + re.escape(w) + r"\b", s), \
                f"a copy string says the banned word {w!r}: {s!r}"


def test_the_copy_file_obeys_the_voice_rules():
    max_sentence = PERS["voice"]["max_sentence_words"]
    for s in ALL_COPY:
        assert not EMOJI_RE.search(s), f"emoji in copy: {s!r}"
        for sent in re.split(r"(?<=[.!?…])\s+", s):
            words = sent.split()
            assert len(words) <= max_sentence, \
                f"a {len(words)}-word sentence exceeds the {max_sentence}-word rule: {sent!r}"
        assert s.count("!") <= PERS["voice"]["max_exclamations"], f"too many exclamations: {s!r}"


def test_the_copy_file_buttons_are_short_and_verb_first():
    """PERSONALITY §4: buttons up to 3 words, starting with a verb. The
    copy-file keys that render as buttons are the states' action/cancel fields
    and the screens' single-word commands."""
    verbs = {"ask", "add", "upload", "copy", "share", "remove", "keep", "end", "try",
             "sync", "sign", "clear", "back", "open", "use", "follow", "delete",
             "disconnect", "choose", "drop", "read"}
    buttons = []
    for state, fields in COPY.get("states", {}).items():
        for field in ("action", "cancel"):
            if field in fields:
                buttons.append((f"states.{state}.{field}", fields[field]))
    for key in ("ask.ask", "ask.copy", "ask.share", "ask.end", "sources.drive_add",
                "sources.sync", "sources.remove", "sources.remove_confirm",
                "sources.remove_cancel", "sources.disconnect", "sources.direct_signin",
                "sources.upload_delete", "upload.upload", "upload.choose",
                "settings.theme_use_light", "settings.theme_use_dark",
                "settings.theme_follow", "settings.danger_summary",
                "settings.danger_confirm", "settings.danger_cancel", "viewer.back",
                "viewer.open_in_drive"):
        node = COPY
        for part in key.split("."):
            node = node[part]
        buttons.append((key, node))
    for where, label in buttons:
        words = label.split()
        assert len(words) <= PERS["voice"]["max_button_words"], \
            f"{where} is a {len(words)}-word button: {label!r}"
        first = re.sub(r"[^a-z]", "", words[0].lower())
        assert first in verbs, f"{where} must start with a verb: {label!r}"


def test_the_web_app_renders_from_the_copy_file():
    """Every static visible string the real chrome and fragments emit is a
    copy.json value (A37's source-level half; the in-browser half —
    data-dyn-aware over every canned state — is ui-validate's copy check)."""
    from folderchat import webapp
    from folderchat.uicopy import all_strings

    copy_set = {re.sub(r"\s+", " ", v).strip() for v in all_strings()}
    wild = {re.sub(r"\{[a-z_]+\}", ".+", v) for v in copy_set}
    text_re = re.compile(r">([^<>]+)<")
    pages = [webapp._page("Ask", webapp._conv_root_html()),
             webapp._page("Sources", '<h1>Sources</h1>'
                          + webapp._drive_card(PROJECT_ROOT / ".cache" / "nonexistent")),
             webapp._page("Settings", '<h1>Settings</h1>'
                          + webapp._settings_fragment(PROJECT_ROOT / ".cache" / "nonexistent")),
             webapp._page("Upload", '<h1>Upload</h1>'
                          + webapp._uploads_fragment(PROJECT_ROOT / ".cache" / "nonexistent"))]
    for html in pages:
        for chunk in text_re.findall(html):
            text = re.sub(r"\s+", " ", chunk).strip()
            if not text:
                continue
            if text in copy_set:
                continue
            if any(re.fullmatch(w, text) for w in wild):
                continue
            pytest.fail(f"a visible string is not from copy.json: {text!r}")


# ---------------------------------------------------------------------------
# A36: the ui-build kit — tokens exactly the approved personality
# ---------------------------------------------------------------------------
def test_tokens_css_is_the_personality_palette():
    css = (KIT / "tokens.css").read_text(encoding="utf-8")
    light = re.search(r":root\s*\{(.*?)\}", css, re.S)
    dark = re.search(r':root\[data-theme="dark"\]\s*\{(.*?)\}', css, re.S)
    assert light and dark, "the kit must define light + dark token blocks"

    def value(block: str, name: str) -> str:
        m = re.search(r"--" + name + r":\s*([^;]+);", block)
        return m.group(1).strip().lower() if m else ""

    for theme, block in (("light", light.group(1)), ("dark", dark.group(1))):
        for name, hexv in PERS["palette"][theme].items():
            assert value(block, name) == hexv.lower(), \
                f"--{name} [{theme}] must be personality.json's {hexv}"


def test_app_layer_css_defines_no_colours():
    """The colour-literal scan: only tokens.css carries colours."""
    for rel in ("ui/components.css", "app.css"):
        text = (STATIC / rel).read_text(encoding="utf-8")
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        assert not HEX_RE.search(text), f"{rel} defines a hex literal (tokens only)"
        assert not FUNC_RE.search(text), f"{rel} uses a colour function (tokens only)"


def test_the_static_layer_stays_zero_remote():
    for asset in (STATIC / "app.css", STATIC / "app.js", KIT / "tokens.css",
                  KIT / "components.css"):
        assert not REMOTE_RE.search(asset.read_text(encoding="utf-8")), \
            f"{asset.name} references a remote origin (A18)"


# ---------------------------------------------------------------------------
# A37: the ?ui-state= hook exists ONLY in test/dev builds
# ---------------------------------------------------------------------------
def test_the_ui_state_hook_is_absent_outside_test_builds(monkeypatch, tmp_path):
    monkeypatch.delenv("FOLDERCHAT_UI_STATES", raising=False)
    from fastapi.testclient import TestClient

    from folderchat.webapp import WebSettings, create_app

    app = create_app(WebSettings(data_dir=tmp_path))
    client = TestClient(app)
    for url in ("/?ui-state=result", "/sources?ui-state=list", "/upload?ui-state=empty",
                "/settings?ui-state=default", "/view/1?ui-state=page"):
        r = client.get(url)
        assert r.status_code in (200, 404), url  # 404 = the honest empty-index viewer
        assert "data-ui-state" not in r.text, \
            f"the ?ui-state= hook must be ABSENT outside test builds (A37): {url}"
    # and the source reads the env var only at request time, importing the
    # state renderer lazily (nothing in the prod import graph)
    source = (SRC / "folderchat" / "webapp.py").read_text(encoding="utf-8")
    assert "from folderchat import uistates" in source  # the lazy, hook-only import
    assert "_UI_STATES_ENV" in source


def test_the_ui_state_hook_exists_in_test_builds(monkeypatch, tmp_path):
    monkeypatch.setenv("FOLDERCHAT_UI_STATES", "1")
    from fastapi.testclient import TestClient

    from folderchat.webapp import WebSettings, create_app

    app = create_app(WebSettings(data_dir=tmp_path))
    client = TestClient(app)
    r = client.get("/?ui-state=empty&ui-theme=dark")
    assert r.status_code == 200
    assert 'data-ui-state="empty"' in r.text
    assert 'data-theme="dark"' in r.text
    # an unlisted state is an honest 404, never a quiet fallback
    r = client.get("/?ui-state=no-such-state")
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# A36: the committed, MEASURED receipts from the passing ui-validate run
# ---------------------------------------------------------------------------
def _receipts() -> dict:
    path = AUDIT / "summary.json"
    if not path.is_file():
        pytest.fail("the ui-validate receipts are not committed — "
                    "scripts/run_r3_ui_final_evidence.sh must run on the final tree")
    return json.loads(path.read_text(encoding="utf-8"))


def test_committed_ui_validate_receipts_zero_violations():
    doc = _receipts()
    assert doc["violations_count"] == 0, \
        f"ui-validate must report ZERO violations (got {doc['violations_count']}: " \
        f"{doc['violations'][:3]})"
    assert not doc["static_checks"], f"static findings: {doc['static_checks']}"
    assert sorted(doc["screens"]) == ["ask", "settings", "sources", "upload", "viewer"]
    assert doc["viewports"] == ["1280x800", "390x844"], "phone + desktop viewports"
    assert doc["themes"] == ["dark", "light"], "light + dark themes"
    states = {s["states"] for s in PERS["screens"]}
    listed = {st for group in states for st in group}
    assert set(doc["states"]) == listed, "every personality-listed state must be covered"
    cells = json.loads((AUDIT / "cells.json").read_text(encoding="utf-8"))["cells"]
    expected_cells = sum(len(s["states"]) for s in PERS["screens"]) * 2 * 2
    assert doc["cells_total"] == len(cells) == expected_cells, \
        f"cells must be {expected_cells} (19 states with multiplicity x 2 viewports x 2 themes)"
    for cell in cells:
        assert cell["violations"] == [], f"a cell has violations: {cell}"


def test_committed_calibration_selftest_all_caught():
    path = AUDIT / "selftest.json"
    if not path.is_file():
        pytest.fail("the calibration self-test receipts are not committed (ui-audit/selftest.json)")
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["ok"] is True, "the self-test must pass: every seeded violation caught"
    seeded = [r for r in doc["results"] if r["page"] != "clean"]
    assert len(seeded) >= 17, f"the seeded R2-ui defect classes must all be present ({len(seeded)})"
    for r in seeded:
        assert r["caught"] is True, \
            f"seeded violation {r['page']!r} must be caught by {r['expected']!r}"
    clean = [r for r in doc["results"] if r["page"] == "clean"]
    assert clean and clean[0]["caught"] is True, \
        "the known-good control must pass clean (the validator does not over-trigger)"
    if (EV / "ui-selftest.log").is_file():
        log = (EV / "ui-selftest.log").read_text(encoding="utf-8")
        assert "every seeded violation caught" in log


def test_owner_gallery_committed_from_the_passing_run():
    """O08: the AFTER gallery — every screen, phone + desktop, light + dark,
    captured by the PASSING ui-validate run (before/ = the R2-ui UI)."""
    after = EV / "owner" / "after"
    assert after.is_dir(), "docs/evidence/R3-ui/owner/after must be committed"
    shots = sorted(p.name for p in after.glob("*.png"))
    assert shots, "the after gallery must contain screenshots"
    for screen in ("ask", "sources", "viewer", "upload", "settings"):
        assert any(s.startswith(screen + "-") for s in shots), \
            f"the after gallery must cover the {screen} screen"
    for vp in ("390x844", "1280x800"):
        assert sum(1 for s in shots if vp in s) >= 6, \
            f"the after gallery must cover {vp} for every screen/state pair"
    before = EV / "owner" / "before"
    assert before.is_dir() and any(before.glob("*.png")), \
        "the BEFORE gallery (the R2-ui UI) must be committed for the owner's comparison"
