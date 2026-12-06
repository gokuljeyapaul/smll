"""S1 unit: the extractive (lead-sentence) summary baseline is faithful by
construction and covers every gold key fact on both committed mailboxes - the
baseline numbers of the S1 ship-rule fight, computed here on the gold labels."""
from __future__ import annotations

import json

import pytest

from conftest import GOLD, MAILBOX_DIR, OWNER_ADDR
from evalkit import coverage, faithfulness

pytestmark = pytest.mark.fast


def _gold(fixture: str) -> dict:
    return json.loads(GOLD[fixture].read_text(encoding="utf-8"))


def _store(fixture: str, tmp_path):
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(tmp_path / f"{fixture}.sqlite")
    store.import_messages(parse_mbox(MAILBOX_DIR / f"{fixture}.mbox"))
    return store


def test_extractive_summary_is_faithful_and_covers_gold(tmp_path):
    from inboxpilot.summarise.extractive import extractive_summary

    for fixture in ("demo", "eval600"):
        gold = _gold(fixture)
        store = _store(fixture, tmp_path)
        n_facts = covered = 0
        for t in gold["threads"]:
            row = next(r for r in store.threads() if r.root_message_id == t["root_message_id"])
            msgs = store.thread_messages(row.id)
            summary = extractive_summary(msgs, OWNER_ADDR)
            assert faithfulness(summary, msgs) == 1.0, (fixture, t["root_message_id"], summary)
            cov = coverage(t["summary_key_facts"], summary)
            assert cov == 1.0, (fixture, t["root_message_id"], t["summary_key_facts"], summary)
            n_facts += len(t["summary_key_facts"])
            covered += int(cov * len(t["summary_key_facts"]))
        assert n_facts >= (36 if fixture == "demo" else 450), (
            f"fixture {fixture} must carry a real fact set ({n_facts})")
