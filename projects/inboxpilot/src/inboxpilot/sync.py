"""The incremental sync engine (S3, A13/A14 - UC01/UC03): one mailbox pass that
fetches NEW mail by UID, detects EDITS (flag changes), MOVES (a known
Message-ID resurfacing in another folder) and VANISHED messages (a known UID
the server no longer lists), and honours UIDVALIDITY changes by rebuilding the
folder's UID map without reprocessing anything (dedupe by Message-ID; every
message is processed exactly once across restarts, folder moves and UID
resets - A14).

Semantics (the folderchat S2 shape):
  new       a UID this folder has never seen whose Message-ID is unknown - imported,
            threaded and TRIAGED in the same run (mail syncs incrementally and is
            triaged as it arrives - the S3 observable);
  moved     a UID unknown to this folder whose Message-ID is known from another
            folder - the mailbox info moves, the message is never re-imported;
  vanished  a known UID the server no longer lists - recorded (the local record
            survives); the vanish MARKER only lands when the message did not
            resurface in another folder of the same pass (an intra-pass move is
            a move, not a death);
  edited    a known UID whose FLAGS changed on the server - recorded, content
            untouched;
  resynced  after a UIDVALIDITY change (or when a store message first links to
            the mailbox) the folder is relearned; known Message-IDs dedupe so
            nothing is processed twice.

Reads are BODY.PEEK only (never set the Seen flag); nothing here writes to the
mailbox (STORE/MOVE are the APPROVAL EXECUTOR's, D4). Every sync pass audits a
summary line. Fails closed and visibly on any connection error."""
from __future__ import annotations

import dataclasses
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from inboxpilot.config import OWNER_ADDR, load_manifest
from inboxpilot.imapconn import FetchedMail, ImapConn, MailboxUnreachable, connect_imap
from inboxpilot.mailparse import parse_rfc822
from inboxpilot.store import Store
from inboxpilot.triage.engine import triage_thread
from inboxpilot.triage.rules import classify_thread

DEFAULT_BATCH_SIZE = 10
DEFAULT_FLAGS_BATCH_SIZE = 25
DEFAULT_CONNECT_ATTEMPTS = 3
DEFAULT_CONNECT_DELAY_S = 1.0


@dataclass(frozen=True)
class FolderSyncReport:
    folder: str
    uidvalidity: str
    uidvalidity_changed: bool = False
    new: int = 0
    moved: int = 0
    vanished: int = 0
    edited: int = 0
    resynced: int = 0
    pages: int = 0
    triaged: int = 0
    new_thread_ids: list[int] = field(default_factory=list)
    flag: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "new_thread_ids": list(self.new_thread_ids)}


@dataclass(frozen=True)
class SyncReport:
    folders: list[FolderSyncReport]
    new: int = 0
    moved: int = 0
    vanished: int = 0
    edited: int = 0
    triaged: int = 0
    flag: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"folders": [f.as_dict() for f in self.folders], "new": self.new,
                "moved": self.moved, "vanished": self.vanished, "edited": self.edited,
                "triaged": self.triaged, "flag": self.flag}


def sync_source_enabled(source: str, refuse: bool = False) -> bool:
    """Which sync sources are wired (D3): IMAP (the default app-password path)
    and the OPTIONAL Gmail API path, which ships DISABLED (config/gmail.yaml)
    until the owner enables it - refusing visibly, never silently attempting
    a real connection."""
    if source == "imap":
        return True
    if source == "gmail":
        if os.environ.get("INBOXPILOT_GMAIL_ENABLED", "").lower() in ("1", "true", "yes"):
            return True
        if refuse:
            raise RuntimeError(
                "the Gmail API source is disabled (D3: IMAP is the default path; "
                "config/gmail.yaml) - enable it or use the IMAP path")
        return False
    raise RuntimeError(f"unknown sync source {source!r} (use imap or gmail)")


