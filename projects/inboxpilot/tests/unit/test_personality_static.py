"""S7 (A22/A23) — the fast, browser-free personality gates.

The copy file is a contract, not vibes: the §6 state microcopy must match
docs/PERSONALITY.md EXACTLY, the banned words never appear, every sentence
fits the voice budget, the buttons are short and verb-first, no emoji. The
kit is the only home for colour (tokens.css == personality.json's palette
verbatim; the app layers carry no colour literals). The ?ui-state= hook
must be ABSENT from production builds — asserted at the source level (the
AST: uistates imported only inside the env-gated function) and at the
behaviour level (the real route, called without the env, never renders a
canned state). The static-check detectors are calibrated on seeded
violations (each must be able to fail). The measured in-browser receipts
live in docs/evidence/S7/ (ui-validate: contrast, focus, layout, the copy
audit on every screen x state x viewport x theme cell).

RED on the S6 tree: the tokens mismatch the approved palette, base.css
carries colour literals, the copy file misses the required states.
"""
from __future__ import annotations

import ast
import json
import pathlib
import re
import sys

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCS = PROJECT_ROOT / "docs"
STATIC = PROJECT_ROOT / "src" / "inboxpilot" / "static"
KIT = STATIC / "ui"  # the ui-build kit: tokens + components
TOKENS = KIT / "tokens.css"
COMPONENTS = KIT / "components.css"
APP_CSS = STATIC / "base.css"  # the app layer (layout only, no colour literals)
COPY = STATIC / "copy.json"  # A23: every visible string's single source
PERSONALITY = DOCS / "personality.json"
WEBAPP = PROJECT_ROOT / "src" / "inboxpilot" / "webapp.py"

sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
sys.path.insert(0, str(PROJECT_ROOT / "src"))

HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
FUNC_RE = re.compile(r"\b(?:rgba?|hsla?)\(")
EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\u2600-\u27BF\U0001F000-\U0001F02F"
    "\U0001F0A0-\U0001F0FF\u2B00-\u2BFF\uFE0F]")

# PERSONALITY.md §6 verbatim (the owner-approved microcopy - never edited to pass)
STATES_SPEC: dict[str, tuple[str, str | None, str | None, str | None]] = {
    "empty": ("Nothing here yet", "Connect a mailbox, or import an export to try it offline.",
              "Connect mailbox", None),
    "loading": ("Reading new mail…", None, None, None),
    "error": ("Couldn't reach your mailbox", "Check the connection or the app password, then try again.",
              "Try again", None),
    "offline": ("You're offline", "Summaries and drafts still work. New mail arrives when you're back.",
                None, None),
    "not_found": ("No thread matches that", "Try a name, a subject or a date.", None, None),
    "success": ("All caught up. Enjoy the quiet.", None, None, None),
    "confirm_destructive": ("Archive these threads?", "They leave your inbox. You can find them in Archive.",
                             "Archive", "Not now"),
}

# the keys that render buttons (the button budget + verb-first rule)
BUTTON_KEYS = [
    "states.empty.action", "states.error.action", "states.confirm_destructive.action",
    "states.confirm_destructive.cancel", "inbox.sync", "inbox.archive_action",
    "thread.save_edit", "thread.repropose", "thread.approve_draft", "approvals.approve",
    "briefing.share", "chrome.theme_dark", "chrome.theme_light",
]
VERBS = {"sync", "connect", "share", "approve", "save", "edit", "write", "try",
         "archive", "not", "switch", "open", "import", "retry", "back", "keep"}


def _pers() -> dict:
    return json.loads(PERSONALITY.read_text(encoding="utf-8"))


def _copy() -> dict:
    return json.loads(COPY.read_text(encoding="utf-8"))


def _lookup(doc: dict, dotted: str) -> str:
    node = doc
    for part in dotted.split("."):
        assert isinstance(node, dict) and part in node, f"missing copy key {dotted!r}"
        node = node[part]
    assert isinstance(node, str), f"copy key {dotted!r} is not a string"
    return node


def _all_strings(doc: dict) -> list[str]:
    out: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, str):
            out.append(node)
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)

    walk(doc)
    return out


# ---------------------------------------------------------------------------
# the copy file: the §6 microcopy, the vocabulary, the voice budgets
# ---------------------------------------------------------------------------
def test_every_required_state_is_present_with_the_exact_microcopy() -> None:
    """A23: personality.json's required_copy states all exist and match
    PERSONALITY.md §6 EXACTLY (the owner's words, never bent to pass)."""
    copy = _copy()
    assert copy["states"], "the copy file carries a states table"
    for state in _pers()["required_copy"]:
        assert state in copy["states"], f"required state {state!r} missing from the copy file"
        title, body, action, cancel = STATES_SPEC[state]
        assert copy["states"][state]["title"] == title, state
        if body is not None:
            assert copy["states"][state]["body"] == body, state
        if action is not None:
            assert copy["states"][state]["action"] == action, state
        if cancel is not None:
            assert copy["states"][state]["cancel"] == cancel, state


