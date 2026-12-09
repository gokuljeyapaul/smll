"""The proposal layer (D4): every mailbox effect is a PROPOSED action. The
proposer builds the payload (the exact bytes/operation) and the dry-run preview
(the literal IMAP command plus the exact RFC822 bytes); nothing here touches a
mailbox - the executor is the only code that does, and only after approval.
S3: label/archive payloads carry the synced message's mailbox info (folder +
uid, from the store's message_mailbox rows) so the preview is the EXACT STORE/
MOVE command and the executor hits exactly the approved message; a thread that
did not come from a connected mailbox (an .mbox import) carries no uid - its
preview says so and its execution fails closed, visibly."""
from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from inboxpilot.imapconn import draft_rfc822, internaldate_now
from inboxpilot.store import Store, ThreadRow

NO_MAILBOX_NOTE = ("this thread's messages did not come from a connected mailbox - "
                   "there is no IMAP uid to operate on; the approval is recorded and the "
                   "execution will be refused visibly")


def payload_digest(payload: dict[str, Any]) -> str:
    """The tamper detector's digest (A16's shape, wired early): the approval
    stores the payload's digest; execution refuses a changed payload."""
    def _norm(value: Any) -> Any:
        if isinstance(value, bytes):
            return {"__bytes__": base64.b64encode(value).decode()}
        if isinstance(value, dict):
            return {k: _norm(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [_norm(v) for v in value]
        return value
    return hashlib.sha256(json.dumps(_norm(payload), sort_keys=True).encode()).hexdigest()


def draft_proposal_payload(store: Store, thread_row: ThreadRow,
                           owner_addr: str = "priya@alderfinch.example",
                           owner_name: str = "Priya Nair",
                           drafts_folder: str = "Drafts") -> dict[str, Any]:
    """The exact save-draft payload: the RFC822 bytes (threading headers
    included, A11) plus the operation parameters."""
    msgs = store.thread_messages(thread_row.id)
    last = msgs[-1]
    to_addr = last.sender_addr or last.sender or ""
    if "<" in to_addr:
        inner = to_addr.split("<", 1)[1]
        if ">" in inner:
            to_addr = inner.split(">", 1)[0]
    refs = list(last.refs or []) + [last.message_id]
    subject = thread_row.subject or last.subject or ""
    body = ""
    saved = store.output_for(thread_row.id, "draft") or {}
    if isinstance(saved.get("draft"), str) and saved["draft"].strip():
        body = saved["draft"]
    rfc822 = draft_rfc822(to_addr=to_addr, subject=subject, in_reply_to=last.message_id,
                          references=refs, body=body, owner_name=owner_name,
                          owner_addr=owner_addr)
    return {"kind": "save_draft", "folder": drafts_folder, "flags": ["\\Draft"],
            "thread_root_id": thread_row.root_message_id, "thread_id": thread_row.id,
            "internaldate": internaldate_now(), "rfc822": rfc822}


def _set_body(rfc822: bytes, body: str) -> bytes:
    """Replace the RFC822 body (keep the threading headers built earlier)."""
    head, sep, _ = rfc822.partition(b"\r\n\r\n")
    if not sep:
        head = rfc822
    return head + b"\r\n\r\n" + (body + "\n").encode()


def _mailbox_info_for_thread(store: Store, thread_id: int) -> dict[str, Any] | None:
    """The mailbox coordinates of the thread's LAST message (a synced message
    carries folder + uid). None for an .mbox-imported thread - the fail-closed
    boundary. A vanished message (expunged since the last sync) is not a valid
    execution target either.

    I152: the folder's UIDVALIDITY rides along at proposal time, so execution
    can prove the uid still names this message before any STORE/MOVE (a
    UIDVALIDITY change reissues every uid - the recorded one could point at a
    DIFFERENT message)."""
    msgs = store.thread_messages(thread_id)
    for m in reversed(msgs):
        info = store.mailbox_info(m.message_id)
        if info is not None and not info.get("vanished_at"):
            state = store.sync_state(info["folder"])
            return {"folder": info["folder"], "uid": info["uid"],
                    "message_id": m.message_id,
                    "uidvalidity": str(state["uidvalidity"]) if state else ""}
    return None


def preview_for(payload: dict[str, Any]) -> str:
    """The EXACT IMAP operation (the dry-run shows precisely this, D4)."""
    if payload.get("kind") == "save_draft":
        data = payload["rfc822"]
        raw = data if isinstance(data, (bytes, bytearray)) else str(data).encode()
        n = len(raw)
        folder = payload["folder"]
        flags = " ".join(payload["flags"])
        internaldate = payload.get("internaldate") or internaldate_now()
        return (f'APPEND "{folder}" ({flags}) "{internaldate}" {{{n}}}\n'
                f"--- the exact RFC822 bytes ({n}) ---\n{raw.decode('utf-8', 'replace')}")
    if payload.get("kind") == "label":
        mailbox = payload.get("mailbox") or {}
        if mailbox.get("uid"):
            return (f'UID STORE {mailbox["uid"]} +FLAGS ("{payload["label"]}") '
                    f'on {mailbox["folder"]}')
        return (f'UID STORE <uid> +FLAGS ("{payload["label"]}") on the connected mailbox\n'
                f"[{NO_MAILBOX_NOTE}]")
    if payload.get("kind") == "archive":
        mailbox = payload.get("mailbox") or {}
        dest = payload.get("archive_folder", "Archive")
        if mailbox.get("uid"):
            return f'UID MOVE {mailbox["uid"]} "{dest}" (from {mailbox["folder"]})'
        return (f'MOVE <uid> "{dest}" on the connected mailbox\n'
                f"[{NO_MAILBOX_NOTE}]")
    return "(unknown proposal kind)"


def _open_proposal(store: Store, kind: str, thread_id: int) -> int | None:
    for p in store.proposals():
        if p.kind == kind and p.thread_id == thread_id and p.status in ("proposed", "approved"):
            return p.id
    return None


def _add(store: Store, kind: str, thread_id: int, payload: dict[str, Any]) -> int:
    return store.add_proposal(kind=kind, thread_id=thread_id, payload=payload,
                              preview=preview_for(payload))


def propose_drafts(store: Store, owner_addr: str = "priya@alderfinch.example",
                   drafts: dict[int, str] | None = None,
                   drafts_folder: str = "Drafts") -> list[int]:
    """Propose saving each drafted needs-reply thread (idempotent per thread:
    an open proposal is UPDATED, never duplicated). `drafts` maps thread_id to
    the current draft text (the engine output or the user's edit).

    S4/A15: a thread whose draft was REFUSED by the injection guard never gets
    a proposal (the refusal is audited - visible, never silent)."""
    ids: list[int] = []
    for t in store.threads():
        if t.bucket != "needs_reply":
            continue
        saved = store.output_row(t.id, "draft") or {}
        if "injection_blocked_draft" in (saved.get("flag") or ""):
            store.record_audit("guard", f"thread {t.id}: no draft proposal - the draft "
                                        f"was refused (injection guard)")
            continue
        payload = draft_proposal_payload(store, t, owner_addr=owner_addr,
                                         drafts_folder=drafts_folder)
        body = (drafts or {}).get(t.id, "")
        if body:
            payload["rfc822"] = _set_body(payload["rfc822"], body)
        pid = _open_proposal(store, "save_draft", t.id)
        if pid is None:
            pid = _add(store, "save_draft", t.id, payload)
        else:
            store.update_proposal_payload(pid, payload, preview_for(payload))
        ids.append(pid)
    return sorted(ids)


def update_draft_text(store: Store, proposal_id: int, body: str) -> int:
    """The user's edit (the S2 observable): replace the draft body, keep the
    threading headers, refresh the exact preview."""
    p = store.proposal(proposal_id)
    if p is None or p.kind != "save_draft":
        raise ValueError(f"no save-draft proposal with id {proposal_id}")
    payload = dict(p.payload)
    payload["rfc822"] = _set_body(payload["rfc822"], body)
    store.update_proposal_payload(proposal_id, payload, preview_for(payload))
    return proposal_id


def propose_label(store: Store, thread_row: ThreadRow, label: str) -> int:
    mailbox = _mailbox_info_for_thread(store, thread_row.id)
    payload: dict[str, Any] = {"kind": "label", "label": label,
                               "thread_root_id": thread_row.root_message_id,
                               "thread_id": thread_row.id}
    if mailbox is not None:
        payload["mailbox"] = mailbox
    return _add(store, "label", thread_row.id, payload)


def propose_archive(store: Store, thread_row: ThreadRow,
                    archive_folder: str = "Archive") -> int:
    mailbox = _mailbox_info_for_thread(store, thread_row.id)
    payload: dict[str, Any] = {"kind": "archive", "archive_folder": archive_folder,
                              "thread_root_id": thread_row.root_message_id,
                              "thread_id": thread_row.id}
    if mailbox is not None:
        payload["mailbox"] = mailbox
    return _add(store, "archive", thread_row.id, payload)
