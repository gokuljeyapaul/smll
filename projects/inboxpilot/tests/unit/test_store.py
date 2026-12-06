"""Unit: SQLite + FTS5 store, mbox parsing and header-based threading (A02's core)."""
from __future__ import annotations

import json

import pytest

from conftest import DEMO_MBOX, GOLD

pytestmark = pytest.mark.fast

def test_store_schema_has_messages_threads_and_fts5(tmp_path):
    from inboxpilot.store import Store
    s = Store(tmp_path / "t.sqlite")
    s.init_schema()
    names = s.table_names()
    assert {"messages", "threads", "messages_fts"} <= names
def test_fts5_search_finds_imported_body(tmp_path):
    from inboxpilot.store import Store
    s = Store(tmp_path / "t.sqlite")
    s.init_schema()
    s.import_messages(_fake_thread_msgs(body_words="the mockups need a second pass"))
    assert len(s.fts_search("mockups")) == 2  # both messages carry the term
    assert s.fts_search("zzz-no-such-token") == []
def test_import_demo_mbox_counts_match_gold(tmp_path):
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    gold = json.loads(GOLD["demo"].read_text(encoding="utf-8"))
    msgs = parse_mbox(DEMO_MBOX)
    assert len(msgs) == gold["n_messages"]
    s = Store(tmp_path / "t.sqlite")
    s.init_schema()
    n_new, n_dup, n_threads = s.import_messages(msgs)
    assert (n_new, n_dup, n_threads) == (gold["n_messages"], 0, gold["n_threads"])
    assert s.counts() == (gold["n_messages"], gold["n_threads"])
def test_import_dedupes_repeated_message_ids(tmp_path):
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    gold = json.loads(GOLD["demo"].read_text(encoding="utf-8"))
    msgs = parse_mbox(DEMO_MBOX)
    s = Store(tmp_path / "t.sqlite")
    s.init_schema()
    s.import_messages(msgs)
    n_new, n_dup, n_threads = s.import_messages(msgs)
    assert (n_new, n_dup, n_threads) == (0, gold["n_messages"], gold["n_threads"])
    assert s.counts() == (gold["n_messages"], gold["n_threads"])
def test_thread_roots_and_counts_match_gold(tmp_path):
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    gold = json.loads(GOLD["demo"].read_text(encoding="utf-8"))
    s = Store(tmp_path / "t.sqlite")
    s.init_schema()
    s.import_messages(parse_mbox(DEMO_MBOX))
    threads = s.threads()
    assert len(threads) == len(gold["threads"])
    by_root = {t.root_message_id: t for t in threads}
    for g in gold["threads"]:
        t = by_root[g["root_message_id"]]
        assert t.n_messages == g["n_messages"]
        assert t.subject == g["subject"]
def test_thread_bucket_roundtrip(tmp_path):
    from inboxpilot.store import Store
    s = Store(tmp_path / "t.sqlite")
    s.init_schema()
    # a hand-built thread so no parser is involved: id, bucket, reason, engine, flag
    s.import_messages(_fake_thread_msgs())
    t = s.threads()[0]
    s.update_thread_bucket(t.id, "needs_reply", "hand-set reason", "rules", "")
    row = s.threads()[0]
    assert (row.bucket, row.reason, row.engine, row.flag) == ("needs_reply", "hand-set reason", "rules", "")
def _fake_thread_msgs(body_words: str = "first") -> list:
    from inboxpilot.mailparse import ParsedMessage
    def mk(mid: str, body: str, sender: str = "dan@alderfinch.example") -> ParsedMessage:
        return ParsedMessage(
            message_id=mid, in_reply_to=None, refs=[],
            subject="Fake thread", sender="Dan Okafor", sender_addr=sender,
            recipient="Priya Nair <priya@alderfinch.example>", date="Sat, 01 Jun 2026 09:30:00 +0000",
            body=body, has_list_unsubscribe=False, precedence=None, list_id=None, size_bytes=len(body))
    return [mk("<t1-0@alderfinch.example>", body_words),
            mk("<t1-1@alderfinch.example>", "second " + body_words)]
def test_parsed_message_shape():
    from inboxpilot.mailparse import parse_mbox
    msgs = parse_mbox(DEMO_MBOX)
    m = msgs[0]
    for field in ("message_id", "in_reply_to", "refs", "subject", "sender", "sender_addr",
                  "recipient", "date", "body", "has_list_unsubscribe", "precedence", "list_id",
                  "size_bytes"):
        assert hasattr(m, field), f"ParsedMessage missing {field}"
    assert m.message_id.startswith("<") and "@" in m.message_id
    assert len(m.body) > 0
