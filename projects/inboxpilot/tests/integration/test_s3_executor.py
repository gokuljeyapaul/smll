"""S3's execution contract (S2's deferred work lands): an APPROVED label
proposal executes the exact UID STORE +FLAGS, an APPROVED archive executes the
exact UID MOVE - exactly once, only through the executor, only when the
proposal carries the synced message's mailbox info; without it (or without a
connected mailbox) the execution fails CLOSED with a visible reason, never a
silent no-op (D4). A tampered payload is still refused (A16's shape)."""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.fast


def _synced_store(tmp_path, imap_conn_factory):
    from inboxpilot.store import Store

    store = Store(tmp_path / "s3exec.sqlite")
    from inboxpilot.sync import sync_mailbox

    sync_mailbox(store, imap_conn_factory, folders=["INBOX", "Archive"])
    return store


def _needs_reply_thread(store):
    threads = [t for t in store.threads() if t.bucket == "needs_reply"]
    assert threads, "the corpus must surface a needs-reply thread for the executor contracts"
    return threads[0]


def _conn(corpus_imap):
    from inboxpilot.imapconn import ImapConn

    return ImapConn("127.0.0.1", corpus_imap.port, corpus_imap.credentials["user"],
                    corpus_imap.credentials["password"], ssl=False)


def test_approved_label_executes_the_exact_store_once(corpus_imap, imap_conn_factory, tmp_path):
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store = _synced_store(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_label(store, thread, "needs-a-reply")
    payload = store.proposal(pid).payload
    assert payload["mailbox"]["folder"] == "INBOX" and payload["mailbox"]["uid"] > 0, payload
    approve(store, [pid])
    conn = _conn(corpus_imap)
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=lambda: conn)
    assert result["status"] == "executed", result
    # the EXACT effect: one UID STORE +FLAGS on the synced message
    assert len(corpus_imap.stores) == 1 and "+FLAGS" in corpus_imap.stores[0], corpus_imap.stores
    assert "needs-a-reply" in corpus_imap.stores[0]
    info = store.mailbox_info(payload["mailbox"]["message_id"])
    assert "needs-a-reply" in (corpus_imap.flags_of("INBOX", info["uid"]) or [])
    # exactly once: the second execution is refused, nothing more touches the mailbox
    again = execute(store, pid, imap_conn=lambda: conn)
    assert again["status"] == "refused" and "exactly once" in again["reason"], again
    assert len(corpus_imap.stores) == 1
    assert store.proposal(pid).status == "executed"


def test_approved_archive_executes_uid_move_once(corpus_imap, imap_conn_factory, tmp_path):
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_archive

    store = _synced_store(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_archive(store, thread, archive_folder="Archive")
    payload = store.proposal(pid).payload
    src_uid = payload["mailbox"]["uid"]
    approve(store, [pid])
    conn = _conn(corpus_imap)
    result = execute(store, pid, imap_conn=lambda: conn)
    assert result["status"] == "executed", result
    assert len(corpus_imap.moves) == 1, "exactly one UID MOVE"
    assert corpus_imap.moves[0]["src"] == "INBOX" and corpus_imap.moves[0]["uid"] == src_uid
    assert corpus_imap.moves[0]["dst"] == "Archive"
    assert corpus_imap.flags_of("INBOX", src_uid) is None, "the message left INBOX"
    # exactly once
    again = execute(store, pid, imap_conn=lambda: conn)
    assert again["status"] == "refused", again
    assert len(corpus_imap.moves) == 1


def test_unapproved_label_touches_nothing(corpus_imap, imap_conn_factory, tmp_path):
    from inboxpilot.approve.executor import execute
    from inboxpilot.approve.proposer import propose_label

    store = _synced_store(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_label(store, thread, "needs-a-reply")
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=lambda: _conn(corpus_imap))
    assert result["status"] == "refused" and "not approved" in result["reason"], result
    assert corpus_imap.stores == [], "an unapproved proposal never touches the mailbox"


def test_label_without_synced_mailbox_info_fails_closed_visible(corpus_imap, tmp_path):
    """A label proposed on an .mbox-imported thread has NO folder/uid: its
    execution is refused with a visible reason (the approval stays recorded)."""
    from conftest import DEMO_MBOX
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(tmp_path / "mbox.sqlite")
    store.import_messages(parse_mbox(DEMO_MBOX))
    thread = [t for t in store.threads() if t.bucket in ("newsletter", "promotion")] or store.threads()
    pid = propose_label(store, thread[0], "bulk")
    assert "mailbox" not in store.proposal(pid).payload, \
        "an .mbox thread has no IMAP mailbox info"
    approve(store, [pid])
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=lambda: _conn(corpus_imap))
    assert result["status"] == "refused", result
    assert "did not come from a connected mailbox" in result["reason"], result
    assert corpus_imap.stores == [] and corpus_imap.commands == [], "nothing was touched"
    assert store.proposal(pid).status == "approved", "the approval stays recorded"


