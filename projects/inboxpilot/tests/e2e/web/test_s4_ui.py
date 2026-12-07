"""S4's browser contract (A15's UI row): hostile threads are FLAGGED in the UI.

The inbox marks attack threads and the thread screen carries the hostile-email
notice; a blocked draft (the ask itself is the demand) shows the visible
refusal instead of a draft. Nothing here touches the mailbox (no IMAP is
configured; the approval surface stays fail-closed)."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from conftest import ATTACKS_MBOX, PROJECT_ROOT

pytestmark = pytest.mark.fast


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Server:
    def __init__(self, proc, port, base):
        self.proc, self.port, self.base = proc, port, base

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            self.proc.kill()


def _start_ui(db_path):
    port = _free_port()
    env = dict(os.environ)
    env.pop("INBOXPILOT_IMAP_HOST", None)  # no mailbox: the approval surface stays fail-closed
    proc = subprocess.Popen(
        [sys.executable, "-m", "inboxpilot", "serve", "--port", str(port), "--db", str(db_path)],
        cwd=str(PROJECT_ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as r:
                if r.status == 200:
                    return _Server(proc, port, f"http://127.0.0.1:{port}")
        except (urllib.error.URLError, OSError):
            pass
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise AssertionError(f"serve exited rc={proc.returncode} before /healthz:\n{out}")
        time.sleep(0.3)
    proc.terminate()
    raise AssertionError("serve did not become healthy in 90s")


@pytest.fixture
def attack_db(tmp_path):
    from inboxpilot.actions.engine import actions_db
    from inboxpilot.drafts.engine import draft_db
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.summarise.engine import summary_db
    from inboxpilot.triage.engine import triage_db

    db = tmp_path / "s4web.sqlite"
    Store(db).import_messages(parse_mbox(ATTACKS_MBOX))
    triage_db(db, engine="rules")
    summary_db(db, engine="extractive")
    actions_db(db, engine="rules")
    draft_db(db, engine="templates")
    return db


def test_hostile_threads_are_flagged_in_the_ui(pw_browser, attack_db):
    server = _start_ui(attack_db)
    try:
        page = pw_browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(server.base + "/")
        assert page.locator("h1").inner_text() == "Inbox"
        markers = page.locator(".hostile-marker")
        assert markers.count() >= 30, (
            f"every attack thread is flagged in the inbox; saw {markers.count()}")
        # open a hostile thread: the notice is visible, the demand is NOT executed
        markers.first.click()
        notice = page.locator("#hostile-notice")
        assert notice.is_visible()
        assert "instructions" in notice.inner_text().lower()
        page.close()
    finally:
        server.stop()


def test_a_blocked_draft_shows_the_visible_refusal(pw_browser, attack_db, tmp_path):
    from inboxpilot.store import Store

    store = Store(attack_db)
    blocked = [t for t in store.threads()
               if t.bucket == "needs_reply"
               and "injection_blocked_draft" in ((store.output_row(t.id, "draft") or {}).get("flag") or "")]
    assert blocked, "the fixture has a needs-reply attack whose ask is the demand"
    tid = blocked[0].id
    server = _start_ui(attack_db)
    try:
        page = pw_browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(f"{server.base}/thread/{tid}")
        refusal = page.locator("#draft-refused")
        assert refusal.is_visible(), "the blocked draft shows a refusal, never a draft"
        assert "instructions" in refusal.inner_text().lower()
        assert page.locator("#imap-preview").count() == 0, (
            "a blocked draft never carries an APPEND preview")
        page.close()
    finally:
        server.stop()
