"""The approval executor - the ONLY code that touches the mailbox, and only
after the user's explicit approval (D4; UC08/UC09). Executing twice is refused
(approved items execute exactly once); a tampered payload (changed after
approval) is refused and audited (A16's shape, wired early); label/archive
proposals fail closed with a VISIBLE note until S4 wires the mailbox executor;
without a connected mailbox nothing is touched and the approval survives.
Every outcome lands in the store's audit log."""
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


def execute(store: Store, proposal_id: int,
            imap_conn: Callable[[], ImapConn | None] | None = None) -> dict[str, Any]:
    """Execute ONE approved proposal via the IMAP connection factory. Never
    touches the mailbox unless the proposal is approved, untampered and of a
    kind S2 executes (save_draft). All refusals/errors are visible + audited."""
    p = store.proposal(proposal_id)
    if p is None:
        store.record_audit("execute_refused", f"unknown proposal id {proposal_id}")
        return {"id": proposal_id, "status": "refused",
                "reason": f"no proposal with id {proposal_id}"}
    if p.status == "executed":
        reason = "already executed - exactly once"
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        return {"id": proposal_id, "status": "refused", "reason": reason}
    if p.status != "approved":
        reason = (f"not approved yet (status {p.status}) - nothing touches the mailbox "
                  f"without your approval")
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        return {"id": proposal_id, "status": "refused", "reason": reason}
    if p.approval_hash and p.approval_hash != payload_digest(p.payload):
        reason = ("tampered proposal: the payload changed after your approval - refusing")
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        return {"id": proposal_id, "status": "refused", "reason": reason}
    if p.kind in ("label", "archive"):
        from inboxpilot.approve.proposer import S4_EXECUTION_NOTE

        store.record_audit("execute_refused",
                           f"proposal {proposal_id} ({p.kind}): {S4_EXECUTION_NOTE}")
        return {"id": proposal_id, "status": "refused", "reason": S4_EXECUTION_NOTE}
    if p.kind != "save_draft":
        store.record_audit("execute_refused", f"proposal {proposal_id}: unknown kind {p.kind}")
        return {"id": proposal_id, "status": "refused",
                "reason": f"unknown proposal kind {p.kind}"}

    payload = p.payload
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
        return {"id": proposal_id, "status": "error", "reason": str(err)}
    except Exception as err:  # noqa: BLE001 - any IMAP failure stays visible
        store.record_audit("execute_error",
                           f"proposal {proposal_id}: {type(err).__name__}: {err}")
        return {"id": proposal_id, "status": "error",
                "reason": f"{type(err).__name__}: {err}"}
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
