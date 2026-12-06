"""Slow (real pinned model inference, CI subset per D1: demo.mbox is 36 messages /
12 threads - inside the <=60 messages / 15 threads budget).
A04: all model outputs and tool calls are schema-valid; a forced-invalid output
falls back to rules and is flagged. A01: doctor verifies the real pinned model
offline, byte-for-byte."""
from __future__ import annotations

import os

import pytest

from conftest import DEMO_MBOX, MANIFEST, MODELS_DIR

pytestmark = pytest.mark.slow

def _model_file() -> str:
    manifest = __import__("json").loads(MANIFEST.read_text(encoding="utf-8"))
    agent = manifest["roles"]["agent"]
    return str(MODELS_DIR / agent["file"])
def test_a04_real_model_outputs_schema_valid_on_ci_subset(cli, data_dir, demo_gold):
    """Every thread triaged by the real pinned model comes back schema-valid:
    a bucket from the enum, a reason, engine=slm, no invalid-output fallback."""
    assert os.path.isfile(_model_file()), f"pinned model missing at {_model_file()} (setup.sh fetches it)"
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    r = cli(["triage", "--engine", "slm", "--timeout-per-thread", "300"], timeout=1800)
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    import json
    report = json.loads(cli(["triage", "--engine", "slm", "--json", "--timeout-per-thread", "300"],
                            timeout=1800).stdout)
    assert report["n_threads"] == demo_gold["n_threads"]
    for t in report["threads"]:
        assert t["bucket"] in {"needs_reply", "action", "waiting", "fyi", "newsletter", "promotion"}
        assert t["reason"]
        assert t["engine"] == "slm", f"expected the real model to own this thread, got {t}"
        assert not t.get("flag"), f"constrained decoding must give schema-valid output: {t}"
def test_a04_forced_invalid_output_falls_back_to_rules_and_is_flagged(cli, data_dir, demo_gold):
    """The seeded adversarial output (real generation, corrupted after) must fall
    back to rules for that thread, visibly flagged - nothing silently dropped."""
    assert os.path.isfile(_model_file())
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    import json
    env = dict(os.environ)
    env["INBOXPILOT_DATA_DIR"] = str(data_dir)
    env["INBOXPILOT_FORCE_INVALID_OUTPUT"] = "1"
    import pathlib
    import subprocess
    import sys
    r = subprocess.run([sys.executable, "-m", "inboxpilot", "triage", "--engine", "slm", "--json",
                        "--timeout-per-thread", "300"],
                       cwd=str(pathlib.Path(__file__).resolve().parents[2]),
                       env=env, capture_output=True, text=True, timeout=1800)
    assert r.returncode == 0, r.stderr
    report = json.loads(r.stdout)
    assert report["n_threads"] == demo_gold["n_threads"]
    for t in report["threads"]:
        assert t["bucket"] in {"needs_reply", "action", "waiting", "fyi", "newsletter", "promotion"}
        assert t["engine"] == "rules"
        assert t["flag"] == "model_output_invalid_fell_back_to_rules"
def test_a01_doctor_offline_real_model(data_dir, offline, capsys):
    """doctor verifies the pinned model offline: size AND sha256, byte-for-byte."""
    assert os.path.isfile(_model_file()), "pinned model missing (setup.sh fetches it)"
    from inboxpilot.cli import main
    rc = main(["doctor"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "sha256" in out.lower() and "verified" in out.lower()
