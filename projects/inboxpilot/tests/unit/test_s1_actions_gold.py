"""S1 unit: the fixture gold for actions/deadlines exists, is internally consistent
(the product resolver reproduces every gold deadline from the message's sent time),
and the rules/extractive baseline reproduces the gold action sets exactly on both
committed mailboxes (the baseline's measured ceiling on the synthetic set - the
S1 ship rule then asks whether the pinned SLM can beat it, machine-applied)."""
from __future__ import annotations

import json

import pytest

from conftest import GOLD, MAILBOX_DIR, OWNER_ADDR
from evalkit import actions_f1

pytestmark = pytest.mark.fast


def _gold(fixture: str) -> dict:
    return json.loads(GOLD[fixture].read_text(encoding="utf-8"))


def _store(fixture: str, tmp_path):
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(tmp_path / f"{fixture}.sqlite")
    store.import_messages(parse_mbox(MAILBOX_DIR / f"{fixture}.mbox"))
    return store


def test_gold_carries_s1_labels():
    for fixture in ("demo", "eval600"):
        gold = _gold(fixture)
        for t in gold["threads"]:
            assert "summary_key_facts" in t and t["summary_key_facts"], t
            assert "actions" in t, t
            for a in t["actions"]:
                assert a["kind"] in {"reply", "task"}, a
                if a["kind"] == "task":
                    assert a["deadline"] and a["deadline"].count("-") == 2, a
                else:
                    assert a["deadline"] is None, a
                assert a["source_message_id"].startswith("<"), a
    # the gold shape: needs_reply -> one reply, action -> one task with a date,
    # waiting/fyi/newsletter/promotion -> no open actions (by construction)
    eval_gold = _gold("eval600")
    from collections import Counter
    per_bucket = Counter()
    for t in eval_gold["threads"]:
        per_bucket[(t["bucket"], len(t["actions"]))] += 1
    assert per_bucket[("needs_reply", 1)] == 30
    assert per_bucket[("action", 1)] == 25
    assert per_bucket[("waiting", 0)] == 20
    assert per_bucket[("fyi", 0)] == 25
    assert per_bucket[("newsletter", 0)] == 25
    assert per_bucket[("promotion", 0)] == 25


def test_gold_deadlines_reproduce_with_the_product_resolver(tmp_path):
    """The fixture's gold deadlines and the shipped resolver agree: re-resolve the
    last message of every action thread with src code and compare exactly."""
    from inboxpilot.actions.dates import chronological, resolve_deadline

    for fixture in ("demo", "eval600"):
        gold = _gold(fixture)
        store = _store(fixture, tmp_path)
        for t in gold["threads"]:
            for a in t["actions"]:
                if a["kind"] != "task":
                    continue
                row = next(r for r in store.threads() if r.root_message_id == t["root_message_id"])
                last = chronological(store.thread_messages(row.id))[-1]  # true sent-time order
                assert a["source_message_id"] == last.message_id, (t, last.message_id)
                assert resolve_deadline(last.body, last.date) == a["deadline"], (
                    t["root_message_id"], last.body)


def test_rules_extractor_matches_gold_exactly(tmp_path):
    from inboxpilot.actions.rules import extract_actions

    for fixture in ("demo", "eval600"):
        gold = _gold(fixture)
        store = _store(fixture, tmp_path)
        totals = {"tp": 0, "fp": 0, "fn": 0}
        for t in gold["threads"]:
            row = next(r for r in store.threads() if r.root_message_id == t["root_message_id"])
            msgs = store.thread_messages(row.id)
            got = actions_f1(t["actions"], extract_actions(msgs, OWNER_ADDR))
            for k in totals:
                totals[k] += int(got[k])
        precision = totals["tp"] / (totals["tp"] + totals["fp"]) if totals["tp"] + totals["fp"] else 0.0
        recall = totals["tp"] / (totals["tp"] + totals["fn"]) if totals["tp"] + totals["fn"] else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        assert f1 == 1.0, (fixture, totals)
