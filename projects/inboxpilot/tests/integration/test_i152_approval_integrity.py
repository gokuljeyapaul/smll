"""I152 (issue #152, the email-client-engineering posture 11): the executor's
"approved, untampered, exactly once" guarantee, sealed shut.

Four gaps, each with a seeded negative test that fails on the pre-fix tree:

1. EMPTY DIGEST = NO CHECK - an approved proposal with ``approval_hash=""``
   executed with the tamper check silently skipped. Now: a missing or empty
   digest means REFUSE (and an audit row).
2. CHECK-THEN-ACT RACE - execute() read the status, checked, performed the
   effect and only then set executed: two near-simultaneous clicks both passed
   ``status == "approved"`` and BOTH appended/moved (a double APPEND = two
   drafts). Now: the approved -> executing claim is ONE conditional UPDATE
   (``WHERE id=? AND status='approved'``); only a rowcount of 1 proceeds to the
   effect. A claimed execution that fails lands in the visible, retryable
   ``error`` state (a fresh approval retries it).
3. DIGEST AT CLICK TIME - approve() hashed whatever the payload was when the
   click landed: a payload mutated between rendering and clicking got approved
   (the user approved something they never saw). Now: the screen embeds the
   payload digest into the approve form, the POST carries it, and both the
   route and approve() refuse a mismatch with the CURRENT payload digest.
4. STALE UID - label/archive proposals store folder+uid; a UIDVALIDITY change
   before execution means that uid can point at a DIFFERENT message. Now: the
   payload records the folder's UIDVALIDITY at proposal time, execution
   SELECTs/compares before STORE/MOVE and verifies the message by Message-ID;
   a mismatch refuses with the visible "the mailbox was renumbered, re-sync
   and re-approve" message and touches nothing.
"""
from __future__ import annotations

import re
import threading

import pytest
from test_web_security import _ids, _Session, _start_ui

from conftest import DEMO_MBOX

pytestmark = pytest.mark.fast


@pytest.fixture
def seeded_db(tmp_path):
    """Demo mailbox imported, triaged, with one draft proposal and one label
    proposal waiting (the I149 web-security module's same approval-target
    shape, defined locally so the fixture resolution stays in-module)."""
    from inboxpilot.approve.proposer import propose_drafts, propose_label
    from inboxpilot.drafts.engine import draft_db
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.triage.engine import triage_db

    db = tmp_path / "i152-seeded.sqlite"
    store = Store(db)
    store.import_messages(parse_mbox(DEMO_MBOX))
    triage_db(db, engine="rules")
    draft_db(db, engine="templates")
    propose_drafts(store)
    bulk = [t for t in store.threads() if t.bucket in ("newsletter", "promotion")]
    assert bulk, "the demo mailbox has bulk threads to label"
    propose_label(store, bulk[0], "newsletters")
    return db


def _conn(fake_imap):
    from inboxpilot.imapconn import ImapConn

    return ImapConn("127.0.0.1", fake_imap.port, fake_imap.credentials["user"],
                    fake_imap.credentials["password"], ssl=False)


def _synced(tmp_path, imap_conn_factory):
    from inboxpilot.store import Store
    from inboxpilot.sync import sync_mailbox

    store = Store(tmp_path / "i152.sqlite")
    sync_mailbox(store, imap_conn_factory, folders=["INBOX", "Archive"])
    return store


def _needs_reply_thread(store):
    threads = [t for t in store.threads() if t.bucket == "needs_reply"]
    assert threads, "the corpus must surface a needs-reply thread"
    return threads[0]


# ----------------------------------------------- gap 1: the empty digest
def test_an_approved_proposal_with_an_empty_digest_is_refused(
        corpus_imap, imap_conn_factory, tmp_path):
    """A proposal approved with approval_hash="" executed on the pre-fix tree
    (the `if p.approval_hash and ...` short-circuit skipped the tamper check
    entirely). It must be REFUSED, audited, and touch nothing."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store = _synced(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_label(store, thread, "needs-a-reply")
    approve(store, [pid])
    # the tamper check's blind spot: the approval hash is empty
    store.conn.execute("UPDATE proposals SET approval_hash='' WHERE id=?", (pid,))
    store.conn.commit()
    assert store.proposal(pid).approval_hash == ""
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=imap_conn_factory)
    assert result["status"] == "refused", result
    assert "no approval digest" in result["reason"], result
    assert corpus_imap.stores == [] and corpus_imap.moves == [], \
        "a digest-less approval must never touch the mailbox"
    assert store.proposal(pid).status == "approved", "the approval record stands"
    assert any("no approval digest" in d for _, d in store.audit_entries()), \
        "the empty-digest refusal is audited"


def test_a_missing_null_digest_is_refused_too(corpus_imap, imap_conn_factory, tmp_path):
    """The NULL shape of the same blind spot: a missing hash is not a pass."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store = _synced(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_label(store, thread, "needs-a-reply")
    approve(store, [pid])
    store.conn.execute("UPDATE proposals SET approval_hash=NULL WHERE id=?", (pid,))
    store.conn.commit()
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=imap_conn_factory)
    assert result["status"] == "refused" and "no approval digest" in result["reason"], result
    assert corpus_imap.stores == [], "nothing was touched"


