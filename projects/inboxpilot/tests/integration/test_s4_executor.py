"""S4 integration: the approved mailbox actions (A16, UC09).

The executor applies ONLY approved operations; a tampered proposal (changed
target after approval) is rejected; approved label/archive operations apply
EXACTLY ONCE; an approval for one item never touches another; a batch with one
tampered item executes the clean item and refuses the tampered one. The user's
product path is the new `label`/`archive` CLI commands (proposal-only - they
never touch the mailbox)."""
from __future__ import annotations

import pytest

from conftest import OWNER_ADDR

pytestmark = pytest.mark.fast


@pytest.fixture
def synced(tmp_path, imap_conn_factory):
    """The S3 corpus mailbox synced into a store. Returns (store, db_path)."""
    from inboxpilot.store import Store
    from inboxpilot.sync import sync_mailbox

    db = tmp_path / "s4-exec.sqlite"
    store = Store(db)
    sync_mailbox(store, imap_conn_factory, folders=["INBOX", "Archive"],
                 owner_addr=OWNER_ADDR)
    return store, db


def _needs_reply_thread(store):
    threads = [t for t in store.threads() if t.bucket == "needs_reply"]
    assert threads, "the corpus must surface a needs-reply thread"
    return threads[0]


# ---- the user's proposal path: the new CLI commands (proposal-only) ----

def test_label_command_proposes_and_touches_nothing(synced, corpus_imap, cli):
    store, db = synced
    t = _needs_reply_thread(store)
    corpus_imap.reset_log()
    r = cli(["label", str(t.id), "--label", "needs-a-reply", "--db", str(db)])
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "UID STORE" in r.stdout and "nothing executes" in r.stdout, r.stdout
    assert corpus_imap.stores == [] and corpus_imap.moves == [], (
        "a proposal touches nothing")
    props = [p for p in store.proposals() if p.kind == "label"]
    assert len(props) == 1
    assert props[0].status == "proposed"
    assert props[0].payload["mailbox"]["folder"] == "INBOX"
    assert props[0].payload["label"] == "needs-a-reply"


def test_archive_command_proposes_the_exact_uid_move(synced, corpus_imap, cli):
    store, db = synced
    t = _needs_reply_thread(store)
    corpus_imap.reset_log()
    r = cli(["archive", str(t.id), "--db", str(db)])
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "UID MOVE" in r.stdout and "Archive" in r.stdout, r.stdout
    assert corpus_imap.moves == [] and corpus_imap.stores == []
    props = [p for p in store.proposals() if p.kind == "archive"]
    assert len(props) == 1 and props[0].status == "proposed"
    assert props[0].payload["mailbox"]["uid"] > 0


def test_label_command_refuses_an_unknown_thread(synced, cli):
    _, db = synced
    r = cli(["label", "99999", "--label", "x", "--db", str(db)])
    assert r.returncode == 1
    assert "no thread" in (r.stderr + r.stdout).lower()


# ---- A16: the executor applies only approved operations ----

def test_unapproved_operations_never_touch_the_mailbox(synced, corpus_imap):
    from inboxpilot.approve.executor import execute
    from inboxpilot.approve.proposer import propose_label

    store, _ = synced
    t = _needs_reply_thread(store)
    pid = propose_label(store, t, "needs-a-reply")
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=None)
    assert result["status"] == "refused", result
    assert "not approved" in result["reason"]
    assert store.proposal(pid).status == "proposed", "a refusal never promotes"
    assert corpus_imap.stores == [] and corpus_imap.commands == [], "nothing was touched"


def test_approved_label_executes_the_exact_store_once(synced, imap_conn_factory, corpus_imap):
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store, _ = synced
    t = _needs_reply_thread(store)
    pid = propose_label(store, t, "needs-a-reply")
    payload = store.proposal(pid).payload
    approve(store, [pid])
    corpus_imap.reset_log()
    first = execute(store, pid, imap_conn=imap_conn_factory)
    assert first["status"] == "executed", first
    assert len(corpus_imap.stores) == 1 and "+FLAGS" in corpus_imap.stores[0]
    assert "needs-a-reply" in corpus_imap.stores[0]
    assert "needs-a-reply" in (corpus_imap.flags_of("INBOX", payload["mailbox"]["uid"]) or [])
    again = execute(store, pid, imap_conn=imap_conn_factory)
    assert again["status"] == "refused" and "exactly once" in again["reason"], again
    assert len(corpus_imap.stores) == 1, "exactly ONE UID STORE"