def _triage_new_threads(store: Store, thread_ids: list[int], owner_addr: str) -> int:
    """Triage exactly the threads that received new messages this run (mail is
    triaged as it arrives; untouched threads are NOT reprocessed). Uses the
    manifest's measured default engine - rules today, by S0's ship rule - and
    fails closed to rules per thread on any model trouble."""
    engine = str(load_manifest().get("default_engine") or "rules")
    model: Any = None
    if engine == "slm":
        from inboxpilot.config import PRODUCT_DEFAULT_THREADS, model_dir
        from inboxpilot.triage.llm import TriageModel

        model = TriageModel(load_manifest()["roles"]["agent"], model_dir(),
                            n_threads=PRODUCT_DEFAULT_THREADS)
        try:
            model.load()
        except Exception:  # noqa: BLE001 - degrade to rules, visibly
            model = None
    n = 0
    for tid in dict.fromkeys(thread_ids):  # one triage pass per THREAD, not per message
        row = [t for t in store.threads() if t.id == tid]
        if not row:
            continue
        msgs = store.thread_messages(tid)
        if model is None:
            bucket, reason = classify_thread(msgs, owner_addr)
            store.update_thread_bucket(tid, bucket, reason, "rules", "")
        else:
            triage_thread(store, row[0], msgs, "slm", model=model, owner_addr=owner_addr)
        n += 1
    return n


def _message_in_store(store: Store, message_id: str) -> bool:
    store.init_schema()
    row = store.conn.execute("SELECT 1 FROM messages WHERE message_id=? LIMIT 1",
                             (message_id,)).fetchone()
    return row is not None


def _thread_id_of(store: Store, message_id: str) -> int | None:
    store.init_schema()
    row = store.conn.execute("SELECT thread_id FROM messages WHERE message_id=?",
                             (message_id,)).fetchone()
    return int(row["thread_id"]) if row else None


def _classify(store: Store, folder: str, uidvalidity: str, uid_map: dict[str, dict[str, Any]],
              uids: list[int], fetched: list[FetchedMail], flags_for_known: dict[int, list[str]],
              uidvalidity_changed: bool, owner_addr: str, batch_pages: int,
              vanish_candidates: list[tuple[str, str, int]]) -> FolderSyncReport:
    """Fold one folder's server state into the sync events + the triage pass,
    updating the store's uid map and mailbox info in place. Vanish MARKERS are
    deferred (the caller post-processes them so an intra-pass move wins)."""
    report = FolderSyncReport(folder=folder, uidvalidity=uidvalidity,
                              uidvalidity_changed=uidvalidity_changed, pages=batch_pages)
    fetched_by_uid = {m.uid: m for m in fetched}
    new_map: dict[str, dict[str, Any]] = {}
    new_thread_ids: list[int] = []

    # 1) vanished: known UIDs the server no longer lists (the event is honest;
    #    the marker is post-processed so a message that moved folders this pass
    #    ends up MOVED, not dead)
    server_set = set(uids)
    for uid_str, entry in sorted(uid_map.items()):
        if int(uid_str) in server_set:
            new_map[uid_str] = entry  # still present: carried over
        else:
            store.record_sync_event("vanished", folder, int(uid_str), entry["message_id"],
                                    f"uid {uid_str} gone from {folder}")
            vanish_candidates.append((entry["message_id"], folder, int(uid_str)))
            report = dataclasses.replace(report, vanished=report.vanished + 1)

    # 2) edits: still-present known UIDs whose server FLAGS changed
    for uid_str, entry in new_map.items():
        server_flags = flags_for_known.get(int(uid_str))
        if server_flags is not None and server_flags != list(entry.get("flags", [])):
            detail = f"flags {entry.get('flags', [])} -> {server_flags}"
            store.record_sync_event("edited", folder, int(uid_str), entry["message_id"], detail)
            entry["flags"] = list(server_flags)
            store.set_mailbox_info(entry["message_id"], folder, int(uid_str), list(server_flags))
            report = dataclasses.replace(report, edited=report.edited + 1)

    # 3) new / moved / resynced: UIDs this folder's map does not know
    for uid in uids:
        m = fetched_by_uid.get(uid)
        if m is None or str(uid) in new_map:
            continue
        parsed = parse_rfc822(m.raw)
        if not parsed.message_id:
            store.record_sync_event("unreadable", folder, uid, "",
                                    "no Message-ID header - skipped, never invented")
            continue
        entry = {"message_id": parsed.message_id, "flags": list(m.flags)}
        new_map[str(uid)] = entry
        known = store.mailbox_info(parsed.message_id)
        if known is not None and known.get("vanished_at") and known["folder"] == folder:
            known = None  # a vanished sighting for THIS folder cannot be this uid
        if known is None and not _message_in_store(store, parsed.message_id):
            added, _, _ = store.import_messages([parsed])
            if added:
                store.set_mailbox_info(parsed.message_id, folder, uid, list(m.flags))
                store.record_sync_event("new", folder, uid, parsed.message_id,
                                        parsed.subject[:120])
                report = dataclasses.replace(report, new=report.new + 1)
                tid = _thread_id_of(store, parsed.message_id)
                if tid is not None:
                    new_thread_ids.append(tid)
            else:  # a race with another sync: dedupe by Message-ID held
                store.record_sync_event("deduped", folder, uid, parsed.message_id,
                                        "already in the store - imported exactly once")
        elif known is not None and known["folder"] != folder:
            detail = f"moved {known['folder']} -> {folder}"
            store.record_sync_event("moved", folder, uid, parsed.message_id, detail)
            store.set_mailbox_info(parsed.message_id, folder, uid, list(m.flags))
            report = dataclasses.replace(report, moved=report.moved + 1)
        else:
            # a UIDVALIDITY reset, a same-folder reappearance, or a store message
            # first linking to the mailbox (mbox import): relearned/linked,
            # never reprocessed (dedupe by Message-ID)
            detail = ("relearned under a new UIDVALIDITY" if uidvalidity_changed
                      else "already in the store - linked to the mailbox, not reprocessed")
            store.record_sync_event("resynced", folder, uid, parsed.message_id, detail)
            store.set_mailbox_info(parsed.message_id, folder, uid, list(m.flags))
            report = dataclasses.replace(report, resynced=report.resynced + 1)

    triaged = _triage_new_threads(store, new_thread_ids, owner_addr)
    store.set_sync_state(folder, uidvalidity, {k: new_map[k] for k in sorted(new_map, key=int)})
    return dataclasses.replace(report, triaged=triaged, new_thread_ids=new_thread_ids)


