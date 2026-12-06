"""S1 slow (real pinned model, CI subset per D1: demo.mbox is 36 messages / 12
threads - inside the <=60 messages / 15 threads budget). A05/A06 on the real
engine: constrained decoding keeps every summarise()/extract_actions() call
schema-valid; a seeded invalid output falls back to the extractive/rules baseline
with a visible flag."""
from __future__ import annotations

import json
import os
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


def test_s1_real_model_summaries_schema_valid_on_ci_subset(cli, data_dir, demo_gold):
    assert os.path.isfile(_model_file()), f"pinned model missing at {_model_file()}"
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    r = cli(["summary", "--engine", "slm", "--json", "--timeout-per-thread", "300"], timeout=1800)
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    out = json.loads(r.stdout)
    assert len(out["threads"]) == demo_gold["n_threads"]
    for t in out["threads"]:
        assert t["engine"] == "slm", f"constrained decoding must own this thread: {t}"
        assert not t.get("flag"), f"constrained decoding must give schema-valid output: {t}"
        assert isinstance(t["summary"], str) and len(t["summary"]) >= 40, t


def test_s1_real_model_actions_schema_valid_on_ci_subset(cli, data_dir, demo_gold):
    assert os.path.isfile(_model_file())
    r = cli(["actions", "--engine", "slm", "--json", "--timeout-per-thread", "300"], timeout=1800)
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    out = json.loads(r.stdout)
    assert len(out["threads"]) == demo_gold["n_threads"]
    for t in out["threads"]:
        assert t["engine"] == "slm", t
        assert not t.get("flag"), t
        for a in t["actions"]:
            assert a["kind"] in {"reply", "task"}, a
            assert isinstance(a["task"], str) and a["task"], a
            assert a["deadline"] is None or ISO_DATE.match(a["deadline"]), a
            assert a["source_message_id"].startswith("<"), a
    # the demo mailbox has action-bucket threads with due dates (gold): the real
    # model must resolve at least one absolute deadline on it
    deadlines = [a["deadline"] for t in out["threads"] for a in t["actions"] if a["deadline"]]
    assert deadlines, "expected at least one resolved deadline on the demo set"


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
