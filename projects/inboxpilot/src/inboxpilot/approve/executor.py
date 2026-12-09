"""The approval executor - the ONLY code that touches the mailbox, and only
after the user's explicit approval (D4; UC08/UC09). Executing twice is refused
(approved items execute exactly once); a tampered payload (changed after
approval) is refused and audited (A16's shape, wired early). S3 wires the
label/archive EXECUTION (S2's deferred work): an approved label runs the exact
UID STORE +FLAGS and an approved archive the exact UID MOVE against the
connected mailbox - but ONLY when the proposal carries the synced message's
mailbox info; a proposal without it (an .mbox-imported thread), a vanished
message or no connection fails CLOSED with a visible reason, never a silent
no-op. Every outcome lands in the store's audit log.

I152 (issue #152, the email-client-engineering posture 11): approval integrity
is fail-closed and atomic. A missing or empty approval_hash REFUSES (the
tamper check is never skipped - the pre-fix `if p.approval_hash and ...` let a
proposal approved with an empty hash execute unchecked). The approved ->
executing claim is ONE conditional UPDATE before the effect, so two
near-simultaneous execute calls cannot both pass (exactly one APPEND, exactly
one MOVE); a claimed execution that then fails lands in the visible,
retryable 'error' state - never quietly back in 'approved', where a re-click
could double-apply. The approval is bound to what the SCREEN rendered: the
POST carries the rendered digest and a payload mutated between rendering and
clicking is refused. And label/archive VERIFY the target before acting: the
folder's UIDVALIDITY must still match the one recorded at proposal time AND
the message at that uid must still carry the approved Message-ID - a
renumbered mailbox refuses with the visible "re-sync and re-approve" message
and touches nothing.

I154 (issue #154): the default connection (no injected factory) resolves
through ``credentials.resolve_mailbox`` - the recorded `connect` settings
plus the KEYRING-first, env-second password - so an approval executes with
the password the documented connect flow stored, and ``describe_execution``
is the ONE per-kind success-line source the executor's audit/imap_response
and the CLI print share (label payloads carry mailbox/label, archive
payloads mailbox/archive_folder - never a bare 'folder' key).
"""
from __future__ import annotations

import email
import email.policy
from collections.abc import Callable, Mapping
from typing import Any

from inboxpilot.approve.proposer import payload_digest
from inboxpilot.imapconn import ImapConn
from inboxpilot.store import Store


def approve(store: Store, proposal_ids: list[int], note: str = "",
            rendered_digests: Mapping[int, str] | None = None) -> list[dict[str, Any]]:
    """Record the user's approval (individually or as a reviewed batch, D4).
    The payload's digest is frozen at approval time for the tamper check.

    I152: when ``rendered_digests`` is given (the web approve step), the
    approval is bound to what the SCREEN rendered: each proposal's carried
    digest must equal the CURRENT payload digest - a payload that changed
    between rendering and clicking is REFUSED (the user never approves
    something they did not see)."""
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
        if p.status == "executing":
            # I152: an in-flight execution owns the proposal - approving under
            # it could stomp the claim and double-apply the effect
            results.append({"id": pid, "status": "refused",
                            "reason": "an execution is already in flight - exactly once"})
            store.record_audit("approve_refused", f"proposal {pid} already executing")
            continue
        if p.status == "approved":
            results.append({"id": pid, "status": "approved",
                            "reason": "already approved (not yet executed)"})
            continue
        if rendered_digests is not None:
            shown = str(rendered_digests.get(pid) or "")
            if shown != payload_digest(p.payload):
                reason = ("the payload changed between the rendered screen and this "
                          "approval - refusing (digest mismatch); open the screen "
                          "again and re-approve")
                results.append({"id": pid, "status": "refused", "reason": reason})
                store.record_audit("approve_refused", f"proposal {pid}: {reason}")
                continue
        digest = payload_digest(p.payload)
        store.set_proposal_status(pid, "approved", approval_hash=digest)
        store.record_audit("approved", f"proposal {pid} ({p.kind}) approved by the user"
                                        + (f" - {note}" if note else ""))
        results.append({"id": pid, "status": "approved", "reason": ""})
    return results


