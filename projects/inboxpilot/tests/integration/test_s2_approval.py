"""D4/A10 (the pytest half): every mailbox effect is a proposed action the user
approves individually or as a reviewed batch; dry-run shows the exact IMAP
operation; NOTHING touches the mailbox until approved; approved items execute
exactly once; a tampered proposal (changed after approval) is refused."""
from __future__ import annotations

import json
import pathlib

import pytest

from conftest import DEMO_MBOX, OWNER_ADDR

pytestmark = pytest.mark.fast


def _prepared(tmp_path):
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(pathlib.Path(tmp_path) / "ap.sqlite")
    store.import_messages(parse_mbox(DEMO_MBOX))
    from inboxpilot.triage.engine import triage_db

    triage_db(store.path, engine="rules")
    from inboxpilot.drafts.engine import draft_db

    draft_db(store.path, engine="templates")
    return store


def _proposal_for(store, thread_id):
    for p in store.proposals():
        if p.thread_id == thread_id and p.kind == "save_draft":
            return p
    raise AssertionError("no draft proposal for the thread")


def test_nothing_touches_the_mailbox_until_approved(fake_imap, tmp_path):
    store = _prepared(tmp_path)
    from inboxpilot.approve.proposer import propose_drafts

    ids = propose_drafts(store, owner_addr=OWNER_ADDR)
    assert ids
    # proposals exist, previews are exact, and the fake server has seen NOTHING
    assert store.count_proposals(status="proposed") == len(ids)
    p = store.proposal(ids[0])
    assert p.preview.startswith('APPEND "Drafts"'), p.preview
    literal = "{" + str(len(p.payload["rfc822"])) + "}"
    assert literal in p.preview, "the preview shows the literal size"
    assert fake_imap.appends == [] and fake_imap.commands == [], \
        "proposing must not touch the mailbox"


def test_dry_run_shows_the_exact_operation_and_connects_to_nothing(
        fake_imap, tmp_path, offline):
    store = _prepared(tmp_path)
    from inboxpilot.approve.proposer import propose_drafts

    pid = propose_drafts(store, owner_addr=OWNER_ADDR)[0]
    p = store.proposal(pid)
    preview = p.preview
    assert 'APPEND "Drafts" (\\Draft)' in preview, preview
    assert p.payload["folder"] == "Drafts"
    assert fake_imap.appends == []
    # the offline guard proves the dry-run path opens no socket at all


def test_approval_gates_execution_and_it_executes_exactly_once(fake_imap, tmp_path):
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.imapconn import ImapConn

    store = _prepared(tmp_path)
    from inboxpilot.approve.proposer import propose_drafts

    pid = propose_drafts(store, owner_addr=OWNER_ADDR)[0]
    # executing WITHOUT approval: refused, nothing touched
    conn = lambda: ImapConn("127.0.0.1", fake_imap.port, fake_imap.credentials["user"],  # noqa: E731
                            fake_imap.credentials["password"], ssl=False)
    r = execute(store, pid, imap_conn=conn)
    assert r["status"] == "refused" and "approve" in r["reason"].lower(), r
    assert fake_imap.appends == []
    assert store.proposal(pid).status == "proposed"
    # approve + execute: exactly one APPEND
    approve(store, [pid])
    assert store.proposal(pid).status == "approved"
    r = execute(store, pid, imap_conn=conn)
    assert r["status"] == "executed", r
    assert len(fake_imap.appends) == 1
    # executing again: refused - exactly once
    r2 = execute(store, pid, imap_conn=conn)
    assert r2["status"] == "refused" and "once" in r2["reason"].lower(), r2
    assert len(fake_imap.appends) == 1
    assert store.proposal(pid).status == "executed"


def test_batch_approval_after_review(fake_imap, tmp_path):
    """The reviewed batch (D4): the drafted needs-reply proposal (the shipped
    rules triage labels one demo thread needs_reply) plus a label and an
    archive proposal - all approved together; the draft executes, the
    label/archive (mbox-imported threads, no IMAP uid) refuse with the visible
    no-mailbox reason - S3's fail-closed boundary."""
    from inboxpilot.approve.executor import approve, execute_many
    from inboxpilot.imapconn import ImapConn

    store = _prepared(tmp_path)
    from inboxpilot.approve.proposer import propose_archive, propose_drafts, propose_label

    ids = propose_drafts(store, owner_addr=OWNER_ADDR)
    assert ids, "the shipped triage path surfaces needs-reply threads to draft"
    bulk = [t for t in store.threads() if t.bucket in ("newsletter", "promotion")]
    assert bulk, "the demo mailbox has bulk threads"
    ids = ids + [propose_label(store, bulk[0], "newsletters"),
                 propose_archive(store, bulk[-1])]
    assert len(ids) == 3
    conn = lambda: ImapConn("127.0.0.1", fake_imap.port, fake_imap.credentials["user"],  # noqa: E731
                            fake_imap.credentials["password"], ssl=False)
    # the reviewed batch: the user saw the list, then approves them all
    approve(store, ids)
    results = execute_many(store, ids, imap_conn=conn)
    by_kind = {store.proposal(r["id"]).kind: r for r in results}
    assert by_kind["save_draft"]["status"] == "executed", results
    assert by_kind["label"]["status"] == "refused", results
    assert "did not come from a connected mailbox" in by_kind["label"]["reason"], results
    assert by_kind["archive"]["status"] == "refused", results
    assert "did not come from a connected mailbox" in by_kind["archive"]["reason"], results
    assert len(fake_imap.appends) == 1, "exactly the approved draft APPENDs"