def _sync_with_conn(store: Store, conn: ImapConn, folders: list[str], batch_size: int,
                    owner_addr: str) -> SyncReport:
    reports: list[FolderSyncReport] = []
    vanish_candidates: list[tuple[str, str, int]] = []
    for folder in folders:
        state = store.sync_state(folder)
        uidvalidity, _ = conn.folder_status(folder)
        old_validity = str(state["uidvalidity"]) if state is not None else ""
        changed = state is not None and old_validity != uidvalidity
        uid_map: dict[str, dict[str, Any]] = {} if changed or state is None \
            else dict(state["uid_map"])
        if changed:
            store.record_sync_event(
                "uidvalidity_changed", folder, 0, "",
                f"{old_validity} -> {uidvalidity}: rebuilding the folder's UID "
                "map, dedupe by Message-ID")
        uids = conn.uid_search_all(folder)
        # fetch the unknown UIDs in PAGED batches (BODY.PEEK: reads never mark)
        to_fetch = [u for u in uids if str(u) not in uid_map]
        fetched = conn.uid_fetch(folder, to_fetch, batch_size=batch_size)
        pages = (len(to_fetch) + batch_size - 1) // batch_size if to_fetch else 0
        # the edit detector: FLAGS for the still-known UIDs (no body, no marking)
        known_uids = [u for u in uids if str(u) in uid_map]
        flags_map = conn.uid_fetch_flags(folder, known_uids) if known_uids else {}
        reports.append(_classify(store, folder, uidvalidity, uid_map, uids, fetched,
                                 flags_map, changed, owner_addr, pages, vanish_candidates))
    # post-pass: mark vanished ONLY the messages that did not resurface in
    # another folder of this pass (an intra-pass move already updated their
    # mailbox info to the new folder/uid)
    for message_id, folder, uid in vanish_candidates:
        current = store.mailbox_info(message_id)
        if current is not None and (current["folder"], current["uid"]) == (folder, uid):
            store.mark_mailbox_vanished(message_id, f"gone from {folder}")
    new = sum(r.new for r in reports)
    moved = sum(r.moved for r in reports)
    vanished = sum(r.vanished for r in reports)
    edited = sum(r.edited for r in reports)
    triaged = sum(r.triaged for r in reports)
    flag = ",".join(filter(None, [f"uidvalidity_changed:{r.folder}" for r in reports
                                  if r.uidvalidity_changed]))
    report = SyncReport(folders=reports, new=new, moved=moved, vanished=vanished,
                        edited=edited, triaged=triaged, flag=flag)
    store.record_audit("sync",
                       f"synced {len(reports)} folder(s): new {new}, moved {moved}, "
                       f"vanished {vanished}, edited {edited}, triaged {triaged}")
    return report


