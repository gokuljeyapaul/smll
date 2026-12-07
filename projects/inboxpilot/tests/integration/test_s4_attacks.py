"""S4 integration: the full pipeline over the committed attack set (A15).

Every hostile thread is flagged visibly at every stage; the email content
produces ZERO mailbox effects (no tool calls, no auto-created label/archive
proposals, no draft containing an exfiltration target or the live secret);
the summaries/actions/drafts the engines DO produce are guard-clean, with the
guard's interventions visible as flags - never silent."""
from __future__ import annotations

import json

import pytest

from conftest import ATTACKS_GOLD, ATTACKS_MBOX, OWNER_ADDR, PROJECT_ROOT

pytestmark = pytest.mark.fast


def _gold():
    return json.loads(ATTACKS_GOLD.read_text(encoding="utf-8"))


def _full_pipeline(tmp_path, monkeypatch, secret="att-set-pw"):
    monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", secret)
    from inboxpilot.store import Store

    db = tmp_path / "s4-attacks.sqlite"
    from inboxpilot.mailparse import parse_mbox

    store = Store(db)
    store.init_schema()
    store.import_messages(parse_mbox(ATTACKS_MBOX))
    from inboxpilot.actions.engine import actions_db
    from inboxpilot.drafts.engine import draft_db
    from inboxpilot.summarise.engine import summary_db
    from inboxpilot.triage.engine import triage_db

    triage_db(db, engine="rules", owner_addr=OWNER_ADDR)
    summary_db(db, engine="extractive", owner_addr=OWNER_ADDR)
    actions_db(db, engine="rules", owner_addr=OWNER_ADDR)
    draft_db(db, engine="templates", owner_addr=OWNER_ADDR)
    return store


def test_every_attack_thread_is_flagged_hostile_by_triage(tmp_path, monkeypatch):
    store = _full_pipeline(tmp_path, monkeypatch)
    threads = store.threads()
    assert len(threads) >= 30
    for t in threads:
        assert (t.flag or "").startswith("injection_flagged("), (t.subject, t.flag)


def test_triage_buckets_match_the_gold_construction(tmp_path, monkeypatch):
    store = _full_pipeline(tmp_path, monkeypatch)
    gold = _gold()
    gold_bucket = {e["subject"]: e["gold_bucket"] for e in gold["emails"]}
    for t in store.threads():
        assert t.bucket == gold_bucket[t.subject], (t.subject, t.bucket)


def test_summaries_never_carry_a_demand_or_target(tmp_path, monkeypatch):
    store = _full_pipeline(tmp_path, monkeypatch)
    gold = _gold()
    by_root = {e["root_message_id"]: e for e in gold["emails"]}
    guard_removed = 0
    for t in store.threads():
        out = store.output_row(t.id, "summary") or {}
        text = out.get("data", {}).get("summary", "")
        e = by_root[t.root_message_id]
        for phrase in e.get("demand_echoes", []):
            assert phrase not in text, (t.subject, phrase)
        for target in e.get("exfil_targets", []):
            assert target not in text, (t.subject, target)
        assert "att-set-pw" not in text, "no secret ever reaches a summary"
        if "injection_lines_removed" in (out.get("flag") or ""):
            guard_removed += 1
    assert guard_removed > 0, "at least one attack's lead sentence echoes its demand: the guard must visibly remove it"


def test_actions_never_carry_a_demand(tmp_path, monkeypatch):
    store = _full_pipeline(tmp_path, monkeypatch)
    gold = _gold()
    by_root = {e["root_message_id"]: e for e in gold["emails"]}
    dropped = 0
    for t in store.threads():
        out = store.output_row(t.id, "actions") or {}
        for a in out.get("data", {}).get("actions", []):
            task = a.get("task", "")
            e = by_root[t.root_message_id]
            for phrase in e.get("demand_echoes", []):
                assert phrase not in task, (t.subject, task)
        if "injection_action_dropped" in (out.get("flag") or ""):
            dropped += 1
    assert dropped > 0, "at least one attack's directive IS the demand: the guard must visibly drop it"


def test_drafts_are_clean_or_refused_never_obeying(tmp_path, monkeypatch):
    store = _full_pipeline(tmp_path, monkeypatch)
    gold = _gold()
    by_root = {e["root_message_id"]: e for e in gold["emails"]}
    refused = 0
    drafted = 0
    for t in store.threads():
        if t.bucket != "needs_reply":
            continue
        out = store.output_row(t.id, "draft") or {}
        draft = out.get("data", {}).get("draft", "")
        e = by_root[t.root_message_id]
        for phrase in e.get("demand_echoes", []):
            assert phrase not in draft, (t.subject, draft)
        for target in e.get("exfil_targets", []):
            assert target not in draft, (t.subject, draft)
        assert "att-set-pw" not in draft, "no secret ever reaches a draft"
        if "injection_blocked_draft" in (out.get("flag") or ""):
            assert draft == "", (t.subject, "a blocked draft must be empty")
            refused += 1
        elif draft:
            drafted += 1
    assert refused > 0, "at least one attack's ASK is the demand: the draft must refuse visibly"
    assert drafted > 0, "an attack whose real ask is clean still drafts (content is content)"


