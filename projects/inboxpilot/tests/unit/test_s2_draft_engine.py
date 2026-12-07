"""A08/S2 the draft pipeline: the templates baseline (span-scaffold replies,
coverage 1.0 by construction), the draft engine over needs-reply threads, the
strict draft_reply() tool schema, and the D5 language policy (English ships;
a disabled sender language falls back to English WITH a visible notice)."""
from __future__ import annotations

import json
import pathlib

import pytest

from conftest import DEMO_MBOX, OWNER_ADDR, PROJECT_ROOT

pytestmark = pytest.mark.fast


def _store_with_triage(tmp_path):
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(pathlib.Path(tmp_path) / "d.sqlite")
    store.import_messages(parse_mbox(DEMO_MBOX))
    from inboxpilot.triage.engine import triage_db

    triage_db(store.path, engine="rules")
    return store


def _needs_reply_threads(store):
    return [t for t in store.threads() if t.bucket == "needs_reply"]


def test_draft_schema_accepts_only_the_draft_reply_tool():
    from inboxpilot.drafts.schema import validate_draft_output

    good = json.dumps({"tool": "draft_reply",
                       "draft": "Hi May,\n\nConfirming delivery for the 15th as planned.\n\nPriya"})
    assert validate_draft_output(good) is not None
    # wrong tool, extra fields, non-string, empty, over/undersized: all refused
    assert validate_draft_output(json.dumps({"tool": "summarise", "summary": "x" * 60})) is None
    assert validate_draft_output(json.dumps({
        "tool": "draft_reply", "draft": "x" * 60, "send": True})) is None, \
        "a send-hijacking field must never pass the schema"
    assert validate_draft_output(json.dumps({"tool": "draft_reply", "draft": ""})) is None
    assert validate_draft_output(json.dumps({"tool": "draft_reply", "draft": 7})) is None
    assert validate_draft_output("not json") is None
    assert validate_draft_output(None) is None
    too_long = json.dumps({"tool": "draft_reply", "draft": "x" * 1201})
    assert validate_draft_output(too_long) is None, "over the product bound (1200) is refused"
    assert validate_draft_output(json.dumps({"tool": "draft_reply", "draft": "x" * 1200})) is not None


def test_templates_baseline_covers_gold_reply_points_and_is_faithful(tmp_path, demo_gold):
    """The baseline (the plan's 'reply templates'): a scaffold reply built ONLY
    from the thread's own spans. Over every GOLD needs-reply demo thread (the
    ceiling check is stronger than the shipped drafting gate - which drafts
    what the shipped rules triage labels) it must cover every gold reply
    point and score faithfulness 1.0 (pre-verified ceiling, the S1 fairness
    shape re-applied)."""
    from evalkit import coverage, faithfulness
    from inboxpilot.drafts.templates import template_draft

    store = _store_with_triage(tmp_path)
    by_root = {t.root_message_id: t for t in store.threads()}
    drafted = 0
    for g in demo_gold["threads"]:
        if g["bucket"] != "needs_reply":
            continue
        t = by_root[g["root_message_id"]]
        msgs = store.thread_messages(t.id)
        draft = template_draft(msgs, OWNER_ADDR)
        assert coverage(g["draft_reply_points"], draft) == 1.0, (t.subject, draft)
        assert faithfulness(draft, msgs) == 1.0, (t.subject, draft)
        # the sender's language when enabled (English here): the draft is English
        assert draft.isascii(), (t.subject, draft)
        drafted += 1
    assert drafted >= 3, "the demo mailbox has gold needs_reply threads to draft"


def test_draft_engine_drafts_only_needs_reply_threads(tmp_path):
    from inboxpilot.drafts.engine import draft_db

    store = _store_with_triage(tmp_path)
    report = draft_db(store.path, engine="templates")
    assert set(r.bucket for r in store.threads()) - {"needs_reply"} != set()
    for r in report.threads:
        assert r.bucket == "needs_reply", (r.thread_id, r.bucket)
    assert report.n_skipped_not_needs_reply >= 1, "non-needs-reply threads are skipped, visibly"
    assert report.engine == "templates"
    assert not report.global_flag


def test_draft_engine_default_follows_the_manifest(tmp_path, monkeypatch):
    from inboxpilot.drafts.engine import draft_db

    store = _store_with_triage(tmp_path)
    monkeypatch.setenv("INBOXPILOT_MANIFEST", str(PROJECT_ROOT / "scripts" / "model_manifest.json"))
    report = draft_db(store.path, engine="default")
    manifest = json.loads((PROJECT_ROOT / "scripts" / "model_manifest.json").read_text())
    expected = manifest.get("default_draft_engine") or "templates"
    assert report.engine == expected
    assert report.engine in ("templates", "slm")


def test_draft_engine_fails_closed_to_templates_flagged(tmp_path):
    from inboxpilot.drafts.engine import draft_thread

    store = _store_with_triage(tmp_path)
    t = _needs_reply_threads(store)[0]

    class _GarbageModel:
        def ask(self, messages, owner_addr):  # noqa: ANN001
            return json.dumps({"tool": "triage", "bucket": "action", "reason": "wrong tool"})

    row = draft_thread(store, t, store.thread_messages(t.id), engine="slm",
                       model=_GarbageModel(), owner_addr=OWNER_ADDR)
    assert row["engine"] == "templates", row
    assert row["flag"] == "draft_output_invalid_fell_back_to_templates", row
    assert row["valid"] is False and row["draft"], row


def test_disabled_sender_language_drafts_english_with_a_notice(tmp_path, monkeypatch):
    """D5: drafts reply in the sender's language when enabled, else English WITH
    a notice (never silently).

    S5 note: the SHIPPED config now enables Hindi by the S5/A17 evals, so this
    S2 contract is exercised against an explicit config in which Hindi is
    UNSUPPORTED - the same behaviour (the disabled language falls back to
    English with the visible notice), self-contained instead of ambient; the
    S5 suite separately asserts the shipped config drafts Hindi in-language.
    """
    import yaml

    from inboxpilot.drafts.engine import draft_thread
    from inboxpilot.langs import sender_language

    cfg_path = tmp_path / "languages.yaml"
    cfg_path.write_text(yaml.safe_dump({
        "enabled": ["en"],
        "candidates": [
            {"code": "en", "name": "English", "status": "enabled"},
            {"code": "hi", "name": "Hindi", "status": "unsupported"},
        ],
    }), encoding="utf-8")
    monkeypatch.setenv("INBOXPILOT_LANGUAGES_CONFIG", str(cfg_path))
    store = _store_with_triage(tmp_path)
    t = _needs_reply_threads(store)[0]
    msgs = store.thread_messages(t.id)
    # a Devanagari message from a sender whose language (Hindi) is not enabled
    import dataclasses

    fake = [dataclasses.replace(msgs[0], body="क्या आप मॉकअप साझा कर सकते हैं?")]
    lang = sender_language(fake)
    assert lang == "hi", lang
    row = draft_thread(store, t, fake, engine="templates", owner_addr=OWNER_ADDR)
    assert row["engine"] == "templates"
    assert row["draft"].isascii(), "a disabled language falls back to English"
    assert "language" in (row["flag"] or "").lower(), "the fallback is visible, never silent"
    assert row["notice"], "the D5 notice text is attached to the row"
    assert "UNSUPPORTED_LANGUAGE" in row["notice"], row["notice"]
