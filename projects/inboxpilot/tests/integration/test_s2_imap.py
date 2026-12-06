"""A11: approved drafts are saved to the Drafts folder via IMAP APPEND against
the LOCAL fake IMAP test server (real stdlib imaplib client, recorded sanitized
contract fixtures - D3's default path, no real credentials per G3), with correct
threading headers; the exchange matches the committed sanitized contract."""
from __future__ import annotations

import email
import email.utils
import imaplib
import json
import pathlib

import pytest

from conftest import DEMO_MBOX, IMAP_CONTRACTS, OWNER_ADDR, PROJECT_ROOT

pytestmark = pytest.mark.fast


def _prepared_store(tmp_path):
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(pathlib.Path(tmp_path) / "a11.sqlite")
    store.import_messages(parse_mbox(DEMO_MBOX))
    from inboxpilot.triage.engine import triage_db

    triage_db(store.path, engine="rules")
    from inboxpilot.drafts.engine import draft_db

    draft_db(store.path, engine="templates")
    return store


def _draft_proposal(store):
    from inboxpilot.approve.proposer import propose_drafts

    return propose_drafts(store, owner_addr=OWNER_ADDR)


def test_append_draft_lands_in_the_drafts_folder(fake_imap, tmp_path):
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.imapconn import ImapConn

    store = _prepared_store(tmp_path)
    ids = _draft_proposal(store)
    assert ids, "the needs-reply threads must yield draft proposals"
    pid = ids[0]
    approve(store, [pid])
    conn = ImapConn("127.0.0.1", fake_imap.port, fake_imap.credentials["user"],
                    fake_imap.credentials["password"], ssl=False)
    result = execute(store, pid, imap_conn=lambda: conn)
    assert result["status"] == "executed", result
    assert len(fake_imap.drafts()) == 1, "exactly one APPEND reached the server"
    stored = fake_imap.drafts()[0]
    assert "\\Draft" in stored["flags"], stored
    assert stored.get("folder", "Drafts") == "Drafts", stored
    # found it in the Drafts folder via the REAL client: SELECT + SEARCH + FETCH
    client = imaplib.IMAP4("127.0.0.1", fake_imap.port)
    client.login(fake_imap.credentials["user"], fake_imap.credentials["password"])
    typ, data = client.select("Drafts")
    assert typ == "OK", data
    typ, data = client.search(None, "ALL")
    assert typ == "OK" and data[0].split() == [b"1"], data
    typ, data = client.fetch(b"1", "(RFC822)")
    assert typ == "OK", data
    raw = b"".join(part[1] for part in data if isinstance(part, tuple))
    msg = email.message_from_bytes(raw)
    assert msg["X-Inboxpilot-Status"] == "draft-saved-never-sent", msg.items()
    client.logout()


def test_appended_draft_has_correct_threading_headers(fake_imap, tmp_path):
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.imapconn import ImapConn

    store = _prepared_store(tmp_path)
    pid = _draft_proposal(store)[0]
    approve(store, [pid])
    conn = ImapConn("127.0.0.1", fake_imap.port, fake_imap.credentials["user"],
                    fake_imap.credentials["password"], ssl=False)
    result = execute(store, pid, imap_conn=lambda: conn)
    assert result["status"] == "executed", result
    raw = fake_imap.drafts()[0]["data"]
    msg = email.message_from_bytes(raw)
    th = store.threads()
    drafted = [t for t in th if t.bucket == "needs_reply"][0]
    last = store.thread_messages(drafted.id)[-1]
    assert msg["In-Reply-To"] == last.message_id, (msg["In-Reply-To"], last.message_id)
    refs = (msg["References"] or "").split()
    assert last.message_id in refs, refs
    assert all(r in refs for r in (last.refs or [])), refs
    assert msg["To"], "the draft is addressed to the thread's sender"
    assert msg["Message-ID"], "the draft carries its own Message-ID"
    assert msg["Subject"].lower().startswith("re:"), msg["Subject"]


def test_exchange_matches_the_committed_sanitized_contract(fake_imap, tmp_path):
    """The adapter's IMAP exchange is exactly the recorded, sanitized contract
    (tags normalized away): LOGIN -> APPEND into Drafts -> LOGOUT, nothing else."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.imapconn import ImapConn

    store = _prepared_store(tmp_path)
    pid = _draft_proposal(store)[0]
    approve(store, [pid])
    conn = ImapConn("127.0.0.1", fake_imap.port, fake_imap.credentials["user"],
                    fake_imap.credentials["password"], ssl=False)
    result = execute(store, pid, imap_conn=lambda: conn)
    assert result["status"] == "executed", result
    contract = json.loads((IMAP_CONTRACTS / "drafts_append_session.json")
                          .read_text(encoding="utf-8"))
    verbs = [" ".join(c.split(" ")[:1]) for c in fake_imap.commands]
    normalized = [c.split(" ")[0].upper() for c in fake_imap.commands]
    assert normalized == contract["expected_command_verbs"], (normalized, verbs)
    assert contract["drafts_folder"] == "Drafts"
    assert "smtplib" not in contract["client_library"], contract
    assert "imaplib" in contract["client_library"], contract
    # the contract record's credential line is the SYNTHETIC pair only
    assert contract["credentials_note"].endswith("synthetic"), contract["credentials_note"]


def test_imap_settings_from_env_fail_closed_without_config(monkeypatch):
    from inboxpilot.config import imap_settings
    from inboxpilot.imapconn import ImapConn

    for var in ("INBOXPILOT_IMAP_HOST", "INBOXPILOT_IMAP_PORT", "INBOXPILOT_IMAP_USER",
                "INBOXPILOT_IMAP_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(RuntimeError, match="INBOXPILOT_IMAP_HOST"):
        imap_settings()
    with pytest.raises(RuntimeError, match="no mailbox is connected"):
        ImapConn.from_env()
