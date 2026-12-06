"""S1 unit: corrections persist in the store and pre-empt both triage engines for
that sender/topic (A07) - user ground truth outranks the model, visibly."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from conftest import OWNER_ADDR

pytestmark = pytest.mark.fast


def _mk(mid: str, sender_addr: str, subject: str, body: str, sender_name: str = "Ann Example"):
    from inboxpilot.mailparse import ParsedMessage

    return ParsedMessage(
        message_id=mid, in_reply_to=None, refs=[], subject=subject,
        sender=f"{sender_name} <{sender_addr}>", sender_addr=sender_addr,
        recipient=f"Priya Nair <{OWNER_ADDR}>",
        date="Fri, 10 Jul 2026 09:30:00 +0000", body=body)


def _store_with_two_threads(tmp_path, sender_addr="x@client.example"):
    from inboxpilot.store import Store

    store = Store(tmp_path / "c.sqlite")
    store.import_messages([
        _mk("<t1-0@client.example>", sender_addr, "Contract review",
            "Hi Priya,\n\nCan you review the contract before we send it?\n\nAnn"),
        _mk("<t2-0@client.example>", sender_addr, "Invoice question",
            "Hi Priya,\n\nDo you have the updated invoice? A quick reply would help.\n\nAnn"),
    ])
    return store


def test_correction_roundtrip_and_lookup(tmp_path):
    store = _store_with_two_threads(tmp_path)
    store.record_correction("sender", "x@client.example", "newsletter")
    hit = store.correction_for(sender_addr="x@client.example", subject="Contract review")
    assert hit is not None and hit["bucket"] == "newsletter"
    assert store.correction_for(sender_addr="other@y.example", subject="Contract review") is None
    store.record_correction("topic", "invoice", "fyi")
    hit = store.correction_for(sender_addr="zzz@z.example", subject="The invoice thread")
    assert hit is not None and hit["bucket"] == "fyi"


def test_correction_preempts_triage_for_that_sender(tmp_path):
    store = _store_with_two_threads(tmp_path)
    store.record_correction("sender", "x@client.example", "newsletter")
    from inboxpilot.triage.engine import triage_thread

    rows = [triage_thread(store, t, store.thread_messages(t.id), engine="rules",
                          owner_addr=OWNER_ADDR) for t in store.threads()]
    assert len(rows) == 2
    for r in rows:
        assert r["bucket"] == "newsletter", r
        assert r["engine"] == "corrections", r
        assert "correction" in r["reason"].lower(), r


def test_correction_bucket_is_enum_validated(tmp_path):
    store = _store_with_two_threads(tmp_path)
    with pytest.raises(ValueError):
        store.record_correction("sender", "x@client.example", "not-a-bucket")


def test_uncorrected_triage_is_unchanged(tmp_path):
    """No corrections -> the S0 behaviour is untouched (regression guard)."""
    store = _store_with_two_threads(tmp_path)
    from inboxpilot.triage.engine import triage_thread

    r = triage_thread(store, store.threads()[0], store.thread_messages(1),
                      engine="rules", owner_addr=OWNER_ADDR)
    assert r["engine"] == "rules" and r["bucket"] in (
        "needs_reply", "action", "waiting", "fyi", "newsletter", "promotion")
    assert datetime.now(UTC).year >= 2026  # sanity: the fixture clock is 2026