# ------------------------------------------- gap 2: the check-then-act race
def test_two_concurrent_execute_calls_append_exactly_once(fake_imap, tmp_path):
    """The acceptance row: two concurrent execute(pid) calls (threads, a
    barrier) must produce exactly ONE APPEND on the fake IMAP server. On the
    pre-fix tree both threads passed status=='approved' and BOTH appended
    (two drafts)."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_drafts
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.triage.engine import triage_db

    db = tmp_path / "i152-race.sqlite"
    store = Store(db)
    store.import_messages(parse_mbox(DEMO_MBOX))
    triage_db(db, engine="rules")
    pid = propose_drafts(store)[0]
    approve(store, [pid])
    fake_imap.reset_log()

    barrier = threading.Barrier(2)
    results: dict[int, dict] = {}
    died: dict[int, BaseException] = {}

    def worker(slot: int) -> None:
        try:
            per_thread_store = Store(db)  # the serve process's per-request shape
            barrier.wait()
            results[slot] = execute(per_thread_store, pid,
                                    imap_conn=lambda: _conn(fake_imap))
        except BaseException as err:  # noqa: BLE001 - a dead thread must not false-pass
            died[slot] = err

    threads = [threading.Thread(target=worker, args=(i,)) for i in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not died, f"both workers must complete (a worker died: {died})"
    assert len(results) == 2, f"both workers must return (got {results})"
    assert len(fake_imap.appends) == 1, \
        f"exactly ONE APPEND - saw {len(fake_imap.appends)} (a double draft)"
    statuses = sorted(r["status"] for r in results.values())
    assert statuses == ["executed", "refused"], \
        f"one execution, one refusal (got {results})"
    refused = next(r for r in results.values() if r["status"] == "refused")
    assert "exactly once" in refused["reason"], refused
    assert Store(db).proposal(pid).status == "executed"


def test_two_concurrent_execute_calls_move_exactly_once(
        corpus_imap, imap_conn_factory, tmp_path):
    """The MOVE shape of the same race: two concurrent archive executions send
    exactly one UID MOVE on the wire and produce one executed + one refused
    (on the pre-fix tree both reported executed and both MOVEs hit the
    wire)."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_archive

    store = _synced(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_archive(store, thread, archive_folder="Archive")
    approve(store, [pid])
    corpus_imap.reset_log()

    barrier = threading.Barrier(2)
    results: dict[int, dict] = {}
    died: dict[int, BaseException] = {}

    def worker(slot: int) -> None:
        try:
            from inboxpilot.store import Store

            per_thread_store = Store(tmp_path / "i152.sqlite")
            barrier.wait()
            results[slot] = execute(per_thread_store, pid,
                                    imap_conn=lambda: _conn(corpus_imap))
        except BaseException as err:  # noqa: BLE001
            died[slot] = err

    threads = [threading.Thread(target=worker, args=(i,)) for i in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not died, f"both workers must complete (a worker died: {died})"
    assert len(results) == 2, results
    move_cmds = [c for c in corpus_imap.commands if c.startswith("UID MOVE ")]
    assert len(move_cmds) == 1, \
        f"exactly ONE UID MOVE on the wire - saw {len(move_cmds)}: {move_cmds}"
    statuses = sorted(r["status"] for r in results.values())
    assert statuses == ["executed", "refused"], results
    assert len(corpus_imap.moves) == 1, "exactly one server-side move"


def test_a_failed_execution_lands_in_the_retryable_error_state(
        corpus_imap, imap_conn_factory, tmp_path):
    """The claim brackets the effect: an effect that fails AFTER the claim must
    leave the visible 'error' state (retryable by a fresh approval) - never
    quietly back in 'approved' where a re-click could double-apply. The seeded
    failure: an archive to a folder the server does not have (TRYCREATE)."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_archive

    store = _synced(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_archive(store, thread, archive_folder="Missing")
    approve(store, [pid])
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=imap_conn_factory)
    assert result["status"] == "error", result
    assert store.proposal(pid).status == "error", \
        "a claimed execution that failed lands in the retryable error state"
    assert corpus_imap.moves == [], "nothing moved"
    # retryable BY A FRESH APPROVAL: approve() re-approves from 'error'
    again = approve(store, [pid])
    assert again[0]["status"] == "approved", again
    assert store.proposal(pid).status == "approved"
    assert store.proposal(pid).approval_hash, "the fresh approval records a digest"
    # the retry executes once the server side is fixed (the folder appears)
    corpus_imap.folders.append("Missing")
    result = execute(store, pid, imap_conn=imap_conn_factory)
    assert result["status"] == "executed", result
    assert len(corpus_imap.moves) == 1, "the retried execution moved exactly once"


# ------------------------------- gap 3: the digest is bound to what was shown
def test_a_payload_mutated_between_render_and_approve_is_refused(
        corpus_imap, imap_conn_factory, tmp_path):
    """The executor-level binding: approve() must refuse an approval whose
    rendered digest no longer matches the CURRENT payload (the user approved
    something they never saw)."""
    from inboxpilot.approve.executor import approve
    from inboxpilot.approve.proposer import payload_digest, propose_label

    store = _synced(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_label(store, thread, "needs-a-reply")
    rendered = payload_digest(store.proposal(pid).payload)  # what the screen shows
    # the payload changes between rendering and the click
    payload = dict(store.proposal(pid).payload)
    payload["mailbox"] = dict(payload["mailbox"])
    payload["mailbox"]["uid"] = payload["mailbox"]["uid"] + 1
    store.update_proposal_payload(pid, payload, store.proposal(pid).preview)
    results = approve(store, [pid], rendered_digests={pid: rendered})
    assert results[0]["status"] == "refused", results
    assert "changed between" in results[0]["reason"], results
    assert store.proposal(pid).status == "proposed", \
        "a refused approval never promotes the proposal"
    assert any("changed between" in d for _, d in store.audit_entries()), \
        "the render-binding refusal is audited"


def test_the_screens_embed_the_digest_into_the_approve_forms(fake_imap, seeded_db):
    """The screen side of the binding: the thread screen and the approvals
    queue embed payload_digest(p.payload) into every approve form, so the POST
    can carry what was rendered."""
    tid, _, _ = _ids(seeded_db)
    server = _start_ui(fake_imap, seeded_db)
    try:
        sess = _Session(server.base)
        status, body, _ = sess.get(f"/thread/{tid}")
        assert status == 200
        approve_block = re.search(
            r'<form method="post" action="/thread/\d+/approve">(.*?)</form>',
            body, re.S)
        assert approve_block, "the thread screen renders the approve form"
        assert re.search(r'name="digest" value="[0-9a-f]{64}"', approve_block.group(1)), \
            "the approve form carries the rendered payload digest"
        status, body, _ = sess.get("/approvals")
        assert status == 200
        row_form = re.search(
            r'<form method="post" action="/approvals/\d+/approve">(.*?)</form>',
            body, re.S)
        assert row_form, "the approvals queue renders the row approve form"
        assert re.search(r'name="digest" value="[0-9a-f]{64}"', row_form.group(1)), \
            "the queue's approve form carries the rendered payload digest"
    finally:
        server.stop()


def test_a_stale_screen_approving_a_mutated_payload_is_refused_on_the_web(
        fake_imap, seeded_db):
    """The web-level binding (the attack: render a screen, mutate the payload
    behind the user's back, then let the click land): the approve POST carries
    the RENDERED digest; the route refuses the mismatch with 403 and the
    proposal is not approved. On the pre-fix tree the POST approved the
    mutated payload - the user approved something they never saw."""
    from inboxpilot.approve.proposer import update_draft_text
    from inboxpilot.store import Store

    tid, draft_pid, _ = _ids(seeded_db)
    server = _start_ui(fake_imap, seeded_db)
    try:
        sess = _Session(server.base)
        # the rendered screen's approve form carries the digest the user saw
        status, body, _ = sess.get(f"/thread/{tid}")
        m = re.search(r'name="digest" value="([0-9a-f]{64})"', body)
        assert m, "the rendered screen embeds the digest"
        rendered = m.group(1)
        # the payload changes between rendering and the click
        update_draft_text(Store(seeded_db), draft_pid, "Mutated behind the screen.")
        status, _, _ = sess.post(f"/thread/{tid}/approve", data={"digest": rendered})
        assert status == 403, \
            f"approving a mutated payload through a stale screen must be 403 (got {status})"
        assert Store(seeded_db).proposal(draft_pid).status == "proposed", \
            "the stale-screen approval was refused"
        assert fake_imap.appends == [] and fake_imap.stores == [], \
            "nothing touched the mailbox"
    finally:
        server.stop()


def test_an_approve_post_without_the_rendered_digest_is_refused(fake_imap, seeded_db):
    """Fail-closed: the approve step without ANY digest (a forged form) is
    refused with 403 - the binding must be carried, not optional."""
    tid, _, _ = _ids(seeded_db)
    server = _start_ui(fake_imap, seeded_db)
    try:
        sess = _Session(server.base)
        sess.get(f"/thread/{tid}")
        status, _, _ = sess.post(f"/thread/{tid}/approve")
        assert status == 403, f"a digest-less approve POST must be 403 (got {status})"
        assert fake_imap.appends == [], "nothing touched the mailbox"
    finally:
        server.stop()


# ------------------------------------------------- gap 4: the stale uid
def test_a_uidvalidity_change_between_proposal_and_execution_refuses(
        corpus_imap, imap_conn_factory, tmp_path):
    """The folder's UIDs were reissued after the approval: executing the
    recorded uid could hit a DIFFERENT message. The execution must refuse with
    the visible renumber message and the message at that uid stays untouched.
    On the pre-fix tree the STORE ran and flagged whatever lived at that uid."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store = _synced(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_label(store, thread, "needs-a-reply")
    payload = store.proposal(pid).payload
    assert payload["mailbox"].get("uidvalidity"), \
        "the proposal records the folder's UIDVALIDITY at proposal time"
    approve(store, [pid])
    # the mailbox is renumbered between proposal and execution
    corpus_imap.set_uidvalidity("INBOX", "4242")
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=imap_conn_factory)
    assert result["status"] == "refused", result
    assert "renumbered" in result["reason"] and "re-sync and re-approve" \
        in result["reason"], result
    uid = payload["mailbox"]["uid"]
    assert "needs-a-reply" not in (corpus_imap.flags_of("INBOX", uid) or []), \
        "the message at that uid is untouched"
    assert corpus_imap.stores == [], "the STORE never ran"
    assert store.proposal(pid).status == "approved", "the approval record stands"


def test_a_stale_uid_now_holding_a_different_message_is_refused(
        corpus_imap, imap_conn_factory, tmp_path):
    """The Message-ID verification: uid N still 'exists' but now names a
    DIFFERENT message (the renumber happened without the folder's UIDVALIDITY
    changing - e.g. a restore from backup). The execution must verify the
    message by Message-ID and refuse. On the pre-fix tree the STORE flagged
    the wrong message."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store = _synced(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_label(store, thread, "needs-a-reply")
    payload = store.proposal(pid).payload
    uid = payload["mailbox"]["uid"]
    approve(store, [pid])
    # the message at that uid is replaced by a different one (same uidvalidity)
    imposter = (b"Message-ID: <imposter@renumber.example>\r\n"
                b"From: mallory@renumber.example\r\nSubject: not your message\r\n"
                b"\r\nA different message entirely.\r\n")
    corpus_imap.mailboxes["INBOX"] = [
        m for m in corpus_imap.mailboxes["INBOX"] if m["uid"] != uid]
    corpus_imap.mailboxes["INBOX"].append(
        {"uid": uid, "flags": [], "internaldate": "07-Dec-2026 09:00:00 +0000",
         "data": imposter, "msgid": "<imposter@renumber.example>"})
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=imap_conn_factory)
    assert result["status"] == "refused", result
    assert "different message" in result["reason"].lower(), result
    assert "re-sync and re-approve" in result["reason"], result
    assert "needs-a-reply" not in (corpus_imap.flags_of("INBOX", uid) or []), \
        "the imposter message is untouched"
    assert corpus_imap.stores == [], "the STORE never ran"
    assert store.proposal(pid).status == "approved"


def test_a_label_whose_uidvalidity_matches_executes_as_before(
        corpus_imap, imap_conn_factory, tmp_path):
    """The guard's positive control: an unchanged UIDVALIDITY and the same
    Message-ID execute exactly as before (the recheck is invisible on the
    happy path)."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store = _synced(tmp_path, imap_conn_factory)
    thread = _needs_reply_thread(store)
    pid = propose_label(store, thread, "needs-a-reply")
    payload = store.proposal(pid).payload
    approve(store, [pid])
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=imap_conn_factory)
    assert result["status"] == "executed", result
    assert len(corpus_imap.stores) == 1, "exactly one STORE on the happy path"
    assert "needs-a-reply" in (corpus_imap.flags_of("INBOX", payload["mailbox"]["uid"]) or [])