def test_the_copy_file_never_says_a_banned_word_or_emoji() -> None:
    banned = _pers()["words"]["banned"]
    for s in _all_strings(_copy()):
        for w in banned:
            assert not re.search(r"\b" + re.escape(w) + r"\b", s, re.I), \
                f"banned word {w!r} in copy string: {s!r}"
        assert not EMOJI_RE.search(s), f"emoji in copy string: {s!r}"


def test_every_copy_sentence_fits_the_voice_budget() -> None:
    max_words = _pers()["voice"]["max_sentence_words"]
    for s in _all_strings(_copy()):
        for sentence in re.split(r"(?<=[.!?…])\s+", s):
            words = len(sentence.strip().split())
            assert words <= max_words, \
                f"{words}-word sentence (>{max_words}): {sentence!r}"


def test_every_button_is_short_and_verb_first() -> None:
    max_words = _pers()["voice"]["max_button_words"]
    copy = _copy()
    for key in BUTTON_KEYS:
        value = _lookup(copy, key)
        words = value.split()
        assert len(words) <= max_words, f"{key} is a {len(words)}-word button: {value!r}"
        assert words[0].lower().strip(",.!?") in VERBS, \
            f"{key} is not verb-first: {value!r}"


# ---------------------------------------------------------------------------
# the kit: tokens == the approved palette, no colour anywhere else
# ---------------------------------------------------------------------------
def test_tokens_css_is_the_approved_palette_verbatim_both_themes() -> None:
    """A22: the kit's tokens.css carries personality.json's palette EXACTLY
    (light and dark); ui_validate re-measures the same equality."""
    css = TOKENS.read_text(encoding="utf-8")
    light = re.search(r":root\s*\{(.*?)\}", css, re.S)
    dark = re.search(r':root\[data-theme="dark"\]\s*\{(.*?)\}', css, re.S)
    assert light and dark, "tokens.css must define a light and a dark block"
    for theme, block in (("light", light.group(1)), ("dark", dark.group(1))):
        for name, hexv in _pers()["palette"][theme].items():
            m = re.search(r"--" + re.escape(name) + r":\s*([^;]+);", block)
            assert m and m.group(1).strip().lower() == hexv.lower(), \
                f"--{name} [{theme}] != the approved {hexv}"


def test_dark_follows_the_os_scheme_until_the_user_chooses() -> None:
    css = TOKENS.read_text(encoding="utf-8")
    assert "@media (prefers-color-scheme: dark)" in css, \
        "the dark theme must follow the OS scheme when the user has not chosen"
    assert ":root:not([data-theme=\"light\"])" in css, \
        "the OS dark scheme must respect an explicit light choice"
    base = (PROJECT_ROOT / "src" / "inboxpilot" / "templates" / "base.html").read_text(encoding="utf-8")
    assert 'name="color-scheme" content="light dark"' in base, \
        "the pages must declare both color schemes (dark is first-class)"
    assert 'id="theme-toggle"' in base and "aria-pressed" in base, \
        "the theme toggle must be a real, stateful button"


def test_the_app_layers_define_no_colours() -> None:
    """The colour-literal scan (A22): components.css and base.css are
    token-driven only; tokens.css is the single home for colour."""
    for path in (COMPONENTS, APP_CSS):
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        assert not HEX_RE.search(text), f"{path.name} defines a hex literal"
        assert not FUNC_RE.search(text), f"{path.name} uses a colour function"


# ---------------------------------------------------------------------------
# A23: the ?ui-state= hook is ABSENT from production builds
# ---------------------------------------------------------------------------
def test_the_hook_import_is_source_gated_to_test_builds() -> None:
    """The AST: webapp.py imports uistates EXACTLY ONCE, inside a function
    whose body checks the env flag — never at module level."""
    tree = ast.parse(WEBAPP.read_text(encoding="utf-8"))
    hook_imports = [
        node for node in ast.walk(tree)
        if (isinstance(node, ast.Import) and any(a.name == "inboxpilot.uistates" for a in node.names))
        or (isinstance(node, ast.ImportFrom) and node.module == "inboxpilot.uistates")
        or (isinstance(node, ast.ImportFrom) and node.module == "inboxpilot"
            and any(a.name == "uistates" for a in node.names))
    ]
    assert len(hook_imports) == 1, \
        f"uistates must be imported exactly once (the env-gated lazy import): {len(hook_imports)}"
    node = hook_imports[0]
    # the import must sit inside a function that checks the env flag first
    source = WEBAPP.read_text(encoding="utf-8")
    imp_at = source.index("from inboxpilot import uistates")
    fn_start = source.rfind("def ", 0, imp_at)
    next_def = source.find("\ndef ", imp_at)
    fn_body = source[fn_start:next_def if next_def != -1 else len(source)]
    assert "_UI_STATES_ENV" in fn_body and "os.environ.get" in fn_body, \
        "the uistates import must be gated on the env flag inside its function"


