"""Unit: the rules baseline (headers, List-Unsubscribe, keywords) classifies
hand-built threads the way classic filters should. Accuracy vs gold is the bench's
job (A03); here we pin the behaviours the design promises."""
from __future__ import annotations

import pytest

from conftest import OWNER_ADDR

pytestmark = pytest.mark.fast

def _msg(mid: str, sender_addr: str, body: str, *, list_unsub: bool = False, subject: str = "S", sender: str = "X"):
    from inboxpilot.mailparse import ParsedMessage
    return ParsedMessage(
        message_id=mid, in_reply_to=None, refs=[], subject=subject, sender=sender, sender_addr=sender_addr,
        recipient=f"Priya Nair <{OWNER_ADDR}>", date="Sat, 01 Jun 2026 09:30:00 +0000", body=body,
        has_list_unsubscribe=list_unsub, precedence="bulk" if list_unsub else None,
        list_id="news.somesender.example" if list_unsub else None, size_bytes=len(body))
def test_rules_newsletter_by_bulk_headers():
    from inboxpilot.triage.rules import classify_thread
    msgs = [_msg("<n0@ledgerweekly.example>", "hello@ledgerweekly.example",
                "This week: three essays worth your coffee and one long interview.", list_unsub=True,
                subject="The Ledger Weekly - Issue #200")]
    bucket, reason = classify_thread(msgs, OWNER_ADDR)
    assert bucket == "newsletter"
    assert reason
def test_rules_promotion_by_unsubscribe_plus_promo_keywords():
    from inboxpilot.triage.rules import classify_thread
    body = "Shop now: 30% off site-wide with code SAVE123. Free shipping over $50. Deal ends Sunday."
    msgs = [_msg("<p0@glowmart.example>", "deals@glowmart.example", body, list_unsub=True,
                 subject="30% off everything - this week only")]
    bucket, reason = classify_thread(msgs, OWNER_ADDR)
    assert bucket == "promotion"
    assert reason
def test_rules_needs_reply_when_last_message_is_a_direct_question():
    from inboxpilot.triage.rules import classify_thread
    msgs = [
        _msg("<q0@bluepeak.example>", "sarah.kim@bluepeak.example", "Could you share the current mockups?"),
        _msg("<q1@alderfinch.example>", OWNER_ADDR, "Sure - attached. The header treatment changed."),
        _msg("<q2@bluepeak.example>", "sarah.kim@bluepeak.example",
             "What do you think about the proposed palette? A one-line answer would unblock us."),
    ]
    bucket, reason = classify_thread(msgs, OWNER_ADDR)
    assert bucket == "needs_reply"
    assert reason
def test_rules_action_when_last_message_sets_a_task_with_a_due_date():
    from inboxpilot.triage.rules import classify_thread
    msgs = [
        _msg("<a0@cormorant.example>", "j.oberon@cormorant.example",
             "Please upload the final versions by Thursday 5pm so the vendor can start."),
    ]
    bucket, reason = classify_thread(msgs, OWNER_ADDR)
    assert bucket == "action"
    assert reason
def test_rules_waiting_when_owner_last_message_defers():
    from inboxpilot.triage.rules import classify_thread
    msgs = [
        _msg("<w0@bluepeak.example>", "sarah.kim@bluepeak.example", "The proofs are with the print vendor."),
        _msg("<w1@alderfinch.example>", OWNER_ADDR, "No rush - waiting on the vendor's response."),
    ]
    bucket, reason = classify_thread(msgs, OWNER_ADDR)
    assert bucket == "waiting"
    assert reason
def test_rules_fyi_when_informational_only():
    from inboxpilot.triage.rules import classify_thread
    msgs = [
        _msg("<f0@bluepeak.example>", "sarah.kim@bluepeak.example",
             "No reply needed - just sharing the final numbers for the Halcyon rebrand for your records."),
    ]
    bucket, reason = classify_thread(msgs, OWNER_ADDR)
    assert bucket == "fyi"
    assert reason
def test_rules_every_demo_thread_gets_a_valid_bucket_and_reason(tmp_path):
    from conftest import DEMO_MBOX
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.triage.rules import classify_thread
    s = Store(tmp_path / "t.sqlite")
    s.init_schema()
    s.import_messages(parse_mbox(DEMO_MBOX))
    for t in s.threads():
        bucket, reason = classify_thread(s.thread_messages(t.id), OWNER_ADDR)
        assert bucket in {"needs_reply", "action", "waiting", "fyi", "newsletter", "promotion"}
        assert reason and len(reason) > 0