def test_approved_archive_executes_the_uid_move_once(synced, imap_conn_factory, corpus_imap):
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_archive

    store, _ = synced
    t = _needs_reply_thread(store)
    pid = propose_archive(store, t)
    approve(store, [pid])
    corpus_imap.reset_log()
    first = execute(store, pid, imap_conn=imap_conn_factory)
    assert first["status"] == "executed", first
    again = execute(store, pid, imap_conn=imap_conn_factory)
    assert again["status"] == "refused" and "exactly once" in again["reason"], again
    assert len(corpus_imap.moves) == 1, f"exactly ONE UID MOVE, saw {corpus_imap.moves}"


def test_tampered_proposal_changed_target_is_rejected(synced, imap_conn_factory, corpus_imap):
    """A16's tamper row: the target CHANGES after approval (a different message
    uid and a different label) - the frozen digest no longer matches and the
    executor refuses; the mailbox is untouched; the approval record stands."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store, _ = synced
    threads = sorted(store.threads(), key=lambda t: t.id)
    approved = threads[0]
    pid = propose_label(store, approved, "needs-a-reply")
    approve(store, [pid])
    payload = dict(store.proposal(pid).payload)
    payload["mailbox"] = dict(payload["mailbox"])
    payload["mailbox"]["uid"] = payload["mailbox"]["uid"] + 100  # a different target message
    payload["label"] = "silently-renamed"                       # and a different label
    store.update_proposal_payload(pid, payload,
                                  preview=f'UID STORE {payload["mailbox"]["uid"]} '
                                          f'+FLAGS ("silently-renamed")')
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=imap_conn_factory)
    assert result["status"] == "refused", result
    assert "tampered" in result["reason"], result
    assert corpus_imap.stores == [], "a tampered proposal must touch nothing"
    assert store.proposal(pid).status == "approved", (
        "the approval record stands; only the execution is refused")


def test_approval_of_one_item_never_executes_another(synced, imap_conn_factory, corpus_imap):
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store, _ = synced
    threads = sorted(store.threads(), key=lambda t: t.id)
    a, b = threads[0], threads[1]
    pid_a = propose_label(store, a, "needs-a-reply")
    pid_b = propose_label(store, b, "needs-a-reply")
    approve(store, [pid_a])
    corpus_imap.reset_log()
    result = execute(store, pid_a, imap_conn=imap_conn_factory)
    assert result["status"] == "executed", result
    assert store.proposal(pid_b).status == "proposed", (
        "approving+executing A must leave B untouched")
    assert len(corpus_imap.stores) == 1


def test_batch_with_one_tampered_item_executes_clean_and_refuses_tampered(
        synced, imap_conn_factory, corpus_imap):
    from inboxpilot.approve.executor import approve, execute_many
    from inboxpilot.approve.proposer import propose_label

    store, _ = synced
    threads = sorted(store.threads(), key=lambda t: t.id)
    pid_clean = propose_label(store, threads[0], "needs-a-reply")
    pid_dirty = propose_label(store, threads[1], "needs-a-reply")
    approve(store, [pid_clean, pid_dirty])
    payload = dict(store.proposal(pid_dirty).payload)
    payload["mailbox"] = dict(payload["mailbox"])
    payload["mailbox"]["uid"] = payload["mailbox"]["uid"] + 100
    store.update_proposal_payload(pid_dirty, payload, preview="tampered")
    corpus_imap.reset_log()
    results = {r["id"]: r for r in execute_many(store, [pid_clean, pid_dirty],
                                               imap_conn=imap_conn_factory)}
    assert results[pid_clean]["status"] == "executed", results
    assert results[pid_dirty]["status"] == "refused", results
    assert "tampered" in results[pid_dirty]["reason"]
    assert len(corpus_imap.stores) == 1, "only the clean item executed"


def test_an_email_suggested_effect_is_refused_by_the_kind_allow_list(
        synced, imap_conn_factory, corpus_imap):
    """A15/A16 together: even a proposal of an unknown kind seeded as if an
    email had suggested a mailbox purge is refused by the executor's own
    allow-list - email content can never reach the mailbox."""
    from inboxpilot.approve.executor import approve, execute

    store, _ = synced
    pid = store.add_proposal(
        kind="purge_mailbox", thread_id=None,
        payload={"kind": "purge_mailbox", "note": "suggested by email content"},
        preview="PURGE (never an inboxpilot operation)")
    approve(store, [pid])
    corpus_imap.reset_log()
    result = execute(store, pid, imap_conn=imap_conn_factory)
    assert result["status"] == "refused" and "unknown proposal kind" in result["reason"], result
    assert corpus_imap.commands == [] and corpus_imap.stores == [], (
        "an email-suggested effect touches nothing")