def _route(path: str, query: str):
    """Call the real route function directly (no HTTP layer): the request the
    behaviour gate needs, with the app's own template machinery."""
    from fastapi.routing import APIRoute
    from starlette.requests import Request

    from inboxpilot.webapp import create_app

    scope = {"type": "http", "http_version": "1.1", "method": "GET", "scheme": "http",
             "path": path, "query_string": query.encode(), "headers": [],
             "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80)}
    app = create_app(_route.db, imap_configured=False)  # type: ignore[attr-defined]
    for r in app.routes:
        if isinstance(r, APIRoute) and r.path == path and "GET" in r.methods:
            return r.endpoint(Request(scope))
    raise AssertionError(f"no GET route for {path}")


def test_the_hook_is_behaviourally_absent_without_the_env(tmp_path,
                                                          monkeypatch) -> None:
    """Without INBOXPILOT_UI_STATES the ?ui-state= parameter is IGNORED: the
    real screen renders (no data-ui-state marker, no canned state)."""
    from inboxpilot.uistates import seed_store

    _route.db = tmp_path / "prod.sqlite"  # type: ignore[attr-defined]
    tid = seed_store(_route.db)  # type: ignore[attr-defined]
    monkeypatch.delenv("INBOXPILOT_UI_STATES", raising=False)
    resp = _route("/", "ui-state=list&ui-theme=dark")
    body = resp.body.decode()
    assert "data-ui-state" not in body, "the hook must be inert without the env flag"
    assert "data-theme=" not in body, "the theme param is unread in production builds"
    assert "Sync now" in body, "the real inbox rendered (not a canned state)"
    # and with the flag: the SAME route renders the canned state, marked
    monkeypatch.setenv("INBOXPILOT_UI_STATES", "1")
    resp = _route("/", "ui-state=list&ui-theme=dark")
    body = resp.body.decode()
    assert 'data-ui-state="list"' in body and 'data-theme="dark"' in body
    assert "Contract needs your reply" in body, "the canned list state rendered"
    # an unknown state is an honest 404, never a quiet fallback
    with pytest.raises(Exception) as excinfo:  # noqa: PT011 - the route raises HTTPException
        _route("/", "ui-state=nonsense")
    assert getattr(excinfo.value, "status_code", None) == 404
    assert tid  # (the seeded thread id, kept for parity with the e2e flows)


# ---------------------------------------------------------------------------
# the copy loader: fail closed (never render unvetted prose)
# ---------------------------------------------------------------------------
def test_the_copy_loader_fails_closed(tmp_path, monkeypatch) -> None:
    from inboxpilot import uicopy

    assert uicopy.t("chrome.brand") == "inboxpilot"
    filled = uicopy.tf("briefing.open_drafts_note", count="3")
    assert filled == "3 drafts wait for your approval on the Approvals page."
    with pytest.raises(KeyError):
        uicopy.t("no.such.key")
    with pytest.raises(KeyError):
        uicopy.tf("thread.language_unsupported", wrong="field")
    monkeypatch.setattr(uicopy, "_STATIC_DIR", tmp_path)
    with pytest.raises((FileNotFoundError, ValueError)):
        uicopy.load_copy()
    broken = tmp_path / "copy.json"
    broken.write_text("{ not json", encoding="utf-8")
    with pytest.raises(ValueError):
        uicopy.load_copy()


# ---------------------------------------------------------------------------
# the static-check detectors are calibrated (each must be able to fail)
# ---------------------------------------------------------------------------
def test_the_static_check_detectors_bite_on_seeded_violations(tmp_path) -> None:
    """The ui-validate static gates catch a wrong token, a colour literal in
    the app layer and a missing copy file — and pass clean on the real tree."""
    import ui_validate

    pers = _pers()
    seeded = tmp_path
    kit = seeded / "src" / "inboxpilot" / "static" / "ui"
    kit.mkdir(parents=True)
    (kit / "tokens.css").write_text(
        ":root { --bg: #f6f6f9; --accent: #4338ca; }\n"
        ':root[data-theme="dark"] { --bg: #131320; --accent: #a5a1ff; }\n',
        encoding="utf-8")  # a token set MISSING most approved values
    (kit / "components.css").write_text(
        ".btn { background: var(--surface); }\n.btn.bad { color: #ffffff; }\n",
        encoding="utf-8")  # a colour literal outside tokens
    findings = ui_validate.static_checks(pers, root=seeded)
    kinds = {f["check"] for f in findings}
    assert "tokens" in kinds, f"the wrong-token detector must fire: {findings}"
    assert "colour_literals" in kinds, f"the colour-literal detector must fire: {findings}"
    assert "copy" in kinds, "the missing-copy detector must fire (A23)"
    # the clean control: the real tree passes with zero findings
    assert ui_validate.static_checks(pers) == [], "the real tree is clean"
