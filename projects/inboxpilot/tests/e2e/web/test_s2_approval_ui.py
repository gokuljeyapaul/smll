"""A10 (web): the approval UI in real Chromium against the LOCAL fake IMAP test
server. A draft and a label proposal show an exact preview; nothing touches the
mailbox until approved (the fake server's command log is the negative control);
an approved draft executes exactly once and lands in the Drafts folder; there
is no send button anywhere."""
from __future__ import annotations

import email
import imaplib
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from conftest import DEMO_MBOX, PROJECT_ROOT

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


def _start_ui(fake_imap, db_path):
    port = _free_port()
    env = dict(os.environ)
    env.update({"INBOXPILOT_IMAP_HOST": "127.0.0.1", "INBOXPILOT_IMAP_PORT": str(fake_imap.port),
                "INBOXPILOT_IMAP_USER": fake_imap.credentials["user"],
                "INBOXPILOT_IMAP_PASSWORD": fake_imap.credentials["password"],
                "INBOXPILOT_IMAP_SSL": "0"})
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
def ui_env(fake_imap, tmp_path, cli):
    db = tmp_path / "ui.sqlite"
    assert cli(["import", str(DEMO_MBOX), "--db", str(db)]).returncode == 0
    assert cli(["triage", "--db", str(db)]).returncode == 0
    server = _start_ui(fake_imap, db)
    yield fake_imap, server, db
    server.stop()


def test_a10_approve_draft_flow_touches_nothing_until_approved(pw_browser, ui_env):
    fake_imap, server, db = ui_env
    context = pw_browser.new_context(viewport={"width": 390, "height": 844},
                                     is_mobile=True, has_touch=True)
    page = context.new_page()
    page.goto(server.base + "/")
    # the inbox groups needs-reply threads first
    assert page.locator("#needs-reply-list a.thread-link").count() >= 1
    page.locator("#needs-reply-list a.thread-link").first.click()
    # the view proposes nothing (I149: GET never writes) - the explicit POST does
    assert page.locator("#draft-text").count() == 0, \
        "opening a thread must not write a proposal (the side-effect-free view)"
    page.click("#propose-draft")
    page.wait_for_selector("#draft-box", timeout=20_000)

    # no send affordance anywhere on the thread screen
    buttons = page.locator("button").all_inner_texts()
    assert not [b for b in buttons if "send" in b.lower()], buttons

    # the exact IMAP preview is shown BEFORE any approval
    preview = page.locator("#imap-preview").inner_text()
    assert preview.startswith('APPEND "Drafts"'), preview
    assert fake_imap.appends == [] and fake_imap.commands == [], \
        "nothing has touched the mailbox yet (the fake server log is the control)"

    # edit the proposed draft (the S2 observable result), then approve
    page.fill("#draft-text", "Hi there,\n\nEdited in the browser before approving.\n\nPriya")
    page.click("#save-draft-edit")
    page.wait_for_selector("#imap-preview:has-text('Edited in the browser')")
    page.click("#approve-draft")
    # I149: approve and execute are two steps - the confirmation renders the
    # exact effect and its payload digest, and only the execute POST runs it
    page.wait_for_selector("#confirm-execute")
    assert page.locator("#confirm-digest").inner_text().strip(), \
        "the confirmation shows the payload digest it will check"
    assert fake_imap.appends == [], "the approve step alone touches nothing"
    page.click("#confirm-execute")
    page.wait_for_selector("#draft-status-approved", timeout=30_000)
    assert len(fake_imap.appends) == 1, "exactly one APPEND after approval"

    # found it in the Drafts folder via the REAL IMAP client
    client = imaplib.IMAP4("127.0.0.1", fake_imap.port)
    client.login(fake_imap.credentials["user"], fake_imap.credentials["password"])
    assert client.select("Drafts")[0] == "OK"
    typ, data = client.search(None, "ALL")
    assert typ == "OK" and data[0].split() == [b"1"], data
    typ, data = client.fetch(b"1", "(RFC822)")
    raw = b"".join(part[1] for part in data if isinstance(part, tuple))
    msg = email.message_from_bytes(raw)
    body = msg.get_payload(decode=True) or raw
    assert b"Edited in the browser" in (body if isinstance(body, bytes) else body.encode()), raw[:400]
    assert msg["In-Reply-To"], "threading headers survive the browser flow"
    client.logout()

    # approved items execute ONCE: the second approval click is refused
    page.click("#approve-draft")
    page.wait_for_selector("#draft-status-refused", timeout=30_000)
    assert len(fake_imap.appends) == 1, "no second APPEND ever"
    context.close()


def test_a10_label_proposal_shows_exact_preview_and_gates(pw_browser, ui_env, monkeypatch):
    fake_imap, server, db = ui_env
    # seed a label proposal (S4's rules proposer lands later; the UI surface is
    # what A10 exercises here) through the product's own proposer API
    monkeypatch.setenv("INBOXPILOT_DATA_DIR", str(db.parent))
    from inboxpilot.approve.proposer import propose_label
    from inboxpilot.store import Store

    store = Store(db)
    bulk = [t for t in store.threads() if t.bucket in ("newsletter", "promotion")]
    assert bulk, "the demo mailbox has bulk threads to label/archive"
    pid = propose_label(store, bulk[0], "newsletters")
    assert pid > 0

    context = pw_browser.new_context(viewport={"width": 390, "height": 844},
                                     is_mobile=True, has_touch=True)
    page = context.new_page()
    page.goto(server.base + "/approvals")
    row = page.locator(f"#proposal-{pid}")
    preview = row.locator(".preview").inner_text(timeout=10_000)
    assert preview.startswith("UID STORE"), preview
    assert "did not come from a connected mailbox" in preview, \
        "the label's execution boundary is visible, not silent"
    assert fake_imap.commands == [], "viewing and previewing touch nothing"
    row.locator("button.approve-btn").click()
    # I149: the two-step confirm - approve renders the digest-bound
    # confirmation; the confirm click executes it
    row.locator("button.confirm-btn").click()
    page.wait_for_selector(f"#proposal-{pid} .status-approved", timeout=10_000)
    note = row.locator(".exec-note").inner_text(timeout=10_000)
    assert "did not come from a connected mailbox" in note, note
    assert fake_imap.commands == [] and fake_imap.appends == [], \
        "approving an mbox-imported label touches nothing (fail-closed, visible)"
    context.close()
