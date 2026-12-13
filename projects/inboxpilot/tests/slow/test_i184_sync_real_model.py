"""I184 slow (real pinned model): sync triages new mail with the shipped
default, the cascade. The rules decide the threads they are sure of; the
residue goes to the pinned model's label-first ask through the real
llama.cpp runtime. The corpus is 12 messages / 10 threads, inside the CI
budget."""
from __future__ import annotations

import json
import os

import pytest

from conftest import MANIFEST, MODELS_DIR

pytestmark = pytest.mark.slow


def test_sync_runs_the_cascade_with_the_real_model(tmp_path, imap_conn_factory):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert manifest["default_engine"] == "cascade", "the measured default this test exercises"
    model_file = MODELS_DIR / manifest["roles"]["agent"]["file"]
    assert os.path.isfile(model_file), f"pinned model missing at {model_file} (setup.sh fetches it)"

    from inboxpilot.config import cascade_threshold
    from inboxpilot.langs import sender_language
    from inboxpilot.store import Store
    from inboxpilot.sync import sync_mailbox
    from inboxpilot.triage.rules import classify_thread_confidence

    store = Store(tmp_path / "i184-sync.sqlite")
    store.init_schema()
    report = sync_mailbox(store, conn_factory=imap_conn_factory)
    assert report.new > 0

    thr = cascade_threshold()
    residue = 0
    for t in store.threads():
        msgs = store.thread_messages(t.id)
        _, _, confidence = classify_thread_confidence(msgs, "priya@alderfinch.example")
        assert t.bucket, f"every synced thread is triaged: {t.subject!r}"
        assert "model_load_failed" not in (t.flag or ""), "the real model loaded"
        if confidence >= thr or sender_language(msgs) != "en":
            assert t.engine == "rules", (t.subject, t.engine)
        else:
            residue += 1
            # the model answered, or its output was refused and the rules
            # decision shipped with a visible flag - never a silent fallback
            assert t.engine == "slm" or (t.engine == "rules" and t.flag), (t.subject, t.engine, t.flag)
    assert residue > 0, "the corpus has threads the rules are unsure of, so the model was asked"
