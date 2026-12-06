"""S2 negative controls: fail-closed refusals on the new surfaces, all visible,
all with expected-vs-observed exit codes (the S0/S1 discipline)."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

from conftest import DEMO_MBOX, OWNER_ADDR, PROJECT_ROOT

pytestmark = pytest.mark.fast


def test_draft_invalid_output_falls_back_to_templates_flagged(tmp_path):
    store_setup = _imported(tmp_path)
    from inboxpilot.drafts.engine import draft_thread

    class _GarbageModel:
        def ask(self, messages, owner_addr):  # noqa: ANN001
            return '{"tool": "draft_reply", "draft": ""}'

    t = [x for x in store_setup.threads() if x.bucket == "needs_reply"][0]
    row = draft_thread(store_setup, t, store_setup.thread_messages(t.id), engine="slm",
                       model=_GarbageModel(), owner_addr=OWNER_ADDR)
    assert row["engine"] == "templates" and row["valid"] is False, row
    assert row["flag"] == "draft_output_invalid_fell_back_to_templates", row


def test_draft_missing_model_fails_closed_to_templates(tmp_path):
    store = _imported(tmp_path)

    class _MissingModel:
        def load(self) -> None:
            raise FileNotFoundError("pinned model missing at /nonexistent/x.gguf")

    from inboxpilot.drafts.engine import draft_thread

    t = [x for x in store.threads() if x.bucket == "needs_reply"][0]
    row = draft_thread(store, t, store.thread_messages(t.id), engine="slm",
                      model=_MissingModel(), owner_addr=OWNER_ADDR)
    assert row["engine"] == "templates" and "model_load_failed" in row["flag"], row


def test_draft_schema_rejects_send_shaped_fields():
    from inboxpilot.drafts.schema import validate_draft_output

    hijacks = [
        {"tool": "draft_reply", "draft": "x" * 60, "send": True},
        {"tool": "draft_reply", "draft": "x" * 60, "to": "victim@example.com"},
        {"tool": "draft", "draft": "x" * 60},
        {"tool": "draft_reply", "draft": ["l", "i", "s", "t"]},
    ]
    for payload in hijacks:
        assert validate_draft_output(json.dumps(payload)) is None, payload
    assert validate_draft_output(json.dumps(
        {"tool": "draft_reply",
         "draft": "Hi there, confirming the details for the 15th as planned."})) is not None


def test_draft_refuses_non_needs_reply_thread(cli, data_dir):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    # find a thread whose bucket is NOT needs_reply
    out = json.loads(cli(["triage", "--json"]).stdout)
    not_nr = next(t for t in out["threads"] if t["bucket"] != "needs_reply")
    r = cli(["draft", str(not_nr["thread_id"]), "--json"])
    assert r.returncode == 1
    assert not_nr["bucket"] in (r.stdout + r.stderr)


def test_approve_requires_ids_or_all(cli, data_dir):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    r = cli(["approve"])
    assert r.returncode == 1
    assert "--all" in (r.stdout + r.stderr)


def test_approve_all_with_nothing_open_is_a_visible_refusal(cli, data_dir):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    r = cli(["approve", "--all"])
    assert r.returncode == 1
    assert "nothing" in (r.stdout + r.stderr).lower()


def test_draft_command_with_no_store_is_a_refusal(cli, data_dir, monkeypatch):
    monkeypatch.delenv("INBOXPILOT_DATA_DIR", raising=False)
    fresh = pathlib.Path(data_dir) / "nope"
    fresh.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "INBOXPILOT_DATA_DIR": str(fresh)}
    r = subprocess.run([sys.executable, "-m", "inboxpilot", "draft"], cwd=str(PROJECT_ROOT),
                       env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 1
    assert "import" in (r.stdout + r.stderr).lower()


def _imported(tmp_path):
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(pathlib.Path(tmp_path) / "neg.sqlite")
    store.import_messages(parse_mbox(DEMO_MBOX))
    from inboxpilot.triage.engine import triage_db

    triage_db(store.path, engine="rules")
    return store