def describe_execution(kind: str, payload: Mapping[str, Any]) -> str:
    """I154 (issue #154): the per-kind success line, ONE source shared by the
    executor's own describe text and the CLI's printout so the two can never
    drift apart. The pre-fix CLI read ``payload['folder']`` for EVERY
    executed kind - label payloads carry mailbox/label and archive payloads
    carry mailbox/archive_folder, so a SUCCESSFUL label/archive execution
    ended in ``KeyError: 'folder'`` after the mailbox effect had already
    happened. Label/archive return the exact describe text the executor
    records in its audit trail and imap_response; save_draft returns the
    APPEND line (the pre-fix draft shape, unchanged)."""
    mailbox = dict(payload.get("mailbox") or {})
    if kind == "label":
        return (f"UID STORE {mailbox.get('uid')} +FLAGS "
                f"(\"{payload.get('label', '')}\") on {mailbox.get('folder')}")
    if kind == "archive":
        dest = str(payload.get("archive_folder", "Archive"))
        return f"UID MOVE {mailbox.get('uid')} to {dest} (from {mailbox.get('folder')})"
    return f"APPEND to {payload.get('folder', '')}"


def _open_connection(store: Store, imap_conn: Callable[[], ImapConn | None] | None) -> ImapConn:
    """The connection for one execution: the injected factory (the tests' fake
    server) or the RESOLVED product settings - the recorded `connect` state
    with the keyring-first, env-second password (``credentials.resolve_
    mailbox``, I154: the pre-fix default read env vars only, so a keyring-
    stored password was silently ignored). A factory that yields nothing is
    the visible fail-closed no-connection error."""
    if imap_conn is None:
        from inboxpilot.credentials import resolve_mailbox

        return ImapConn.from_settings(resolve_mailbox(store))
    conn = imap_conn()
    if conn is None:
        raise RuntimeError("no mailbox is connected (the IMAP settings are not set)")
    return conn


def _norm_message_id(value: Any) -> str:
    """Message-IDs compare with their angle brackets, tolerantly: the stored
    form and the wire form both arrive as '<id>' (a bare one is normalized)."""
    text = str(value or "").strip()
    if text and not text.startswith("<"):
        text = f"<{text}>"
    return text


def _message_id_of(raw: bytes) -> str:
    """The Message-ID header of the fetched bytes (empty when unreadable - the
    caller treats an unrecognizable message as unverifiable, never a pass)."""
    try:
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        return str(msg.get("Message-ID") or "").strip()
    except Exception:  # noqa: BLE001 - an unreadable header must never crash the gate
        return ""


