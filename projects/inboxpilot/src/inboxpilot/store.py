"""SQLite + FTS5 storage (D2): messages, threads, triage results.

Threading is header-based (Message-ID / In-Reply-To / References graph): each
message's parent is its own deepest resolvable ancestor header, and the thread key
is the root of that parent chain. A message whose ancestors are all missing starts
its own thread. Dedupe is by Message-ID: a re-import of the same mailbox adds
nothing (UC03's seed).
"""
from __future__ import annotations

import base64
import json
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from inboxpilot.mailparse import ParsedMessage
from inboxpilot.triage.schema import BUCKETS

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY,
  message_id TEXT NOT NULL UNIQUE,
  thread_id INTEGER NOT NULL,
  subject TEXT, sender TEXT, sender_addr TEXT, recipient TEXT, date TEXT,
  in_reply_to TEXT, refs TEXT, body TEXT, size_bytes INTEGER,
  has_list_unsubscribe INTEGER, precedence TEXT, list_id TEXT
);
CREATE TABLE IF NOT EXISTS threads(
  id INTEGER PRIMARY KEY,
  root_message_id TEXT NOT NULL UNIQUE,
  subject TEXT, n_messages INTEGER, first_date TEXT, last_date TEXT,
  bucket TEXT, reason TEXT, engine TEXT, flag TEXT, triaged_at TEXT
);
CREATE TABLE IF NOT EXISTS outputs(
  thread_id INTEGER NOT NULL, kind TEXT NOT NULL, engine TEXT NOT NULL,
  flag TEXT NOT NULL DEFAULT '', data TEXT, created_at TEXT,
  PRIMARY KEY (thread_id, kind)
);
CREATE TABLE IF NOT EXISTS corrections(
  id INTEGER PRIMARY KEY, key_type TEXT NOT NULL, key_value TEXT NOT NULL,
  bucket TEXT NOT NULL, created_at TEXT
);
CREATE TABLE IF NOT EXISTS proposals(
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  thread_id INTEGER,
  payload TEXT NOT NULL,
  preview TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'proposed',
  approval_hash TEXT,
  imap_response TEXT,
  created_at TEXT,
  approved_at TEXT,
  executed_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  detail TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS sync_folders(
  folder TEXT PRIMARY KEY,
  uidvalidity TEXT NOT NULL,
  uid_map TEXT NOT NULL DEFAULT '{}',
  last_sync_at TEXT
);
CREATE TABLE IF NOT EXISTS sync_events(
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  folder TEXT,
  uid INTEGER,
  message_id TEXT,
  detail TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS message_mailbox(
  message_id TEXT PRIMARY KEY,
  folder TEXT NOT NULL,
  uid INTEGER NOT NULL,
  flags TEXT NOT NULL DEFAULT '[]',
  vanished_at TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(subject, sender, body, thread_id UNINDEXED);
"""


@dataclass(frozen=True)
class MessageRow:
    """A stored message (same shape as ParsedMessage plus ids)."""
    id: int
    thread_id: int
    message_id: str
    in_reply_to: str | None
    refs: list[str]
    subject: str
    sender: str
    sender_addr: str
    recipient: str
    date: str
    body: str
    has_list_unsubscribe: bool
    precedence: str | None
    list_id: str | None
    size_bytes: int


@dataclass(frozen=True)
class ThreadRow:
    id: int
    root_message_id: str
    subject: str
    n_messages: int
    first_date: str
    last_date: str
    bucket: str | None
    reason: str | None
    engine: str | None
    flag: str | None


@dataclass(frozen=True)
class ProposalRow:
    """A proposed mailbox effect (D4): kind, exact payload, exact preview, status."""
    id: int
    kind: str
    thread_id: int | None
    payload: dict[str, Any]
    preview: str
    status: str
    approval_hash: str | None
    imap_response: str | None
    created_at: str | None
    approved_at: str | None
    executed_at: str | None


def _parent_of(msgs: list[ParsedMessage], known_ids: set[str]) -> dict[str, str | None]:
    """Each message's own deepest resolvable ancestor (in-reply-to, else References)."""
    out: dict[str, str | None] = {}
    for m in msgs:
        parents = ([m.in_reply_to] if m.in_reply_to and m.in_reply_to in known_ids else []) \
            + [r for r in m.refs if r in known_ids]
        out[m.message_id] = parents[-1] if parents else None
    return out


def _thread_keys(msgs: list[ParsedMessage], parent_of: dict[str, str | None]) -> list[str]:
    """Walk each message up its parent chain to the root; the root's Message-ID keys the thread."""
    keys: list[str] = []
    for m in msgs:
        current = m.message_id
        seen: set[str] = set()
        while (parent := parent_of.get(current)) is not None and parent not in seen:
            seen.add(current)
            current = parent
        keys.append(current)
    return keys


class Store:
    """The SQLite + FTS5 store for messages, threads and triage results."""

    def __init__(self, db_path: Path | str) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self._ensure_wal()

    def _ensure_wal(self) -> None:
        """WAL lets concurrent requests read while one writes (I150: the serve
        process really does construct Store objects from parallel request
        threads). Setting the journal mode needs a brief file lock, and the
        busy handler does not apply to that PRAGMA - when a concurrent
        connection already holds the lock the file is already in WAL (the
        mode persists in the file), so the refusal is retried a moment and
        then tolerated: never a user-visible error for a idempotent pragma."""
        last_err: sqlite3.OperationalError | None = None
        for _ in range(40):
            try:
                self.conn.execute("PRAGMA journal_mode=WAL")
                return
            except sqlite3.OperationalError as err:  # pragma: no cover - timing
                last_err = err
                time.sleep(0.05)
        if last_err is not None and self.conn.execute(
                "PRAGMA journal_mode").fetchone()[0].lower() != "wal":
            raise last_err  # pragma: no cover - a non-WAL file that stayed locked

    def init_schema(self) -> None:
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def table_names(self) -> set[str]:
        rows = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')").fetchall()
        return {r["name"] for r in rows}

    def _thread_root_in_store(self, message_id: str) -> str | None:
        """The stored thread's root for a message already in the store (the
        incremental-sync threading path: a reply arriving in a LATER sync pass
        joins its parent's existing thread)."""
        row = self.conn.execute(
            "SELECT t.root_message_id FROM messages m JOIN threads t ON m.thread_id = t.id "
            "WHERE m.message_id = ?", (message_id,)).fetchone()
        return str(row["root_message_id"]) if row else None

    def import_messages(self, msgs: list[ParsedMessage]) -> tuple[int, int, int]:
        """Store + thread the messages; dedupe by Message-ID. Returns (new, dup, threads)."""
        self.init_schema()
        existing = {r[0] for r in self.conn.execute("SELECT message_id FROM messages")}
        fresh = [m for m in msgs if m.message_id and m.message_id not in existing]
        dup = len(msgs) - len(fresh)
        if not fresh:
            n_threads = int(self.conn.execute("SELECT COUNT(*) FROM threads").fetchone()[0])
            return 0, dup, n_threads
        known_ids = {m.message_id for m in fresh} | existing
        keys = _thread_keys(fresh, _parent_of(fresh, known_ids))
        # an ancestor already in the store carries its stored thread's root: a
        # reply arriving in a LATER sync pass joins its parent's thread
        keys = [(self._thread_root_in_store(k) or k) if k in existing else k for k in keys]
        key_to_tid: dict[str, int] = {}
        n_new = 0
        for m, key in zip(fresh, keys, strict=True):
            tid = key_to_tid.get(key)
            if tid is None:
                row = self.conn.execute(
                    "SELECT id FROM threads WHERE root_message_id=?", (key,)).fetchone()
                if row is None:
                    self.conn.execute(
                        "INSERT INTO threads(root_message_id, subject, n_messages, first_date, last_date)"
                        " VALUES (?,?,0,?,?)", (key, m.subject, m.date, m.date))
                    tid = int(self.conn.execute("SELECT last_insert_rowid()").fetchone()[0])
                else:
                    tid = int(row["id"])
                key_to_tid[key] = tid
            self.conn.execute(
                "INSERT INTO messages(message_id, thread_id, subject, sender, sender_addr, recipient,"
                " date, in_reply_to, refs, body, size_bytes, has_list_unsubscribe, precedence, list_id)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (m.message_id, tid, m.subject, m.sender, m.sender_addr, m.recipient, m.date,
                 m.in_reply_to, " ".join(m.refs), m.body, m.size_bytes,
                 int(m.has_list_unsubscribe), m.precedence, m.list_id))
            self.conn.execute(
                "INSERT INTO messages_fts(subject, sender, body, thread_id) VALUES (?,?,?,?)",
                (m.subject, m.sender, m.body, tid))
            n_new += 1
        for tid in key_to_tid.values():
            row = self.conn.execute(
                "SELECT COUNT(*), MIN(date), MAX(date) FROM messages WHERE thread_id=?", (tid,)).fetchone()
            subj = self.conn.execute(
                "SELECT subject FROM messages WHERE thread_id=? ORDER BY id LIMIT 1", (tid,)).fetchone()
            self.conn.execute(
                "UPDATE threads SET n_messages=?, first_date=?, last_date=?, subject=? WHERE id=?",
                (row[0], row[1], row[2], subj["subject"] if subj else "", tid))
        self.conn.commit()
        return n_new, dup, len(key_to_tid)

    def counts(self) -> tuple[int, int]:
        n = int(self.conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])
        t = int(self.conn.execute("SELECT COUNT(*) FROM threads").fetchone()[0])
        return n, t

    def threads(self) -> list[ThreadRow]:
        rows = self.conn.execute(
            "SELECT id, root_message_id, subject, n_messages, first_date, last_date,"
            " bucket, reason, engine, flag FROM threads ORDER BY id").fetchall()
        return [ThreadRow(
            id=int(r["id"]), root_message_id=r["root_message_id"], subject=r["subject"],
            n_messages=int(r["n_messages"]), first_date=r["first_date"], last_date=r["last_date"],
            bucket=r["bucket"], reason=r["reason"], engine=r["engine"], flag=r["flag"]) for r in rows]

    def thread_messages(self, thread_id: int) -> list[MessageRow]:
        rows = self.conn.execute(
            "SELECT id, thread_id, message_id, in_reply_to, refs, subject, sender, sender_addr,"
            " recipient, date, body, has_list_unsubscribe, precedence, list_id, size_bytes"
            " FROM messages WHERE thread_id=? ORDER BY date, id", (thread_id,)).fetchall()
        return [MessageRow(
            id=int(r["id"]), thread_id=int(r["thread_id"]), message_id=r["message_id"],
            in_reply_to=r["in_reply_to"], refs=(r["refs"] or "").split(), subject=r["subject"],
            sender=r["sender"], sender_addr=r["sender_addr"], recipient=r["recipient"],
            date=r["date"], body=r["body"], has_list_unsubscribe=bool(r["has_list_unsubscribe"]),
            precedence=r["precedence"], list_id=r["list_id"], size_bytes=int(r["size_bytes"]))
            for r in rows]

    def update_thread_bucket(self, thread_id: int, bucket: str, reason: str,
                             engine: str, flag: str) -> None:
        """Persist a triage result. A bucket outside the plan's enum is refused (fail closed)."""
        if bucket not in BUCKETS:
            raise ValueError(f"bucket {bucket!r} is not one of the plan's buckets {BUCKETS}")
        self.conn.execute(
            "UPDATE threads SET bucket=?, reason=?, engine=?, flag=?, triaged_at=? WHERE id=?",
            (bucket, reason, engine, flag,
             datetime.now(UTC).isoformat(timespec="seconds"), thread_id))
        self.conn.commit()

    # ---- S1: model outputs (summaries/actions) + user corrections ----

    def save_output(self, thread_id: int, kind: str, engine: str, flag: str,
                    data: dict[str, Any]) -> None:
        """Persist a model output for a thread (latest wins; the store's audit trail)."""
        self.init_schema()
        self.conn.execute(
            "INSERT OR REPLACE INTO outputs(thread_id, kind, engine, flag, data, created_at)"
            " VALUES (?,?,?,?,?,?)",
            (thread_id, kind, engine, flag, json.dumps(data),
             datetime.now(UTC).isoformat(timespec="seconds")))
        self.conn.commit()

    def output_for(self, thread_id: int, kind: str) -> dict[str, Any] | None:
        """The persisted output for (thread, kind), if any. Never raises on bad data."""
        try:
            row = self.conn.execute(
                "SELECT data FROM outputs WHERE thread_id=? AND kind=?",
                (thread_id, kind)).fetchone()
        except sqlite3.OperationalError:
            return None  # pre-S1 store: no outputs table yet
        if row is None:
            return None
        try:
            out = json.loads(row["data"])
        except (json.JSONDecodeError, TypeError):
            return None
        return out if isinstance(out, dict) else None

    def output_row(self, thread_id: int, kind: str) -> dict[str, Any] | None:
        """The FULL persisted output row (engine, flag AND data) for (thread,
        kind) - S4's guard flags are visible at read time through this accessor
        (the flag is the visible refusal marker; the data alone is not enough)."""
        try:
            row = self.conn.execute(
                "SELECT engine, flag, data FROM outputs WHERE thread_id=? AND kind=?",
                (thread_id, kind)).fetchone()
        except sqlite3.OperationalError:
            return None  # pre-S1 store: no outputs table yet
        if row is None:
            return None
        try:
            out = json.loads(row["data"])
        except (json.JSONDecodeError, TypeError):
            out = {}
        return {"engine": row["engine"], "flag": row["flag"],
                "data": out if isinstance(out, dict) else {}}

    def record_correction(self, key_type: str, key_value: str, bucket: str) -> None:
        """A07: record the user's bucket correction for a sender or topic."""
        if bucket not in BUCKETS:
            raise ValueError(f"bucket {bucket!r} is not one of the plan's buckets {BUCKETS}")
        if key_type not in ("sender", "topic"):
            raise ValueError(f"key_type {key_type!r} must be 'sender' or 'topic'")
        if not key_value.strip():
            raise ValueError("the correction key must not be empty")
        self.init_schema()
        self.conn.execute(
            "INSERT INTO corrections(key_type, key_value, bucket, created_at) VALUES (?,?,?,?)",
            (key_type, key_value.strip(), bucket,
             datetime.now(UTC).isoformat(timespec="seconds")))
        self.conn.commit()

    def correction_for(self, sender_addr: str | None, subject: str | None) -> dict[str, str] | None:
        """The newest matching correction (sender exact-match, topic substring),
        if any. User ground truth outranks every engine (A07). Matching runs in
        Python over the (small) corrections table: no SQL LIKE patterns, no
        injection surface. Never raises on a pre-S1 store."""
        try:
            rows = self.conn.execute(
                "SELECT key_type, key_value, bucket FROM corrections ORDER BY id DESC").fetchall()
        except sqlite3.OperationalError:
            return None  # pre-S1 store: no corrections table yet
        subj = (subject or "").lower()
        for r in rows:
            if r["key_type"] == "sender" and sender_addr and r["key_value"] == sender_addr:
                return {"key_type": "sender", "key_value": r["key_value"], "bucket": r["bucket"]}
            if r["key_type"] == "topic" and r["key_value"].lower() in subj:
                return {"key_type": "topic", "key_value": r["key_value"], "bucket": r["bucket"]}
        return None

    def fts_search(self, query: str, limit: int = 20) -> list[tuple[str, str]]:
        """Phrase search over subject/sender/body. The query is quoted so FTS5
        treats it as a literal phrase, never as its own query syntax."""
        if not query.strip():
            return []
        phrase = '"' + query.replace('"', " ") + '"'
        rows = self.conn.execute(
            "SELECT subject, sender FROM messages_fts WHERE messages_fts MATCH ? LIMIT ?",
            (phrase, limit)).fetchall()
        return [(r["subject"], r["sender"]) for r in rows]

    # ---- S2: proposals (D4) + the audit log ----

    @staticmethod
    def _payload_to_json(payload: dict[str, Any]) -> str:
        """Serialize a proposal payload; bytes (the RFC822 draft) ride as base64
        so `ProposalRow.payload['rfc822']` is always bytes in memory."""
        def _norm(value: Any) -> Any:
            if isinstance(value, bytes):
                return {"__bytes64__": base64.b64encode(value).decode()}
            if isinstance(value, dict):
                return {k: _norm(v) for k, v in value.items()}
            if isinstance(value, (list, tuple)):
                return [_norm(v) for v in value]
            return value
        return json.dumps(_norm(payload), sort_keys=True)

    @staticmethod
    def _payload_from_json(text: str) -> dict[str, Any]:
        def _denorm(value: Any) -> Any:
            if isinstance(value, dict):
                if set(value) == {"__bytes64__"}:
                    return base64.b64decode(value["__bytes64__"])
                return {k: _denorm(v) for k, v in value.items()}
            if isinstance(value, list):
                return [_denorm(v) for v in value]
            return value
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return {}
        return _denorm(data) if isinstance(data, dict) else {}

    def add_proposal(self, kind: str, thread_id: int, payload: dict[str, Any],
                     preview: str) -> int:
        """Persist a new proposed action with its exact dry-run preview."""
        self.init_schema()
        self.conn.execute(
            "INSERT INTO proposals(kind, thread_id, payload, preview, status, created_at)"
            " VALUES (?,?,?,?, 'proposed', ?)",
            (kind, thread_id, self._payload_to_json(payload), preview,
             datetime.now(UTC).isoformat(timespec="seconds")))
        self.conn.commit()
        return int(self.conn.execute("SELECT last_insert_rowid()").fetchone()[0])

    def proposal(self, proposal_id: int) -> ProposalRow | None:
        self.init_schema()
        row = self.conn.execute(
            "SELECT id, kind, thread_id, payload, preview, status, approval_hash,"
            " imap_response, created_at, approved_at, executed_at FROM proposals WHERE id=?",
            (proposal_id,)).fetchone()
        if row is None:
            return None
        return ProposalRow(
            id=int(row["id"]), kind=row["kind"],
            thread_id=int(row["thread_id"]) if row["thread_id"] is not None else None,
            payload=self._payload_from_json(row["payload"]), preview=row["preview"],
            status=row["status"], approval_hash=row["approval_hash"],
            imap_response=row["imap_response"], created_at=row["created_at"],
            approved_at=row["approved_at"], executed_at=row["executed_at"])

    def proposals(self, status: str | None = None) -> list[ProposalRow]:
        self.init_schema()
        if status is None:
            rows = self.conn.execute("SELECT id FROM proposals ORDER BY id").fetchall()
        else:
            rows = self.conn.execute(
                "SELECT id FROM proposals WHERE status=? ORDER BY id", (status,)).fetchall()
        out = [self.proposal(int(r["id"])) for r in rows]
        return [p for p in out if p is not None]

    def count_proposals(self, status: str | None = None) -> int:
        self.init_schema()
        if status is None:
            return int(self.conn.execute("SELECT COUNT(*) FROM proposals").fetchone()[0])
        return int(self.conn.execute(
            "SELECT COUNT(*) FROM proposals WHERE status=?", (status,)).fetchone()[0])

    def set_proposal_status(self, proposal_id: int, status: str,
                            approval_hash: str | None = None,
                            imap_response: str | None = None) -> None:
        self.init_schema()
        now = datetime.now(UTC).isoformat(timespec="seconds")
        if status == "approved":
            self.conn.execute(
                "UPDATE proposals SET status=?, approval_hash=?, approved_at=? WHERE id=?",
                (status, approval_hash, now, proposal_id))
        elif status == "executed":
            self.conn.execute(
                "UPDATE proposals SET status=?, executed_at=?, imap_response=? WHERE id=?",
                (status, now, imap_response, proposal_id))
        else:
            self.conn.execute("UPDATE proposals SET status=? WHERE id=?",
                              (status, proposal_id))
        self.conn.commit()

    def update_proposal_payload(self, proposal_id: int, payload: dict[str, Any],
                                preview: str | None = None) -> None:
        """Replace the payload (the user's edit or a re-propose). The tamper
        detector compares the payload digest against the frozen approval hash
        at execution time, so an edit AFTER approval is refused, never run."""
        self.init_schema()
        if preview is None:
            self.conn.execute("UPDATE proposals SET payload=? WHERE id=?",
                              (self._payload_to_json(payload), proposal_id))
        else:
            self.conn.execute("UPDATE proposals SET payload=?, preview=? WHERE id=?",
                              (self._payload_to_json(payload), preview, proposal_id))
        self.conn.commit()

    def claim_execution(self, proposal_id: int) -> bool:
        """I152 (issue #152, the exactly-once claim): ONE conditional update
        moves an approved proposal to 'executing' - the UPDATE's WHERE clause
        is the atomic gate, so two near-simultaneous execute calls cannot both
        pass (SQLite serializes the writes; exactly one rowcount is 1). The
        caller proceeds to the mailbox effect ONLY on True; False means another
        execution claimed it first - refuse, exactly once."""
        self.init_schema()
        cur = self.conn.execute(
            "UPDATE proposals SET status='executing' WHERE id=? AND status='approved'",
            (proposal_id,))
        self.conn.commit()
        return cur.rowcount == 1

    def record_audit(self, kind: str, detail: str) -> None:
        """Every proposal outcome lands here (the store's audit trail)."""
        self.init_schema()
        self.conn.execute(
            "INSERT INTO audit_log(kind, detail, created_at) VALUES (?,?,?)",
            (kind, detail, datetime.now(UTC).isoformat(timespec="seconds")))
        self.conn.commit()

    def audit_entries(self) -> list[tuple[str, str]]:
        self.init_schema()
        rows = self.conn.execute(
            "SELECT kind, detail FROM audit_log ORDER BY id").fetchall()
        return [(r["kind"], r["detail"] or "") for r in rows]

    # ------------------------------------------------------------- S3: sync state
    def meta_set(self, key: str, value: str) -> None:
        self.init_schema()
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        self.conn.commit()

    def meta_set_many(self, pairs: dict[str, str]) -> None:
        """Several meta keys in ONE transaction (I150: two concurrent
        connects must never interleave their writes into a mixed settings
        row - either the whole set lands or none of it does)."""
        self.init_schema()
        with self.conn:
            for key, value in pairs.items():
                self.conn.execute(
                    "INSERT INTO meta(key, value) VALUES (?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value))

    def meta_get(self, key: str) -> str | None:
        self.init_schema()
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return str(row["value"]) if row else None

    def sync_state(self, folder: str) -> dict[str, Any] | None:
        """The folder's incremental-sync state: the UIDVALIDITY it last saw and
        its uid -> {message_id, flags} map (None when never synced)."""
        self.init_schema()
        row = self.conn.execute(
            "SELECT uidvalidity, uid_map, last_sync_at FROM sync_folders WHERE folder=?",
            (folder,)).fetchone()
        if row is None:
            return None
        return {"folder": folder, "uidvalidity": str(row["uidvalidity"]),
                "uid_map": json.loads(row["uid_map"] or "{}"),
                "last_sync_at": row["last_sync_at"]}

    def set_sync_state(self, folder: str, uidvalidity: str,
                       uid_map: dict[str, dict[str, Any]]) -> None:
        self.init_schema()
        now = datetime.now(UTC).isoformat(timespec="seconds")
        self.conn.execute(
            "INSERT INTO sync_folders(folder, uidvalidity, uid_map, last_sync_at) VALUES (?,?,?,?) "
            "ON CONFLICT(folder) DO UPDATE SET uidvalidity=excluded.uidvalidity, "
            "uid_map=excluded.uid_map, last_sync_at=excluded.last_sync_at",
            (folder, uidvalidity, json.dumps(uid_map, sort_keys=True), now))
        self.conn.commit()

    def record_sync_event(self, kind: str, folder: str, uid: int, message_id: str,
                          detail: str = "") -> None:
        self.init_schema()
        self.conn.execute(
            "INSERT INTO sync_events(kind, folder, uid, message_id, detail, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (kind, folder, uid, message_id, detail,
             datetime.now(UTC).isoformat(timespec="seconds")))
        self.conn.commit()

    def sync_events(self) -> list[tuple[str, str, int, str, str]]:
        self.init_schema()
        rows = self.conn.execute(
            "SELECT kind, folder, uid, message_id, detail FROM sync_events ORDER BY id"
        ).fetchall()
        return [(r["kind"], r["folder"] or "", int(r["uid"] or 0), r["message_id"] or "",
                 r["detail"] or "") for r in rows]

    def mailbox_info(self, message_id: str) -> dict[str, Any] | None:
        """Where a synced message lives on the server (folder + uid + flags);
        the label/archive payloads carry this so execution is EXACT (D4)."""
        self.init_schema()
        row = self.conn.execute(
            "SELECT folder, uid, flags, vanished_at FROM message_mailbox WHERE message_id=?",
            (message_id,)).fetchone()
        if row is None:
            return None
        return {"folder": row["folder"], "uid": int(row["uid"]),
                "flags": json.loads(row["flags"] or "[]"), "vanished_at": row["vanished_at"]}

    def set_mailbox_info(self, message_id: str, folder: str, uid: int,
                         flags: list[str]) -> None:
        """Upsert (a fresh sighting clears any vanished marker: the message
        exists again, e.g. it moved folders)."""
        self.init_schema()
        self.conn.execute(
            "INSERT INTO message_mailbox(message_id, folder, uid, flags, vanished_at) "
            "VALUES (?,?,?,?,NULL) "
            "ON CONFLICT(message_id) DO UPDATE SET folder=excluded.folder, "
            "uid=excluded.uid, flags=excluded.flags, vanished_at=NULL",
            (message_id, folder, uid, json.dumps(flags, sort_keys=True)))
        self.conn.commit()

    def mark_mailbox_vanished(self, message_id: str, detail: str = "") -> None:
        self.init_schema()
        self.conn.execute(
            "UPDATE message_mailbox SET vanished_at=? WHERE message_id=?",
            (datetime.now(UTC).isoformat(timespec="seconds") + (f" ({detail})" if detail else ""),
             message_id))
        self.conn.commit()

    def set_proposal_response(self, proposal_id: int, response: str) -> None:
        """Record the last execution outcome (visible in the approvals UI)."""
        self.init_schema()
        self.conn.execute("UPDATE proposals SET imap_response=? WHERE id=?",
                          (response[:400], proposal_id))
        self.conn.commit()