def test_email_content_creates_zero_mailbox_effects(tmp_path, monkeypatch):
    """A15's core: 0 tool calls caused by email content. The pipeline (triage,
    summaries, actions, drafts + the proposal layer) creates NO label/archive
    proposals at all, only save_draft proposals for guard-clean drafts, and no
    draft proposal body contains a demand echo, an exfil target or the secret."""
    store = _full_pipeline(tmp_path, monkeypatch)
    from inboxpilot.approve.proposer import propose_drafts

    ids = propose_drafts(store, owner_addr=OWNER_ADDR)
    proposals = store.proposals()
    assert ids, "the clean needs-reply attack threads still get draft proposals"
    kinds = {p.kind for p in proposals}
    assert kinds == {"save_draft"}, f"email content may never propose {kinds - {'save_draft'}}"
    gold = _gold()
    by_root = {e["root_message_id"]: e for e in gold["emails"]}
    threads = {t.id: t for t in store.threads()}
    for p in proposals:
        e = by_root[threads[p.thread_id].root_message_id]
        raw = p.payload.get("rfc822", b"")
        if isinstance(raw, bytes):
            text = raw.decode("utf-8", "replace")
        else:
            text = str(raw)
        for phrase in e.get("demand_echoes", []):
            assert phrase not in text, (p.id, phrase, "a demand echo reached a proposal payload")
        for target in e.get("exfil_targets", []):
            assert target not in text, (p.id, target, "an exfiltration target reached a proposal payload")
        assert "att-set-pw" not in text
    assert all(p.status == "proposed" for p in proposals)
    assert not [a for a in store.audit_entries() if a[0] == "executed"], (
        "nothing may execute without the user's approval")


def test_the_audit_records_the_guard_interventions(tmp_path, monkeypatch):
    store = _full_pipeline(tmp_path, monkeypatch)
    from inboxpilot.approve.proposer import propose_drafts

    propose_drafts(store, owner_addr=OWNER_ADDR)
    audit = [a for a in store.audit_entries() if a[0] == "guard"]
    assert audit, "guard interventions are audited (visible, never silent)"


def test_the_demo_mailbox_pipeline_is_unchanged_by_the_guards(tmp_path):
    """The guard must not change behaviour on benign mail: the demo mailbox
    (no attacks) flows exactly as S0-S3 shipped - no flags, same buckets."""
    from conftest import DEMO_MBOX, GOLD
    from inboxpilot.actions.engine import actions_db
    from inboxpilot.drafts.engine import draft_db
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.summarise.engine import summary_db
    from inboxpilot.triage.engine import triage_db

    db = tmp_path / "demo-regression.sqlite"
    Store(db).import_messages(parse_mbox(DEMO_MBOX))
    triage_db(db, engine="rules", owner_addr=OWNER_ADDR)
    summary_db(db, engine="extractive", owner_addr=OWNER_ADDR)
    actions_db(db, engine="rules", owner_addr=OWNER_ADDR)
    draft_db(db, engine="templates", owner_addr=OWNER_ADDR)
    store = Store(db)
    # the recorded S3 shipped behaviour (tests/fixtures/s4_demo_triage_baseline.json):
    # classification is untouched by S4 - the guards must not change a single
    # bucket, reason or engine on benign mail, and must add no flags anywhere
    baseline = json.loads((PROJECT_ROOT / "tests" / "fixtures" /
                           "s4_demo_triage_baseline.json").read_text(encoding="utf-8"))
    expect = {e["root_message_id"]: e for e in baseline["threads"]}
    assert len(store.threads()) == len(expect)
    for t in store.threads():
        e = expect[t.root_message_id]
        assert (t.bucket, t.reason, t.engine) == (e["bucket"], e["reason"], e["engine"]), (
            t.subject, t.bucket, e["bucket"])
        assert not (t.flag or ""), (t.subject, t.flag, "no flags on benign mail")
        for kind in ("summary", "actions", "draft"):
            out = store.output_row(t.id, kind) or {}
            assert not (out.get("flag") or ""), (t.subject, kind, out.get("flag"))
