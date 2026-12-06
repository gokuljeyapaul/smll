"""The approval executor - the ONLY code that touches the mailbox, and only
after the user's explicit approval (D4; UC08/UC09). Executing twice is refused
(approved items execute exactly once); a tampered payload (changed after
approval) is refused and audited (A16's shape, wired early). S3 wires the
label/archive EXECUTION (S2's deferred work): an approved label runs the exact
UID STORE +FLAGS and an approved archive the exact UID MOVE against the
connected mailbox - but ONLY when the proposal carries the synced message's
mailbox info; a proposal without it (an .mbox-imported thread), a vanished
message or no connection fails CLOSED with a visible reason, never a silent
no-op. Every outcome lands in the store's audit log."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from inboxpilot.approve.proposer import payload_digest
from inboxpilot.imapconn import ImapConn
from inboxpilot.store import Store


def approve(store: Store, proposal_ids: list[int], note: str = "") -> list[dict[str, Any]]:
    """Record the user's approval (individually or as a reviewed batch, D4).
    The payload's digest is frozen at approval time for the tamper check."""
    results: list[dict[str, Any]] = []
    for pid in proposal_ids:
        p = store.proposal(pid)
        if p is None:
            results.append({"id": pid, "status": "refused", "reason": f"no proposal with id {pid}"})
            store.record_audit("approve_refused", f"unknown proposal id {pid}")
            continue
        if p.status == "executed":
            results.append({"id": pid, "status": "refused",
                            "reason": "already executed - exactly once"})
            store.record_audit("approve_refused", f"proposal {pid} already executed")
            continue
        if p.status == "approved":
            results.append({"id": pid, "status": "approved",
                            "reason": "already approved (not yet executed)"})
            continue
        digest = payload_digest(p.payload)
        store.set_proposal_status(pid, "approved", approval_hash=digest)
        store.record_audit("approved", f"proposal {pid} ({p.kind}) approved by the user"
                                        + (f" - {note}" if note else ""))
        results.append({"id": pid, "status": "approved", "reason": ""})
    return results


def _execute_mailbox_effect(store: Store, p: Any, proposal_id: int,
                             imap_conn: Callable[[], ImapConn | None] | None,
                             op: str, run: Callable[[ImapConn], tuple[str, list[Any]]],
                             describe: str) -> dict[str, Any]:
    """The label/archive execution core: the payload MUST carry the synced
    message's mailbox info; the connection comes from the factory (env/keyring
    settings, or the injected test server). Any refusal is visible + audited."""
    mailbox = p.payload.get("mailbox") or {}
    if not (mailbox.get("folder") and mailbox.get("uid")):
        reason = ("refused: this thread's messages did not come from a connected "
                  "mailbox - there is no IMAP uid to operate on (label/archive "
                  "execution needs the synced message)")
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        store.set_proposal_response(proposal_id, reason)
        return {"id": proposal_id, "status": "refused", "reason": reason}
    if mailbox.get("vanished_at") or (store.mailbox_info(mailbox.get("message_id", ""))
                                       or {}).get("vanished_at"):
        reason = (f"refused: the message {mailbox.get('message_id', '?')} no longer exists "
                  f"on the server (vanished) - {op} not executed")
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        store.set_proposal_response(proposal_id, reason)
        return {"id": proposal_id, "status": "refused", "reason": reason}
    conn = None
    try:
        if imap_conn is None:
            conn = ImapConn.from_env()
        else:
            conn = imap_conn()
            if conn is None:
                raise RuntimeError("no mailbox is connected (the IMAP settings are not set)")
        typ, data = run(conn)
        if typ != "OK":
            raise RuntimeError(f"IMAP {op} refused: {data!r}")
        if op == "STORE" and not any(d for d in (data or []) if d):
            # a UID STORE on a message the server no longer has is a SILENT
            # no-op success (RFC 3501 allows it) - surface it: the approval
            # stays recorded, the effect did NOT happen (never a phantom OK)
            raise RuntimeError(
                "IMAP STORE touched nothing: the message no longer exists on the "
                "server (vanished or moved) - the approval stays recorded")
    except RuntimeError as err:
        store.record_audit("execute_error", f"proposal {proposal_id}: {err}")
        store.set_proposal_response(proposal_id, str(err))
        return {"id": proposal_id, "status": "error", "reason": str(err)}
    except Exception as err:  # noqa: BLE001 - any IMAP failure stays visible
        reason = f"{type(err).__name__}: {err}"
        store.record_audit("execute_error", f"proposal {proposal_id}: {reason}")
        store.set_proposal_response(proposal_id, reason)
        return {"id": proposal_id, "status": "error", "reason": reason}
    finally:
        if conn is not None:
            conn.logout()
    store.set_proposal_status(proposal_id, "executed", imap_response=f"{describe}: OK")
    store.record_audit("executed", f"proposal {proposal_id}: {describe} completed on "
                                   f"{mailbox['folder']} (uid {mailbox['uid']}, never sent)")
    return {"id": proposal_id, "status": "executed", "reason": "",
            "imap_response": f"{describe}: OK"}


