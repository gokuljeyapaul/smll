"""SQLite + FTS5 storage (D2): messages, threads, triage results.

Threading is header-based (Message-ID / In-Reply-To / References graph): each
message's parent is its own deepest resolvable ancestor header, and the thread key
is the root of that parent chain. A message whose ancestors are all missing starts
its own thread. Dedupe is by Message-ID: a re-import of the same mailbox adds
nothing (UC03's seed).
"""
from __future__ import annotations

import json
import sqlite3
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
        self.conn.execute("PRAGMA journal_mode=WAL")

    def init_schema(self) -> None:
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def table_names(self) -> set[str]:
        rows = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')").fetchall()
        return {r["name"] for r in rows}

    def import_messages(self, msgs: list[ParsedMessage]) -> tuple[int, int, int]:
        """Store + thread the messages; dedupe by Message-ID. Returns (new, dup, threads)."""
        self.init_schema()
        existing = {r[0] for r in self.conn.execute("SELECT message_id FROM messages")}
        fresh = [m for m in msgs if m.message_id and m.message_id not in existing]
        dup = len(msgs) - len(fresh)
        if not fresh:
            n_threads = int(self.conn.execute("SELECT COUNT(*) FROM threads").fetchone()[0])
            return 0, dup, n_threads
        known_ids = {m.message_id for m in fresh}
        keys = _thread_keys(fresh, _parent_of(fresh, known_ids))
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
