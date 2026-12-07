"""S6 slow (real pinned model, CI-budget subset): A19's real-model row - after
sync, the PINNED SLM's own asks (triage, summary, draft) run with the network
fully cut: local llama.cpp inference needs zero network requests. The subset
stays inside D1's CI budget (the corpus is 12 messages / 10 threads; this
test asks triage x2, summary x2, draft x1)."""
from __future__ import annotations

import importlib.util
import os

import pytest

from conftest import MANIFEST, MODELS_DIR

pytestmark = pytest.mark.slow


def _model_file() -> str:
    manifest = __import__("json").loads(MANIFEST.read_text(encoding="utf-8"))
    agent = manifest["roles"]["agent"]
    return str(MODELS_DIR / agent["file"])


def test_s6_real_model_asks_stay_offline_after_sync(tmp_path, monkeypatch, imap_conn_factory):
    assert importlib.util.find_spec("inboxpilot.briefing") is not None, \
        "the briefing module is committed (RED on the missing behaviour)"
    assert os.path.isfile(_model_file()), f"pinned model missing at {_model_file()} (setup.sh fetches it)"
    import socket

    from inboxpilot.store import Store
    from inboxpilot.sync import sync_mailbox

    db = tmp_path / "s6-slow-offline.sqlite"
    store = Store(db)
    store.init_schema()
    report = sync_mailbox(store, conn_factory=imap_conn_factory)
    assert report.new > 0, "the corpus synced (the fetch - network allowed)"

    # THE NETWORK IS NOW FULLY CUT: the pinned SLM must ask with zero requests
    class _NoNetwork(socket.socket):
        def __init__(self, *a, **kw):  # noqa: ANN002, ANN003
            raise AssertionError("network access attempted while offline guard is active")

    monkeypatch.setattr(socket, "socket", _NoNetwork)
    monkeypatch.setattr(socket, "create_connection",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            AssertionError("network access attempted")))
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            AssertionError("network access attempted")))

    from inboxpilot.actions.engine import actions_db
    from inboxpilot.briefing import briefing_text
    from inboxpilot.drafts.engine import draft_db
    from inboxpilot.summarise.engine import summary_db
    from inboxpilot.triage.engine import triage_db

    # the shipped deterministic engines first (the offline default path)
    triage_db(db, engine="default")
    summary_db(db, engine="default")
    actions_db(db, engine="default")

    # then the pinned SLM's own asks - local CPU inference, zero requests
    t_rep = triage_db(db, engine="slm", limit=2, timeout_per_thread=300)
    assert t_rep.n_threads == 2, f"two real-model triage asks ran offline: {t_rep}"
    s_rep = summary_db(db, engine="default", limit=1, timeout_per_thread=300)  # default stays shipped
    slm_summary = summary_db(db, engine="slm", limit=1, timeout_per_thread=300)
    assert slm_summary.n_threads >= 1, "a real-model summary ask ran offline"
    for row in slm_summary.threads:
        assert row.engine in ("slm", "extractive"), row
        if row.engine == "extractive":
            assert row.flag, "a fallback is always flagged, never silent"
    d_rep = draft_db(db, engine="slm", limit=1, timeout_per_thread=300)
    assert d_rep.n_threads <= 1, "at most one needs-reply thread drafted in the subset"
    for row in d_rep.threads:
        assert row.engine in ("slm", "templates"), row
        if row.engine == "templates":
            assert row.flag, "a fallback is always flagged, never silent"
    assert s_rep.n_threads == 1
    # the briefing composes offline over the SLM-processed store
    text = briefing_text(db)
    assert "Needs your reply" in text or "Deadlines" in text, \
        "the briefing read the store after the SLM asks, offline"
