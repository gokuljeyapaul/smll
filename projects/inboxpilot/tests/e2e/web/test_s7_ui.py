"""S7 (A22/A23) the browser contract: the personality on the real screens.

The full zero-violation matrix (every screen x state x viewport x theme) is
scripts/ui_validate.py's run (docs/evidence/S7/ui-audit) — these tests pin
the BEHAVIOUR the matrix cannot see: the ?ui-state= hook is absent from a
real production server (no env, real Chromium), the theme toggle is a real
control, the copy on a populated screen comes from the copy file (no
pre-slice hardcoded leftovers), Sync now fails closed and visibly with no
mailbox, the bulk archive confirm proposes and never executes (A16), the
language notice is the human phrase with the code behind the disclosure
(the S6 test's strictly-stronger successor), and connect refuses visibly
where the keyring cannot store (the S3 headless path).
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from conftest import PROJECT_ROOT

pytestmark = pytest.mark.fast


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Server:
    def __init__(self, proc, base):
        self.proc, self.base = proc, base

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            self.proc.kill()


def _start_ui(db_path, ui_states: bool = False, extra_env: dict | None = None):
    port = _free_port()
    env = dict(os.environ)
    env.pop("INBOXPILOT_IMAP_HOST", None)  # no mailbox: sync/connect fail closed, visibly
    env.pop("INBOXPILOT_UI_STATES", None)
    if ui_states:
        env["INBOXPILOT_UI_STATES"] = "1"
    env.update(extra_env or {})
    proc = subprocess.Popen(
        [sys.executable, "-m", "inboxpilot", "serve", "--port", str(port), "--db", str(db_path)],
        cwd=str(PROJECT_ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(base + "/healthz", timeout=2) as r:
                if r.status == 200:
                    return _Server(proc, base)
        except (urllib.error.URLError, OSError):
            pass
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise AssertionError(f"serve exited rc={proc.returncode} before /healthz:\n{out}")
        time.sleep(0.3)
    proc.terminate()
    raise AssertionError("serve did not become healthy in 90s")


def _copy_values() -> set[str]:
    doc = json.loads((PROJECT_ROOT / "src" / "inboxpilot" / "static" / "copy.json")
                     .read_text(encoding="utf-8"))
    out: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, str):
            out.append(" ".join(node.split()))
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)

    walk(doc)
    return set(out)


def _seeded(tmp_path):
    from inboxpilot.uistates import seed_store

    db = tmp_path / "s7.sqlite"
    seed_store(db)
    return db


def _thread_id_by_subject(db, subject: str) -> int:
    from inboxpilot.store import Store

    for t in Store(db).threads():
        if subject in t.subject:
            return t.id
    raise AssertionError(f"no seeded thread with subject {subject!r}")


def test_every_screen_state_renders_through_the_hook(pw_browser, tmp_path):
    """A22's smoke over the states hook: every personality.json state renders
    (200, marked) on the real server with the hook env set."""
    db = _seeded(tmp_path)
    server = _start_ui(db, ui_states=True)
    try:
        page = pw_browser.new_page()
        screens = [("inbox", "/", ["empty", "loading", "list", "full", "offline", "error"]),
                   ("briefing", "/briefing", ["empty", "briefing", "full"]),
                   ("connect", "/connect", ["empty", "connected", "error"]),
                   ("approvals", "/approvals", ["empty", "open", "done"])]
        for _, path, states in screens:
            for state in states:
                resp = page.goto(f"{server.base}{path}?ui-state={state}&ui-theme=dark",
                                 timeout=20000)
                assert resp is not None and resp.status == 200, f"{path} {state} renders"
                assert page.get_attribute("body", "data-ui-state") == state, \
                    f"the {state} state is marked on the body"
        page.close()
    finally:
        server.stop()


def test_the_hook_is_absent_from_a_real_production_server(pw_browser, tmp_path):
    """A23: no env flag, real Chromium - the ?ui-state= and ?ui-theme=
    parameters are inert; the real screen renders with no markers."""
    db = _seeded(tmp_path)
    server = _start_ui(db, ui_states=False)
    try:
        page = pw_browser.new_page()
        page.goto(server.base + "/?ui-state=list&ui-theme=dark", timeout=20000)
        assert page.get_attribute("body", "data-ui-state") is None, \
            "the state hook must be inert without the test-build env flag"
        assert page.get_attribute("html", "data-theme") is None, \
            "the theme param is unread in production builds (the toggle is the control)"
        assert "Sync now" in page.inner_text("body"), "the real inbox rendered"
        page.close()
    finally:
        server.stop()


def test_the_theme_toggle_is_a_real_control(pw_browser, tmp_path):
    db = _seeded(tmp_path)
    server = _start_ui(db)
    try:
        page = pw_browser.new_page()
        page.goto(server.base + "/", timeout=20000)
        assert page.get_attribute("#theme-toggle", "aria-pressed") == "false"
        page.click("#theme-toggle")
        assert page.get_attribute("html", "data-theme") == "dark"
        assert page.get_attribute("#theme-toggle", "aria-pressed") == "true"
        assert page.inner_text("#theme-toggle") == "Switch to light"
        page.click("#theme-toggle")
        assert page.get_attribute("html", "data-theme") == "light"
        assert page.inner_text("#theme-toggle") == "Switch to dark"
        page.close()
    finally:
        server.stop()


def test_the_populated_screen_copy_comes_from_the_copy_file(pw_browser, tmp_path):
    """A23 on a real populated screen: the visible buttons and the footer are
    copy-file strings; the pre-slice hardcoded leftovers ('message(s)' in the
    list rows) are gone."""
    db = _seeded(tmp_path)
    server = _start_ui(db)
    try:
        page = pw_browser.new_page()
        page.goto(server.base + "/", timeout=20000)
        copy_values = _copy_values()
        for text in page.locator("button").all_inner_texts():
            assert " ".join(text.split()) in copy_values, \
                f"a button string outside the copy file: {text!r}"
        assert page.inner_text("footer") in copy_values
        body = page.inner_text("body")
        assert "Needs your reply" in body and "Sync now" in body
        assert " messages" not in body and "message\n" not in body, \
            "the hardcoded message-count string is gone (the pre-slice copy leak)"
        page.close()
    finally:
        server.stop()


def test_sync_now_fails_closed_and_visibly_without_a_mailbox(pw_browser, tmp_path):
    db = _seeded(tmp_path)
    server = _start_ui(db)
    try:
        page = pw_browser.new_page()
        page.goto(server.base + "/", timeout=20000)
        page.click("#sync-now")
        page.wait_for_selector("#sync-error", timeout=20000)
        assert "Couldn't reach your mailbox" in page.inner_text("#sync-error")
        assert page.query_selector("#sync-error button") is not None, \
            "the error state carries its Try again action"
        page.close()
    finally:
        server.stop()


def test_the_archive_confirm_proposes_and_never_executes(pw_browser, tmp_path):
    """A16's surface: the bulk confirm creates archive PROPOSALS (approval-
    gated); nothing executes and the threads stay in the inbox."""
    from inboxpilot.store import Store

    db = _seeded(tmp_path)
    server = _start_ui(db)
    try:
        page = pw_browser.new_page()
        page.goto(server.base + "/", timeout=20000)
        page.click("[data-toggle='confirm-newsletter']")
        page.wait_for_selector("#confirm-newsletter:not([hidden])", timeout=10000)
        assert "Archive these threads?" in page.inner_text("#confirm-newsletter")
        page.click("#confirm-newsletter form button")
        page.wait_for_selector("#archive-done", timeout=20000)
        assert "Proposed. They wait on the Approvals page." in page.inner_text("#archive-done")
        page.goto(server.base + "/approvals", timeout=20000)
        rows = page.locator("article.proposal")
        assert rows.count() >= 1, "the archive proposal waits for approval"
        kinds = set(rows.locator("p.kind span").all_inner_texts())
        assert any("Archive the thread" in k for k in kinds), kinds
        assert page.query_selector(".status-executed") is None, \
            "nothing executed - the queue only waits"
        store = Store(db)
        assert any(p.kind == "archive" and p.status == "proposed"
                   for p in store.proposals()), "the proposal is recorded, proposed"
        assert store.threads(), "the threads are all still in the inbox"
        page.close()
    finally:
        server.stop()


def test_the_language_notice_is_human_the_code_stays_assertable(pw_browser, tmp_path):
    """The S6 briefing test's strictly-stronger successor: the visible notice
    is the human phrase (PERSONALITY §9 - no internal codes in the default
    view); the refusal code lives behind the thread screen's disclosure AND
    on the server side (the briefing data the CLI shares)."""
    from inboxpilot.briefing import briefing_data

    db = _seeded(tmp_path)
    flags_db = db.with_name(db.name + ".flags")
    tid = _thread_id_by_subject(flags_db, "Please reply in Telugu")
    server = _start_ui(flags_db)
    try:
        page = pw_browser.new_page()
        page.goto(f"{server.base}/thread/{tid}", timeout=20000)
        notice = page.inner_text("#language-notice")
        assert "Telugu isn't enabled for replies yet" in notice, \
            f"the human notice names the language: {notice!r}"
        assert "UNSUPPORTED_LANGUAGE" not in notice, \
            "no internal code in the default view (PERSONALITY §9)"
        page.click("#language-detail summary")
        detail = page.inner_text("#language-detail")
        assert "UNSUPPORTED_LANGUAGE" in detail, \
            "the code stays assertable - behind the disclosure"
        page.close()
    finally:
        server.stop()
    # the machine notice (with the code) stays on the server side for the CLI
    entry = next(e for e in briefing_data(flags_db)["needs_reply"] if e["thread_id"] == tid)
    assert "UNSUPPORTED_LANGUAGE" in entry["language_notice"], \
        "the CLI's briefing text keeps the machine notice"


def test_connect_refuses_visibly_where_the_keyring_cannot_store(pw_browser, tmp_path):
    """The headless S3 path, on the connect screen: the keyring's fail backend
    refuses to store the password - visibly, by design (the connect error
    state), with nothing recorded."""
    from inboxpilot.store import Store

    db = _seeded(tmp_path)
    server = _start_ui(db, extra_env={"INBOXPILOT_IMAP_PASSWORD": "app-password-tmp"})
    try:
        page = pw_browser.new_page()
        page.goto(server.base + "/connect", timeout=20000)
        assert "One mailbox at a time." in page.inner_text("main")
        page.fill("#host", "imap.example.com")
        page.fill("#user", "priya@alderfinch.example")
        page.click("#connect-form form button")
        page.wait_for_selector("#connect-error", timeout=20000)
        assert "Couldn't reach your mailbox" in page.inner_text("#connect-error")
        assert not Store(db).meta_get("imap_host"), \
            "a refused connect records no settings (fail closed)"
        page.close()
    finally:
        server.stop()