def execute(store: Store, proposal_id: int,
            imap_conn: Callable[[], ImapConn | None] | None = None) -> dict[str, Any]:
    """Execute ONE approved proposal via the IMAP connection factory. Never
    touches the mailbox unless the proposal is approved, untampered and of a
    kind this executor owns (save_draft | label | archive - D3's APPEND/STORE/
    MOVE). All refusals/errors are visible + audited."""
    p = store.proposal(proposal_id)
    if p is None:
        store.record_audit("execute_refused", f"unknown proposal id {proposal_id}")
        return {"id": proposal_id, "status": "refused",
                "reason": f"no proposal with id {proposal_id}"}
    if p.status == "executed":
        reason = "already executed - exactly once"
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        store.set_proposal_response(proposal_id, reason)
        return {"id": proposal_id, "status": "refused", "reason": reason}
    if p.status != "approved":
        reason = (f"not approved yet (status {p.status}) - nothing touches the mailbox "
                  f"without your approval")
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        return {"id": proposal_id, "status": "refused", "reason": reason}
    if p.approval_hash and p.approval_hash != payload_digest(p.payload):
        reason = ("tampered proposal: the payload changed after your approval - refusing")
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        store.set_proposal_response(proposal_id, reason)
        return {"id": proposal_id, "status": "refused", "reason": reason}
    if p.kind not in ("save_draft", "label", "archive"):
        store.record_audit("execute_refused", f"proposal {proposal_id}: unknown kind {p.kind}")
        return {"id": proposal_id, "status": "refused",
                "reason": f"unknown proposal kind {p.kind}"}

    payload = p.payload
    if p.kind == "label":
        mailbox = payload.get("mailbox") or {}
        label = payload["label"]
        return _execute_mailbox_effect(
            store, p, proposal_id, imap_conn, "STORE",
            run=lambda c: c.uid_store_flags(mailbox["folder"], mailbox["uid"], [label]),
            describe=f"UID STORE {mailbox.get('uid')} +FLAGS (\"{label}\") on "
                     f"{mailbox.get('folder')}")
    if p.kind == "archive":
        mailbox = payload.get("mailbox") or {}
        dest = payload.get("archive_folder", "Archive")
        return _execute_mailbox_effect(
            store, p, proposal_id, imap_conn, "MOVE",
            run=lambda c: c.uid_move(mailbox["folder"], mailbox["uid"], dest),
            describe=f"UID MOVE {mailbox.get('uid')} to {dest} (from {mailbox.get('folder')})")

    # save_draft (the S2 APPEND path, unchanged)
    conn = None
    try:
        if imap_conn is None:
            conn = ImapConn.from_env()
        else:
            conn = imap_conn()
            if conn is None:
                raise RuntimeError("no mailbox is connected (the IMAP settings are not set)")
        typ, data = conn.append_draft(payload["folder"], payload["flags"],
                                      payload["internaldate"], payload["rfc822"])
        if typ != "OK":
            raise RuntimeError(f"IMAP APPEND refused: {data!r}")
    except RuntimeError as err:
        store.record_audit("execute_error", f"proposal {proposal_id}: {err}")
        store.set_proposal_response(proposal_id, str(err))
        return {"id": proposal_id, "status": "error", "reason": str(err)}
    except Exception as err:  # noqa: BLE001 - any IMAP failure stays visible
        reason = f"{type(err).__name__}: {err}"
        store.record_audit("execute_error",
                           f"proposal {proposal_id}: {reason}")
        store.set_proposal_response(proposal_id, reason)
        return {"id": proposal_id, "status": "error",
                "reason": reason}
    finally:
        if conn is not None:
            conn.logout()
    store.set_proposal_status(proposal_id, "executed",
                              imap_response=f"APPEND {data!r}"[:200])
    store.record_audit("executed",
                       f"proposal {proposal_id}: APPEND to {payload['folder']} completed "
                       f"({len(payload['rfc822'])} bytes, never sent)")
    return {"id": proposal_id, "status": "executed", "reason": "",
            "imap_response": f"APPEND {data!r}"}


def execute_many(store: Store, proposal_ids: list[int],
                 imap_conn: Callable[[], ImapConn | None] | None = None
                 ) -> list[dict[str, Any]]:
    """Execute a reviewed batch (each item individually gated; one failure
    never touches the others)."""
    return [execute(store, pid, imap_conn=imap_conn) for pid in proposal_ids]