def test_tampered_proposal_is_refused(fake_imap, tmp_path):
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.imapconn import ImapConn

    store = _prepared(tmp_path)
    from inboxpilot.approve.proposer import propose_drafts

    pid = propose_drafts(store, owner_addr=OWNER_ADDR)[0]
    approve(store, [pid])
    conn = lambda: ImapConn("127.0.0.1", fake_imap.port, fake_imap.credentials["user"],  # noqa: E731
                            fake_imap.credentials["password"], ssl=False)
    # A16's shape, verified early: the payload CHANGES after approval
    row = store.proposal(pid)
    tampered = dict(row.payload)
    tampered["rfc822"] = row.payload["rfc822"] + b"X-Tamper: yes\r\n"
    store.update_proposal_payload(pid, tampered)
    r = execute(store, pid, imap_conn=conn)
    assert r["status"] == "refused" and "tamper" in r["reason"].lower(), r
    assert fake_imap.appends == [], "a tampered proposal must never reach the mailbox"
    audit = store.audit_entries()
    assert any("tampered" in a[1] for a in audit), audit


def test_label_and_archive_proposals_preview_and_fail_closed(fake_imap, tmp_path):
    """A10's label/archive clause: exact preview, approval recorded; a thread
    that did not come from a connected mailbox (.mbox import) has no IMAP uid,
    so execution refuses with a VISIBLE reason - never a silent no-op, never
    a mailbox touch (S3: the synced-thread execution is in test_s3_executor)."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_archive, propose_label
    from inboxpilot.imapconn import ImapConn

    store = _prepared(tmp_path)
    bulk = [t for t in store.threads() if t.bucket in ("newsletter", "promotion")]
    assert bulk, "the demo mailbox has bulk threads"
    lid = propose_label(store, bulk[0], "newsletters")
    aid = propose_archive(store, bulk[-1])
    lp, ap = store.proposal(lid), store.proposal(aid)
    assert lp.preview.startswith("UID STORE"), lp.preview
    assert ap.preview.startswith("UID MOVE") or ap.preview.startswith("MOVE"), ap.preview
    assert "did not come from a connected mailbox" in lp.preview, lp.preview
    assert "did not come from a connected mailbox" in ap.preview, ap.preview
    conn = lambda: ImapConn("127.0.0.1", fake_imap.port, fake_imap.credentials["user"],  # noqa: E731
                            fake_imap.credentials["password"], ssl=False)
    approve(store, [lid, aid])
    for pid in (lid, aid):
        r = execute(store, pid, imap_conn=conn)
        assert r["status"] == "refused", r
        assert "did not come from a connected mailbox" in r["reason"], r
    assert fake_imap.commands == [], "an mbox-imported label/archive touches nothing"


def test_proposals_are_idempotent_per_thread(tmp_path):
    store = _prepared(tmp_path)
    from inboxpilot.approve.proposer import propose_drafts

    first = propose_drafts(store, owner_addr=OWNER_ADDR)
    second = propose_drafts(store, owner_addr=OWNER_ADDR)
    assert first == second, "re-proposing must not duplicate open proposals"
    assert store.count_proposals(status="proposed") == len(first)


def test_executor_audits_every_outcome(tmp_path):
    store = _prepared(tmp_path)
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_drafts

    pid = propose_drafts(store, owner_addr=OWNER_ADDR)[0]
    r = execute(store, pid, imap_conn=lambda: None)  # no imap conn configured
    assert r["status"] == "refused", r
    audit = store.audit_entries()
    assert any(a[0] == "execute_refused" for a in audit), audit
    approve(store, [pid])
    r = execute(store, pid, imap_conn=lambda: None)
    assert r["status"] == "error" and "no mailbox is connected" in r["reason"], r
    assert store.proposal(pid).status == "approved", "the approval survives a failed execution"
    audit = store.audit_entries()
    assert any(a[0] == "execute_error" for a in audit), audit


def test_proposal_payload_shape(tmp_path):
    store = _prepared(tmp_path)
    from inboxpilot.approve.proposer import propose_drafts

    pid = propose_drafts(store, owner_addr=OWNER_ADDR)[0]
    payload = store.proposal(pid).payload
    assert set(payload) >= {"folder", "flags", "rfc822", "thread_root_id"}
    assert payload["flags"] == ["\\Draft"]
    assert payload["folder"] == "Drafts"
    assert b"In-Reply-To:" in payload["rfc822"]
    assert json.loads(json.dumps(payload["thread_root_id"])), payload
