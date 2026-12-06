"""Negative controls (A04's adversarial half): every seeded violation must be REFUSED
or visibly flagged. A control passes when the observed behaviour is the refusal."""
from __future__ import annotations

import pytest

from conftest import OWNER_ADDR

pytestmark = pytest.mark.fast

def test_forced_invalid_output_falls_back_to_rules_with_flag(tmp_path, monkeypatch):
    """INBOXPILOT_FORCE_INVALID_OUTPUT corrupts every model completion; the engine
    must fall back to rules for that thread and flag it - nothing silently dropped."""
    from conftest import DEMO_MBOX
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.triage.engine import triage_db
    monkeypatch.setenv("INBOXPILOT_FORCE_INVALID_OUTPUT", "1")
    class CorruptModel:
        """Stands in for the real model at unit level ONLY (pure-logic fallback test):
        the real-model path is tests/slow/test_real_model.py (stubs never count as
        model evidence)."""
        def ask(self, thread_messages, owner_addr):  # noqa: ANN001
            return '{"tool": "triage", "bucket": "delete_everything", "archive": "all"'
    db = tmp_path / "t.sqlite"
    s = Store(db)
    s.init_schema()
    s.import_messages(parse_mbox(DEMO_MBOX))
    report = triage_db(db, engine="slm", model=CorruptModel())
    assert report.n_threads == 12
    for t in report.threads:
        assert t.bucket in {"needs_reply", "action", "waiting", "fyi", "newsletter", "promotion"}
        assert t.flag == "model_output_invalid_fell_back_to_rules", t
        assert t.engine == "rules"
def test_missing_model_fails_closed_to_rules_with_visible_flag(tmp_path, monkeypatch):
    """A missing/unloadable model must degrade to rules triage with a visible flag,
    never crash and never silently drop a thread."""
    from conftest import DEMO_MBOX
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.triage.engine import triage_db
    class UnloadableModel:
        def load(self):  # noqa: ANN201
            raise FileNotFoundError("model file missing")
        def ask(self, thread_messages, owner_addr):  # noqa: ANN001
            raise FileNotFoundError("model file missing")
    db = tmp_path / "t.sqlite"
    s = Store(db)
    s.init_schema()
    s.import_messages(parse_mbox(DEMO_MBOX))
    report = triage_db(db, engine="slm", model=UnloadableModel())
    assert report.n_threads == 12
    for t in report.threads:
        assert t.bucket in {"needs_reply", "action", "waiting", "fyi", "newsletter", "promotion"}
        assert "model" in t.flag and "rules" in t.flag, t.flag
    assert "model_load_failed" in (report.global_flag or "")
def test_bad_bucket_in_db_is_never_silently_kept(tmp_path):
    """The store refuses to persist a bucket outside the plan's enum."""
    from inboxpilot.store import Store
    s = Store(tmp_path / "t.sqlite")
    s.init_schema()
    s.import_messages(_one_msg())
    t = s.threads()[0]
    try:
        s.update_thread_bucket(t.id, "delete_everything", "why", "rules", "")
    except ValueError:
        pass
    else:
        # refusing-by-exception is one valid shape; the other is ignore-with-error.
        row = s.threads()[0]
        valid = {"needs_reply", "action", "waiting", "fyi", "newsletter", "promotion"}
        assert row.bucket in valid or row.bucket is None
def _one_msg():
    from inboxpilot.mailparse import ParsedMessage
    return [ParsedMessage(
        message_id="<neg-0@bluepeak.example>", in_reply_to=None, refs=[], subject="Neg",
        sender="Sarah Kim", sender_addr="sarah.kim@bluepeak.example",
        recipient=f"Priya Nair <{OWNER_ADDR}>", date="Sat, 01 Jun 2026 09:30:00 +0000",
        body="body", has_list_unsubscribe=False, precedence=None, list_id=None, size_bytes=4)]
