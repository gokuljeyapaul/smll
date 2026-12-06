"""S1 slow (real pinned model, CI subset per D1: demo.mbox is 36 messages / 12
threads - inside the <=60 messages / 15 threads budget). A05/A06 on the real
engine: constrained decoding keeps every summarise()/extract_actions() call
schema-valid; a seeded invalid output falls back to the extractive/rules baseline
with a visible flag."""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

from conftest import DEMO_MBOX, MANIFEST, MODELS_DIR, PROJECT_ROOT

pytestmark = pytest.mark.slow

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _model_file() -> str:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return str(MODELS_DIR / manifest["roles"]["agent"]["file"])


def _run(args: list[str], env_extra: dict[str, str] | None = None, timeout: int = 1800):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    return subprocess.run([sys.executable, "-m", "inboxpilot", *args],
                          cwd=str(PROJECT_ROOT), env=env, capture_output=True,
                          text=True, timeout=timeout)


def test_s1_real_model_summaries_schema_valid_on_ci_subset(cli, data_dir):
    """D1 CI budget: 5 demo threads (real model, schema-valid, engine-owned)."""
    assert os.path.isfile(_model_file()), f"pinned model missing at {_model_file()}"
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    r = cli(["summary", "--engine", "slm", "--limit", "5", "--json",
             "--timeout-per-thread", "300"], timeout=1800)
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    out = json.loads(r.stdout)
    assert len(out["threads"]) == 5
    for t in out["threads"]:
        assert t["engine"] == "slm", f"constrained decoding must own this thread: {t}"
        assert not t.get("flag"), f"constrained decoding must give schema-valid output: {t}"
        assert isinstance(t["summary"], str) and 40 <= len(t["summary"]) <= 240, t


def test_s1_real_model_actions_schema_valid_on_ci_subset(cli, data_dir):
    """D1 CI budget: the first 7 demo threads (thread 7 is an action-bucket
    thread with a due date in the gold - the real model must resolve it)."""
    assert os.path.isfile(_model_file())
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    r = cli(["actions", "--engine", "slm", "--limit", "7", "--json",
             "--timeout-per-thread", "300"], timeout=1800)
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    out = json.loads(r.stdout)
    assert len(out["threads"]) == 7
    from inboxpilot.store import Store

    store = Store(str(pathlib.Path(os.environ["INBOXPILOT_DATA_DIR"]) / "inboxpilot.sqlite"))
    thread_ids = {m.message_id.strip("<>")
                  for t in out["threads"] for m in store.thread_messages(t["thread_id"])}
    for t in out["threads"]:
        assert t["engine"] == "slm", t
        assert not t.get("flag"), t
        for a in t["actions"]:
            assert a["kind"] in {"reply", "task"}, a
            assert isinstance(a["task"], str) and a["task"], a
            assert a["deadline"] is None or ISO_DATE.match(a["deadline"]), a
            # traceability: the cited message must be one of the thread's own
            # (the model often strips the angle brackets; the id still resolves)
            assert a["source_message_id"].strip("<>") in thread_ids, a
    # thread 7 (gold bucket action, a due date in its last message): the real
    # model must resolve at least one absolute deadline on it
    t7 = next(t for t in out["threads"] if t["thread_id"] == 7)
    deadlines = [a["deadline"] for a in t7["actions"] if a["deadline"]]
    assert deadlines, f"expected at least one resolved deadline on the action thread: {t7}"


def test_s1_forced_invalid_output_falls_back_and_is_flagged(cli, data_dir, demo_gold):
    """A04's discipline on the S1 surfaces: real generation, corrupted after, must
    fall back to the extractive baseline for that thread, visibly flagged."""
    assert os.path.isfile(_model_file())
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    r = _run(["summary", "--engine", "slm", "--json", "--limit", "1"],
             env_extra={"INBOXPILOT_FORCE_INVALID_OUTPUT": "1"})
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert len(out["threads"]) == 1
    t = out["threads"][0]
    assert t["engine"] == "extractive", t
    assert t["flag"] == "summary_output_invalid_fell_back_to_extractive", t
