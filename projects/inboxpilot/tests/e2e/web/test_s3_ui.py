"""S3's browser contract (the A10 flow, S3 semantics): a label proposal that
carries the synced message's mailbox info EXECUTES the exact UID STORE from
the approval UI - exactly once - against the LOCAL fake IMAP test server; a
label proposal without mailbox info (an .mbox-imported thread) stays
fail-closed and visible, touching nothing. No send affordance anywhere."""
from __future__ import annotations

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


def _synced_label_proposal(corpus_imap, tmp_path):
    """Sync the corpus into a fresh store, triage it, and propose a label on a
    needs-reply thread through the product's own proposer (the payload carries
    the synced mailbox info: folder + uid + message_id)."""
    from inboxpilot.approve.proposer import propose_label
    from inboxpilot.imapconn import ImapConn
    from inboxpilot.store import Store
    from inboxpilot.sync import sync_mailbox

    store = Store(tmp_path / "s3web.sqlite")

    def _factory():
        return ImapConn("127.0.0.1", corpus_imap.port, corpus_imap.credentials["user"],
                        corpus_imap.credentials["password"], ssl=False)

    sync_mailbox(store, _factory, folders=["INBOX", "Archive"])
    threads = [t for t in store.threads() if t.bucket == "needs_reply"]
    assert threads, "the synced corpus must surface a needs-reply thread"
    pid = propose_label(store, threads[0], "needs-a-reply")
    payload = store.proposal(pid).payload
    assert payload["mailbox"]["uid"] > 0, payload
    return store, pid


def test_a10_label_with_synced_mailbox_executes_store_once(pw_browser, corpus_imap, tmp_path):
    store, pid = _synced_label_proposal(corpus_imap, tmp_path)
    server = _start_ui(corpus_imap, store.path)
    try:
        context = pw_browser.new_context(viewport={"width": 390, "height": 844},
                                         is_mobile=True, has_touch=True)
        page = context.new_page()
        page.goto(server.base + "/approvals")
        row = page.locator(f"#proposal-{pid}")
        preview = row.locator(".preview").inner_text(timeout=10_000)
        assert preview.startswith("UID STORE"), preview
        corpus_imap.reset_log()
        assert corpus_imap.stores == [], "viewing and previewing touch nothing"
        row.locator("button.approve-btn").click()
        # I149: the two-step confirm - approve renders the digest-bound
        # confirmation; the confirm click executes the exact STORE
        row.locator("button.confirm-btn").click()
        page.wait_for_selector(f"#proposal-{pid} .status-executed", timeout=30_000)
        # the EXACT effect: one UID STORE +FLAGS on the synced message
        assert len(corpus_imap.stores) == 1 and "+FLAGS" in corpus_imap.stores[0], \
            corpus_imap.stores
        note = row.locator(".exec-note").inner_text(timeout=10_000)
        assert note.rstrip().endswith(": OK"), note
        # exactly once: the executed row no longer offers an approve affordance,
        # and the server log still holds exactly one STORE
        page.goto(server.base + "/approvals")
        row = page.locator(f"#proposal-{pid}")
        assert row.locator("button.approve-btn").count() == 0, \
            "an executed proposal must not be re-approvable from the UI"
        assert len(corpus_imap.stores) == 1, "no second STORE ever"
        context.close()
    finally:
        server.stop()


def test_a10_label_without_mailbox_info_stays_fail_closed_visible(
        pw_browser, corpus_imap, tmp_path):
    """An .mbox-imported thread has no IMAP uid: approving its label records
    the approval, and the execution refusal is VISIBLE - nothing is touched."""
    from conftest import DEMO_MBOX
    from inboxpilot.approve.proposer import propose_label
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(tmp_path / "mboxweb.sqlite")
    store.import_messages(parse_mbox(DEMO_MBOX))
    from inboxpilot.triage.engine import triage_db

    triage_db(store.path, engine="rules")
    bulk = [t for t in store.threads() if t.bucket in ("newsletter", "promotion")]
    assert bulk, "the demo mailbox has bulk threads to label"
    pid = propose_label(store, bulk[0], "newsletters")
    assert "mailbox" not in store.proposal(pid).payload

    server = _start_ui(corpus_imap, store.path)
    try:
        context = pw_browser.new_context(viewport={"width": 390, "height": 844},
                                         is_mobile=True, has_touch=True)
        page = context.new_page()
        page.goto(server.base + "/approvals")
        row = page.locator(f"#proposal-{pid}")
        preview = row.locator(".preview").inner_text(timeout=10_000)
        assert preview.startswith("UID STORE"), preview
        assert "did not come from a connected mailbox" in preview, preview
        corpus_imap.reset_log()
        row.locator("button.approve-btn").click()
        # I149: the two-step confirm; the confirm click runs the (refused)
        # execution and the refusal is VISIBLE
        row.locator("button.confirm-btn").click()
        # the approval is recorded; the EXECUTION refusal is visible in the note
        page.wait_for_selector(f"#proposal-{pid} .status-approved", timeout=30_000)
        note = row.locator(".exec-note").inner_text(timeout=10_000)
        assert "did not come from a connected mailbox" in note, note
        assert corpus_imap.stores == [] and corpus_imap.commands == [], \
            "approving a mailbox-less label touches nothing (fail-closed, visible)"
        context.close()
    finally:
        server.stop()