def _stale_uid_verdict(conn: ImapConn, mailbox: dict[str, Any]) -> tuple[str, str]:
    """I152 (gap 4): prove the recorded uid still names the approved message
    BEFORE any STORE/MOVE - two read-only checks against the live folder. The
    folder's UIDVALIDITY must equal the one recorded at proposal time (a change
    means every uid may have been reissued), and the message at that uid must
    still carry the approved Message-ID (a reissued uid caught even when the
    UIDVALIDITY reads the same, e.g. a restore from backup).

    Returns ('ok', '') or the verdict + its visible reason: 'renumbered' and
    'reidentified' are refusals (the approval record stands); 'unverifiable'
    refuses fail-closed (no recorded Message-ID to check against); 'vanished'
    is the honest error (the message is gone, nothing was touched)."""
    folder = str(mailbox.get("folder") or "")
    uid = int(mailbox.get("uid") or 0)
    uv_now, _ = conn.folder_status(folder)
    recorded_uv = str(mailbox.get("uidvalidity") or "")
    if not recorded_uv or str(uv_now) != recorded_uv:
        return ("renumbered",
                f"the mailbox was renumbered - re-sync and re-approve (folder "
                f"{folder} was UIDVALIDITY {recorded_uv or '<not recorded>'} when you "
                f"approved; it is {uv_now or '<unknown>'} now, so uid {uid} may point "
                f"at a different message)")
    want = _norm_message_id(mailbox.get("message_id"))
    if not want:
        return ("unverifiable",
                f"the proposal does not record the message's Message-ID, so uid {uid} "
                f"in {folder} cannot be verified against the approved message - "
                f"re-sync and re-approve (fail closed, nothing was touched)")
    fetched = conn.uid_fetch(folder, [uid])
    if not fetched:
        return ("vanished",
                f"the message {want} no longer exists on the server (vanished or "
                f"moved) - {folder} uid {uid} fetched nothing; the approval stays "
                f"recorded and nothing was touched")
    got = _norm_message_id(_message_id_of(fetched[0].raw))
    if got != want:
        return ("reidentified",
                f"the mailbox was renumbered - re-sync and re-approve ({folder} uid "
                f"{uid} now holds a DIFFERENT message ({got or '<no Message-ID>'}, "
                f"expected {want}) - refusing to touch it)")
    return ("ok", "")


def _record_effect_failure(store: Store, proposal_id: int, claimed: bool,
                           reason: str) -> dict[str, Any]:
    """A failed effect is ALWAYS visible + audited. When the atomic claim had
    already happened (I152), the proposal moves to the retryable 'error' state -
    never quietly back to 'approved', where a re-click could double-apply."""
    store.record_audit("execute_error", f"proposal {proposal_id}: {reason}")
    store.set_proposal_response(proposal_id, reason)
    if claimed:
        store.set_proposal_status(proposal_id, "error")
    return {"id": proposal_id, "status": "error", "reason": reason}


