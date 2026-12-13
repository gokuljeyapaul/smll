"""I184: sync triages new mail with the manifest's default engine, the cascade.

Found by the PR #185 validation pass: sync loaded a model only for
default_engine == 'slm', so once the machine set the default to 'cascade'
every newly synced thread was bucketed by plain rules and the model was
never asked. These gates hold the wiring: confident threads take the rules
decision, the residue goes to the model's label-first ask, the model is
loaded only when a residue thread needs it, and a model that cannot load
degrades to rules with a visible flag. The model is stubbed: stubs prove
routing only, never model behaviour.
"""
from __future__ import annotations

import json

import pytest

from conftest import OWNER_ADDR

pytestmark = pytest.mark.fast


def _mk(mid: str, sender_addr: str, subject: str, body: str, bulk: bool = False):
    from inboxpilot.mailparse import ParsedMessage

    return ParsedMessage(
        message_id=mid, in_reply_to=None, refs=[], subject=subject,
        sender=f"Ann Example <{sender_addr}>", sender_addr=sender_addr,
        recipient=f"Priya Nair <{OWNER_ADDR}>", date="Fri, 10 Jul 2026 09:30:00 +0000",
        body=body, has_list_unsubscribe=bulk)


class _LabelStub:
    def __init__(self) -> None:
        self.label_asks = 0
        self.full_asks = 0
        self.last_label_raw = ""

    def ask(self, messages, owner_addr):  # noqa: ANN001
        self.full_asks += 1
        return '{"tool": "triage", "bucket": "fyi", "reason": "full ask"}'

    def ask_label(self, messages, owner_addr):  # noqa: ANN001
        from inboxpilot.triage.llm import LABEL_REASON_TEMPLATE

        self.label_asks += 1
        self.last_label_raw = '{"tool": "triage", "bucket": "action"}'
        return json.dumps({"tool": "triage", "bucket": "action",
                           "reason": LABEL_REASON_TEMPLATE.format(bucket="action")})


def _store(tmp_path, msgs):
    from inboxpilot.store import Store

    store = Store(tmp_path / "s.sqlite")
    store.import_messages(msgs)
    return store


CONFIDENT = _mk("<n1@b.example>", "news@b.example", "Weekly digest",
                "This week in tooling. Unsubscribe here.", bulk=True)
RESIDUE = _mk("<f1@b.example>", "x@b.example", "FYI",
              "Hi Priya,\n\nSharing the notes from the meetup.\n\nAnn")


def _patch(monkeypatch, loader):
    from inboxpilot import sync

    manifest = dict(sync.load_manifest())
    manifest["default_engine"] = "cascade"
    monkeypatch.setattr(sync, "load_manifest", lambda: manifest)
    monkeypatch.setattr(sync, "_load_triage_model", loader, raising=False)


def test_sync_sends_the_residue_to_the_model_under_the_cascade_default(tmp_path, monkeypatch):
    from inboxpilot import sync

    stub = _LabelStub()
    loads = []
    _patch(monkeypatch, lambda: loads.append(1) or stub)
    store = _store(tmp_path, [CONFIDENT, RESIDUE])
    ids = [t.id for t in store.threads()]
    assert sync._triage_new_threads(store, ids, OWNER_ADDR) == 2
    by_subject = {t.subject: t for t in store.threads()}
    assert by_subject["Weekly digest"].engine == "rules"
    assert by_subject["Weekly digest"].bucket == "newsletter"
    assert by_subject["FYI"].engine == "slm", "the residue thread must reach the model"
    assert by_subject["FYI"].bucket == "action"
    assert (stub.label_asks, stub.full_asks) == (1, 0), "the residue asks label-first"
    assert loads == [1], "the model is loaded once per sync run"


def test_sync_does_not_load_the_model_when_the_rules_are_sure(tmp_path, monkeypatch):
    from inboxpilot import sync

    loads = []
    _patch(monkeypatch, lambda: loads.append(1) or _LabelStub())
    store = _store(tmp_path, [CONFIDENT])
    sync._triage_new_threads(store, [t.id for t in store.threads()], OWNER_ADDR)
    assert loads == [], "no residue thread -> the model is never loaded"
    assert store.threads()[0].engine == "rules"


def test_sync_degrades_to_rules_visibly_when_the_model_cannot_load(tmp_path, monkeypatch):
    from inboxpilot import sync

    _patch(monkeypatch, lambda: None)
    store = _store(tmp_path, [RESIDUE])
    sync._triage_new_threads(store, [t.id for t in store.threads()], OWNER_ADDR)
    t = store.threads()[0]
    assert t.engine == "rules"
    assert "model_load_failed" in (t.flag or ""), "the fallback must be flagged, never silent"