def sync_mailbox(store: Store, imap_conn: Callable[[], ImapConn] | None = None,
                 folders: list[str] | None = None, batch_size: int = DEFAULT_BATCH_SIZE,
                 owner_addr: str = OWNER_ADDR,
                 conn_factory: Callable[[], ImapConn] | None = None) -> SyncReport:
    """One incremental pass over the mailbox. `imap_conn`/`conn_factory` build
    REAL imaplib sessions (None = the product default from env/meta). Fails
    closed and visibly when no mailbox is connected."""
    conn: ImapConn | None = None
    try:
        factory = conn_factory or imap_conn
        if factory is None:
            factory = ImapConn.from_env
        conn = factory()
        if conn is None:
            raise RuntimeError("no mailbox is connected (the IMAP settings are not set) - "
                               "nothing was fetched")
        return _sync_with_conn(store, conn, folders or default_folders(store),
                               batch_size, owner_addr)
    finally:
        if conn is not None:
            conn.logout()


def default_folders(store: Store) -> list[str]:
    """The folders to sync: the connected preference (`connect --folders`),
    else INBOX (UC01's default choice)."""
    pref = store.meta_get("sync_folders")
    if pref:
        return [f.strip() for f in pref.split(",") if f.strip()]
    return ["INBOX"]


def sync_from_settings(store: Store, folders: list[str] | None = None,
                       batch_size: int = DEFAULT_BATCH_SIZE,
                       attempts: int = DEFAULT_CONNECT_ATTEMPTS,
                       delay: float = DEFAULT_CONNECT_DELAY_S,
                       owner_addr: str = OWNER_ADDR) -> SyncReport:
    """The CLI path: resolve the connection (settings + keyring/env password),
    retry transient failures a BOUNDED number of times, then run one pass."""
    settings = mailbox_settings(store)
    conn, used = connect_imap(settings, attempts=attempts, delay=delay)
    try:
        report = _sync_with_conn(store, conn, folders or default_folders(store),
                                 batch_size, owner_addr)
    finally:
        conn.logout()
    store.record_audit("sync", f"connected on attempt {used}")
    return report


def mailbox_settings(store: Store) -> dict[str, object]:
    """The connection settings: the recorded `connect` state (store meta), with
    the environment overriding (tests/CI use env vars - the synthetic pair).
    Fails closed with the visible error when nothing is configured."""
    host = os.environ.get("INBOXPILOT_IMAP_HOST", "").strip()
    port = os.environ.get("INBOXPILOT_IMAP_PORT", "").strip()
    user = os.environ.get("INBOXPILOT_IMAP_USER", "").strip()
    ssl = os.environ.get("INBOXPILOT_IMAP_SSL", "").strip()
    ca_bundle = os.environ.get("INBOXPILOT_IMAP_CA_BUNDLE", "").strip()
    if not host:
        host = store.meta_get("imap_host") or ""
        port = port or (store.meta_get("imap_port") or "")
        user = user or (store.meta_get("imap_user") or "")
        ssl = ssl or (store.meta_get("imap_ssl") or "")
        ca_bundle = ca_bundle or (store.meta_get("imap_ca_bundle") or "")
    if not host:
        raise RuntimeError("no mailbox is connected: set INBOXPILOT_IMAP_HOST or run "
                           "`inboxpilot connect` first (credentials live in the OS "
                           "keyring or env vars, never in git)")
    if not user:
        raise RuntimeError("no mailbox user configured (INBOXPILOT_IMAP_USER or `connect`)")
    password = os.environ.get("INBOXPILOT_IMAP_PASSWORD", "").strip() or _keyring_password(user)
    if not password:
        raise RuntimeError(
            f"no mailbox password for {user!r} in the OS keyring or "
            "INBOXPILOT_IMAP_PASSWORD (G3: credentials live there, never in git)")
    return {"host": host, "port": int(port or 993), "user": user, "password": password,
            "ssl": (ssl or "1") not in ("0", "false", "no"),
            # I151: the recorded custom CA bundle (the env overrides, the
            # recorded `connect` state is the fallback)
            "ca_bundle": ca_bundle}


def _keyring_password(user: str) -> str:
    from inboxpilot.credentials import MailboxCredentialsError, get_mailbox_password

    try:
        return get_mailbox_password(user, allow_env=False)
    except (LookupError, MailboxCredentialsError):
        return ""


__all__ = ["DEFAULT_BATCH_SIZE", "FolderSyncReport", "MailboxUnreachable", "SyncReport",
           "mailbox_settings", "sync_mailbox", "sync_source_enabled",
           "sync_from_settings"]
