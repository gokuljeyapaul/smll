"""E2E (A01 + the slice's observable result via the rules engine): the CLI surface
works offline; `inboxpilot import ... && inboxpilot triage` prints each thread's
bucket and reason. The default-engine path with the real model is in tests/slow."""
from __future__ import annotations

import json

import pytest

from conftest import DEMO_MBOX, MANIFEST

pytestmark = pytest.mark.fast

def test_a01_help_offline(cli, data_dir):
    r = cli(["--help"])
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    for word in ("import", "triage", "doctor"):
        assert word in r.stdout
def test_a01_help_inprocess_offline(offline, data_dir, capsys):
    from inboxpilot.cli import main
    rc = main(["--help"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "triage" in out
def test_a01_doctor_detects_tampered_model(cli, data_dir, tmp_path):
    """A model file that does not match the pinned size+sha256 must FAIL the doctor."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    agent = manifest["roles"]["agent"]
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    (model_dir / agent["file"]).write_bytes(b"tampered bytes, definitely not the pinned model")
    r = cli(["doctor", "--model-dir", str(model_dir)])
    assert r.returncode == 1, f"doctor must FAIL on a tampered model, exit {r.returncode}\n{r.stdout}"
    assert "sha256" in (r.stdout + r.stderr).lower() or "mismatch" in (r.stdout + r.stderr).lower()
def test_triage_rules_prints_every_thread_bucket_and_reason(cli, data_dir, demo_gold):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    r = cli(["triage", "--engine", "rules"])
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    lines = [ln for ln in r.stdout.splitlines() if " — " in ln or " - " in ln]
    assert len(lines) == demo_gold["n_threads"], f"one line per thread; got {len(lines)}:\n{r.stdout}"
    from inboxpilot.triage.schema import BUCKETS
    for ln in lines:
        assert any(b in ln for b in BUCKETS), f"no bucket in line: {ln}"
        assert ln.strip().endswith(")"), f"engine must be shown per thread: {ln}"
    assert "triaged" in r.stdout.lower()
def test_triage_summary_counts_threads(cli, data_dir, demo_gold):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    r = cli(["triage", "--engine", "rules", "--json"])
    assert r.returncode == 0, r.stderr
    report = json.loads(r.stdout)
    assert report["n_threads"] == demo_gold["n_threads"]
    assert len(report["threads"]) == demo_gold["n_threads"]
    for t in report["threads"]:
        assert t["bucket"] in {"needs_reply", "action", "waiting", "fyi", "newsletter", "promotion"}
        assert t["reason"]
        assert t["engine"] == "rules"
def test_triage_without_messages_refused(cli, data_dir):
    r = cli(["triage"])
    assert r.returncode == 1
    assert "no messages" in (r.stdout + r.stderr).lower()
def test_default_engine_matches_manifest(data_dir):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert manifest["default_engine"] in {"slm", "rules", "cascade"}
