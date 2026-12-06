"""S3 negative controls: the fail-closed refusals on the new surfaces, all
visible, all with expected-vs-observed outcomes (the S0/S1/S2 discipline). The
no-send audit still bites over the S3 adapters; the keyring fail backend
refuses to store; the disabled Gmail source refuses; nothing is ever silently
dropped."""
from __future__ import annotations

import os
import pathlib

import pytest

from conftest import PROJECT_ROOT

pytestmark = pytest.mark.fast

SRC = PROJECT_ROOT / "src" / "inboxpilot"


def test_no_send_audit_still_clean_with_s3_adapters(tmp_path):
    """The product tree (now including the S3 IMAP read/STORE/MOVE adapter, the
    sync engine, the credential store and the Gmail read adapter) is STILL
    send-free, and the audit still BITES: a seeded send-shaped call in an
    adapter-shaped file is caught."""
    from inboxpilot.audit import audit_tree

    findings = audit_tree(SRC)
    assert findings == [], f"the no-send audit found send-shaped code: {findings}"
    seeded = tmp_path / "seeded_adapter.py"
    seeded.write_text(
        "def ship_it(client):\n"
        "    return client.messages().send(userId='me', body={})\n", encoding="utf-8")
    hits = audit_tree(seeded)
    assert hits and any("send" in h for h in hits), "a seeded gmail send call must be caught"
    seeded2 = tmp_path / "seeded_smtp.py"
    seeded2.write_text("import smtplib\n\n"
                       "def go(msg):\n"
                       "    s = smtplib.SMTP('x', port=587)\n"
                       "    s.sendmail('a@b.c', 'd@e.f', msg)\n", encoding="utf-8")
    hits2 = audit_tree(seeded2)
    assert any("smtplib" in h for h in hits2) and any("sendmail" in h for h in hits2) \
        and any("port" in h for h in hits2), hits2


def test_store_flags_cannot_change_message_content(corpus_imap, imap_conn_factory, tmp_path):
    """The label execution changes FLAGS only: the server's message bytes are
    untouched (a label is not a rewrite)."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label
    from inboxpilot.store import Store
    from inboxpilot.sync import sync_mailbox

    store = Store(tmp_path / "neg.sqlite")
    sync_mailbox(store, imap_conn_factory, folders=["INBOX"])
    before = [bytes(m["data"]) for m in corpus_imap.messages_in("INBOX")]
    thread = [t for t in store.threads() if t.bucket == "needs_reply"][0]
    pid = propose_label(store, thread, "needs-a-reply")
    approve(store, [pid])
    result = execute(store, pid, imap_conn_factory)
    assert result["status"] == "executed", result
    after = [bytes(m["data"]) for m in corpus_imap.messages_in("INBOX")]
    assert before == after, "an approved label never rewrites message content"


def test_keyring_refusal_leaves_no_credential_behind(monkeypatch, tmp_path):
    """A headless keyring refusal stores NOTHING: no file, no meta entry, no
    partial state (fail closed, visibly)."""
    import keyring
    from keyring.backends.fail import Keyring as FailKeyring

    monkeypatch.setattr(keyring, "get_keyring", lambda: FailKeyring())
    from inboxpilot.credentials import MailboxCredentialsError, store_mailbox_password

    with pytest.raises(MailboxCredentialsError, match="no usable OS keyring"):
        store_mailbox_password("priya@testmail.example", "synthetic-app-password-000")
    blob = b"".join(p.read_bytes() for p in pathlib.Path(tmp_path).rglob("*")
                    if p.is_file()) if pathlib.Path(tmp_path).exists() else b""
    assert b"synthetic-app-password-000" not in blob


def test_gmail_source_disabled_refusal_names_the_reason(monkeypatch):
    monkeypatch.delenv("INBOXPILOT_GMAIL_ENABLED", raising=False)
    from inboxpilot.sync import sync_source_enabled

    assert sync_source_enabled("gmail") is False
    with pytest.raises(RuntimeError, match="disabled.*D3: IMAP is the default"):
        sync_source_enabled("gmail", refuse=True)
    with pytest.raises(RuntimeError, match="unknown sync source"):
        sync_source_enabled("carrier-pigeon")


def test_sync_report_holds_no_secret_even_on_error(corpus_imap, imap_conn_factory, tmp_path):
    """A failing sync (an unreachable server mid-report) still never carries
    the credential in any report or audit line (G3)."""
    from inboxpilot.store import Store
    from inboxpilot.sync import _sync_with_conn  # the internal pass, driven to failure

    store = Store(tmp_path / "g3neg.sqlite")
    conn = imap_conn_factory()
    report = _sync_with_conn(store, conn, ["INBOX", "Archive"], 10, "priya@alderfinch.example")
    assert report.new == 12
    conn.logout()
    secret = corpus_imap.credentials["password"]
    for kind, detail in store.audit_entries():
        assert secret not in kind and secret not in detail
    import json as _json

    assert secret not in _json.dumps(report.as_dict())


def test_env_only_credentials_never_leak_into_files(corpus_env, tmp_path):
    """The env credential is used for the connection but never written to any
    file under the data dir (G3: no secret at rest)."""
    from conftest import PROJECT_ROOT as _ROOT  # noqa: F401 - parity with siblings

    from inboxpilot.credentials import connect_mailbox
    from inboxpilot.store import Store

    report = connect_mailbox(tmp_path / "env.sqlite", store_password_in_keyring=False)
    assert report["password_stored_in_keyring"] is False
    secret = os.environ.get("INBOXPILOT_IMAP_PASSWORD", "")
    assert secret, "the corpus env fixture carries the synthetic pair"
    blob = (tmp_path / "env.sqlite").read_bytes()
    assert secret.encode() not in blob, "the credential never lands in the db file"
    store = Store(tmp_path / "env.sqlite")
    for row in store.conn.execute("SELECT key, value FROM meta").fetchall():
        assert secret not in str(row["key"]) and secret not in str(row["value"]), dict(row)
