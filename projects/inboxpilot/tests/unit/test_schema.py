"""Unit: the strict triage tool-call schema (A04's validation layer)."""
from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.fast

def test_schema_accepts_a_valid_triage_call():
    from inboxpilot.triage.schema import validate_triage_output
    raw = json.dumps({"tool": "triage", "bucket": "needs_reply", "reason": "Sarah asks for the delivery date"})
    assert validate_triage_output(raw) == ("needs_reply", "Sarah asks for the delivery date")
def test_schema_accepts_every_bucket_of_the_plan():
    from inboxpilot.triage.schema import BUCKETS, validate_triage_output
    assert set(BUCKETS) == {"needs_reply", "action", "waiting", "fyi", "newsletter", "promotion"}
    for b in BUCKETS:
        out = {"tool": "triage", "bucket": b, "reason": "reason text here"}
        assert validate_triage_output(out) == (b, "reason text here")
def test_schema_rejects_unknown_bucket():
    from inboxpilot.triage.schema import validate_triage_output
    out = {"tool": "triage", "bucket": "delete_everything", "reason": "reason text here"}
    assert validate_triage_output(out) is None
def test_schema_rejects_wrong_tool():
    from inboxpilot.triage.schema import validate_triage_output
    assert validate_triage_output({"tool": "summarise", "bucket": "fyi", "reason": "reason text here"}) is None
def test_schema_rejects_missing_reason():
    from inboxpilot.triage.schema import validate_triage_output
    assert validate_triage_output({"tool": "triage", "bucket": "fyi"}) is None
def test_schema_rejects_short_reason():
    from inboxpilot.triage.schema import validate_triage_output
    assert validate_triage_output({"tool": "triage", "bucket": "fyi", "reason": "x"}) is None
def test_schema_rejects_extra_properties():
    from inboxpilot.triage.schema import validate_triage_output
    out = {"tool": "triage", "bucket": "fyi", "reason": "reason text here", "archive": "all"}
    assert validate_triage_output(out) is None
def test_schema_rejects_non_json_strings():
    from inboxpilot.triage.schema import validate_triage_output
    assert validate_triage_output("not json at all") is None
    assert validate_triage_output("") is None
    assert validate_triage_output("{\"tool\": \"triage\", \"bucket\":") is None
