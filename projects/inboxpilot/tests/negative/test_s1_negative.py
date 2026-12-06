"""S1 negative controls: fail-closed, visible-flag degradation for summaries and
actions (the S0 discipline extended to the S1 surfaces), and the CLI refusals."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from conftest import DEMO_MBOX, OWNER_ADDR, PROJECT_ROOT

pytestmark = pytest.mark.fast


def _imported_store(tmp_path):
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(tmp_path / "n.sqlite")
    store.import_messages(parse_mbox(DEMO_MBOX))
    return store


class _GarbageModel:
    """A stub model whose output is a schema-VALID triage call for the WRONG tool -
    the S1 surfaces must refuse it and fall back, visibly."""

    def ask(self, messages, owner_addr):  # noqa: ANN001
        return json.dumps({"tool": "triage", "bucket": "action", "reason": "wrong tool for this ask"})


class _MissingModel:
    def load(self) -> None:
        raise FileNotFoundError("pinned model missing at /nonexistent/x.gguf")


def test_invalid_summary_output_falls_back_to_extractive_flagged(tmp_path):
    store = _imported_store(tmp_path)
    from inboxpilot.summarise.engine import summarize_thread

    t = store.threads()[0]
    row = summarize_thread(store, t, store.thread_messages(t.id), engine="slm",
                           model=_GarbageModel(), owner_addr=OWNER_ADDR)
    assert row["engine"] == "extractive", row
    assert row["flag"] == "summary_output_invalid_fell_back_to_extractive", row
    assert row["valid"] is False and row["summary"], row


def test_invalid_actions_output_falls_back_to_rules_flagged(tmp_path):
    store = _imported_store(tmp_path)
    from inboxpilot.actions.engine import actions_thread

    t = store.threads()[0]
    row = actions_thread(store, t, store.thread_messages(t.id), engine="slm",
                         model=_GarbageModel(), owner_addr=OWNER_ADDR)
    assert row["engine"] == "rules", row
    assert row["flag"] == "actions_output_invalid_fell_back_to_rules", row
    assert row["valid"] is False, row


def test_missing_model_fails_closed_to_extractive_flagged(tmp_path):
    store = _imported_store(tmp_path)
    from inboxpilot.actions.engine import actions_thread
    from inboxpilot.summarise.engine import summarize_thread

    t = store.threads()[0]
    srow = summarize_thread(store, t, store.thread_messages(t.id), engine="slm",
                            model=_MissingModel(), owner_addr=OWNER_ADDR)
    assert srow["engine"] == "extractive" and "model_load_failed" in srow["flag"], srow
    arow = actions_thread(store, t, store.thread_messages(t.id), engine="slm",
                          model=_MissingModel(), owner_addr=OWNER_ADDR)
    assert arow["engine"] == "rules" and "model_load_failed" in arow["flag"], arow


def test_summary_schema_rejects_wrong_tool_and_short_summaries():
    from inboxpilot.summarise.schema import validate_summary_output

    valid = json.dumps({"tool": "summarise", "summary": "x" * 40})
    assert validate_summary_output(valid) is not None
    assert validate_summary_output('{"tool": "triage", "bucket": "action", "reason": "nope"}') is None
    assert validate_summary_output('{"tool": "summarise", "summary": "too short"}') is None
    assert validate_summary_output("not json at all") is None


def test_actions_schema_rejects_bad_shapes():
    from inboxpilot.actions.schema import validate_actions_output

    ok = validate_actions_output(json.dumps({
        "tool": "extract_actions",
        "actions": [{"kind": "task", "task": "submit the expense report",
                     "deadline": "2026-07-16", "source_message_id": "<a-0@x.example>"}]}))
    assert ok is not None and ok[0]["kind"] == "task"
    assert validate_actions_output('{"tool": "summarise", "summary": "x" * 60}') is None
    assert validate_actions_output(json.dumps({
        "tool": "extract_actions",
        "actions": [{"kind": "side_quest", "task": "x" * 30, "deadline": None,
                     "source_message_id": "<a@x>"}]})) is None
    assert validate_actions_output(json.dumps({
        "tool": "extract_actions",
        "actions": [{"kind": "task", "task": "x" * 30, "deadline": "next Thursday",
                     "source_message_id": "<a@x>"}]})) is None


def test_cli_summary_with_missing_model_dir_fails_closed_visible(cli, data_dir, tmp_path):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    env = dict(os.environ)
    env["INBOXPILOT_DATA_DIR"] = str(data_dir)
    env["INBOXPILOT_MODEL_DIR"] = str(tmp_path / "no-models-here")
    r = subprocess.run([sys.executable, "-m", "inboxpilot", "summary", "--engine", "slm", "--json"],
                       cwd=str(PROJECT_ROOT), env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out.get("global_flag"), out
    assert all(t["engine"] == "extractive" for t in out["threads"]), out
    assert all("model_load_failed" in (t["flag"] or "") for t in out["threads"]), out