def _execute_mailbox_effect(store: Store, p: Any, proposal_id: int,
                             imap_conn: Callable[[], ImapConn | None] | None,
                             op: str, run: Callable[[ImapConn], tuple[str, list[Any]]],
                             describe: str) -> dict[str, Any]:
    """The label/archive execution core: the payload MUST carry the synced
    message's mailbox info; the connection comes from the factory (env/keyring
    settings, or the injected test server). Any refusal is visible + audited.

    I152: the target is VERIFIED before the claim (the recorded UIDVALIDITY
    still matches and the message at that uid is the approved Message-ID);
    the claim is atomic (one conditional UPDATE, exactly one execution); a
    claimed execution that then fails lands in the retryable 'error' state."""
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
    claimed = False
    try:
        conn = _open_connection(store, imap_conn)
        # I152 (gap 4): verify the target BEFORE claiming or touching anything
        verdict, detail = _stale_uid_verdict(conn, mailbox)
        if verdict != "ok":
            if verdict == "vanished":
                store.record_audit("execute_error", f"proposal {proposal_id}: {detail}")
                store.set_proposal_response(proposal_id, detail)
                return {"id": proposal_id, "status": "error", "reason": detail}
            reason = f"refused: {detail}"
            store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
            store.set_proposal_response(proposal_id, reason)
            return {"id": proposal_id, "status": "refused", "reason": reason}
        # I152 (gap 2): the atomic claim - only ONE execution ever applies this
        # effect (the conditional UPDATE is the gate; a second concurrent
        # execute gets rowcount 0 and refuses)
        if not store.claim_execution(proposal_id):
            reason = "another execution already claimed this proposal - exactly once"
            store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
            store.set_proposal_response(proposal_id, reason)
            return {"id": proposal_id, "status": "refused", "reason": reason}
        claimed = True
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
        return _record_effect_failure(store, proposal_id, claimed, str(err))
    except Exception as err:  # noqa: BLE001 - any IMAP failure stays visible
        return _record_effect_failure(store, proposal_id, claimed,
                                      f"{type(err).__name__}: {err}")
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
    touches the mailbox unless the proposal is approved, UNTAMPERED (the
    recorded digest matches the payload - a missing or empty one REFUSES,
    I152) and of a kind this executor owns (save_draft | label | archive -
    D3's APPEND/STORE/MOVE); and exactly ONE execution ever applies the effect
    (the atomic approved -> executing claim, I152). All refusals/errors are
    visible + audited."""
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
    if p.status == "executing":
        # I152: the claim is held by a live execution - exactly once
        reason = "an execution is already in flight - exactly once"
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        store.set_proposal_response(proposal_id, reason)
        return {"id": proposal_id, "status": "refused", "reason": reason}
    if p.status == "error":
        # I152: a claimed execution that failed - retryable by a FRESH approval
        reason = ("the last execution attempt failed - re-approve to retry; nothing "
                  "touches the mailbox without your approval")
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        return {"id": proposal_id, "status": "refused", "reason": reason}
    if p.status != "approved":
        reason = (f"not approved yet (status {p.status}) - nothing touches the mailbox "
                  f"without your approval")
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        return {"id": proposal_id, "status": "refused", "reason": reason}
    if not p.approval_hash:
        # I152 (gap 1): a missing or empty digest REFUSES - the tamper check is
        # never skipped (the pre-fix `if p.approval_hash and ...` short-circuit
        # let a proposal approved with approval_hash="" execute unchecked)
        reason = ("no approval digest is recorded on this proposal - the tamper "
                  "check can never be skipped; refusing (re-approve to record one)")
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        store.set_proposal_response(proposal_id, reason)
        return {"id": proposal_id, "status": "refused", "reason": reason}
    if p.approval_hash != payload_digest(p.payload):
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
        return _execute_mailbox_effect(
            store, p, proposal_id, imap_conn, "STORE",
            run=lambda c: c.uid_store_flags(mailbox["folder"], mailbox["uid"],
                                            [payload["label"]]),
            # I154: the describe text comes from the ONE per-kind source the
            # CLI also prints - the two can never drift apart
            describe=describe_execution(p.kind, payload))
    if p.kind == "archive":
        return _execute_mailbox_effect(
            store, p, proposal_id, imap_conn, "MOVE",
            run=lambda c: c.uid_move(payload["mailbox"]["folder"],
                                     payload["mailbox"]["uid"],
                                     payload.get("archive_folder", "Archive")),
            describe=describe_execution(p.kind, payload))

    # save_draft (the S2 APPEND path)
    conn = None
    try:
        # pre-claim: a failed connect leaves the approval standing (the
        # retryable boundary starts at the atomic claim, I152)
        conn = _open_connection(store, imap_conn)
    except RuntimeError as err:
        return _record_effect_failure(store, proposal_id, False, str(err))
    except Exception as err:  # noqa: BLE001 - any IMAP failure stays visible
        return _record_effect_failure(store, proposal_id, False, f"{type(err).__name__}: {err}")
    # I152 (gap 2): the atomic claim - exactly one execution ever APPENDs (two
    # near-simultaneous clicks must not produce two drafts)
    if not store.claim_execution(proposal_id):
        reason = "another execution already claimed this proposal - exactly once"
        store.record_audit("execute_refused", f"proposal {proposal_id}: {reason}")
        store.set_proposal_response(proposal_id, reason)
        conn.logout()
        return {"id": proposal_id, "status": "refused", "reason": reason}
    claimed = True
    try:
        try:
            typ, data = conn.append_draft(payload["folder"], payload["flags"],
                                          payload["internaldate"], payload["rfc822"])
            if typ != "OK":
                raise RuntimeError(f"IMAP APPEND refused: {data!r}")
        except RuntimeError as err:
            return _record_effect_failure(store, proposal_id, claimed, str(err))
        except Exception as err:  # noqa: BLE001 - any IMAP failure stays visible
            return _record_effect_failure(store, proposal_id, claimed,
                                          f"{type(err).__name__}: {err}")
    finally:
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