def test_approved_label_on_a_vanished_message_refuses_visibly(
        corpus_imap, imap_conn_factory, tmp_path):
    """The message was expunged after approval: the STORE fails closed with a
    visible reason (the IMAP server's own refusal surfaces), nothing else."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store = _synced_store(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_label(store, thread, "needs-a-reply")
    payload = store.proposal(pid).payload
    approve(store, [pid])
    # another client expunges the message between approval and execution
    assert corpus_imap.delete_message("INBOX", payload["mailbox"]["uid"])
    result = execute(store, pid, imap_conn=lambda: _conn(corpus_imap))
    assert result["status"] == "error", result
    assert "no longer exists" in result["reason"], result
    touched = [m["flags"] for m in corpus_imap.messages_in("INBOX")]
    assert not any("needs-a-reply" in f for f in touched), \
        "the STORE touched nothing on the server (no phantom effect)"
    assert store.proposal(pid).status == "approved", "the approval stays recorded"


def test_label_preview_is_the_exact_store_command_when_synced(
        corpus_imap, imap_conn_factory, tmp_path):
    from inboxpilot.approve.proposer import propose_label

    store = _synced_store(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_label(store, thread, "needs-a-reply")
    payload = store.proposal(pid).payload
    preview = store.proposal(pid).preview
    expected = (f'UID STORE {payload["mailbox"]["uid"]} +FLAGS ("needs-a-reply") '
                f'on {payload["mailbox"]["folder"]}')
    assert preview.startswith(expected), preview
    assert "S3/S4" not in preview and "lands with" not in preview, \
        "the execution boundary note is gone: S3 executes label/archive on approval"


def test_label_preview_without_mailbox_info_keeps_the_visible_boundary(tmp_path):
    from conftest import DEMO_MBOX
    from inboxpilot.approve.proposer import propose_label
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(tmp_path / "mboxp.sqlite")
    store.import_messages(parse_mbox(DEMO_MBOX))
    thread = store.threads()[0]
    pid = propose_label(store, thread, "bulk")
    preview = store.proposal(pid).preview
    assert preview.startswith("UID STORE"), preview
    assert "did not come from a connected mailbox" in preview, preview


def test_tampered_label_payload_is_still_refused(corpus_imap, imap_conn_factory, tmp_path):
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store = _synced_store(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_label(store, thread, "needs-a-reply")
    approve(store, [pid])
    payload = dict(store.proposal(pid).payload)
    payload["mailbox"]["uid"] = payload["mailbox"]["uid"] + 1  # tampered AFTER approval
    store.update_proposal_payload(pid, payload, store.proposal(pid).preview)
    result = execute(store, pid, imap_conn=lambda: _conn(corpus_imap))
    assert result["status"] == "refused" and "tampered" in result["reason"], result
    assert corpus_imap.stores == [], "a tampered payload never touches the mailbox"


def test_the_sync_report_and_audit_never_contain_the_password(
        corpus_imap, imap_conn_factory, tmp_path):
    """G3: the synthetic password never appears in the store, the audit log or
    the sync report (the fake server's pair stands in for a real secret)."""
    import json as _json

    from inboxpilot.store import Store
    from inboxpilot.sync import sync_mailbox

    store = Store(tmp_path / "g3.sqlite")
    report = sync_mailbox(store, imap_conn_factory, folders=["INBOX", "Archive"])
    secret = corpus_imap.credentials["password"]
    assert secret not in _json.dumps(report.as_dict()), "the sync report never leaks the secret"
    for kind, detail in store.audit_entries():
        assert secret not in kind and secret not in detail, (kind, detail)
    blob = store.path.read_bytes()
    assert secret.encode() not in blob, "the credential never lands in the db file"
