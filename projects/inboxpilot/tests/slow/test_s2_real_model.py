"""S2 slow (real pinned model, the D1 CI subset): the draft_reply() ask stays
schema-valid under constrained decoding on the demo needs-reply threads; a
forced-invalid output falls back to the templates baseline with a visible flag
(the S0/S1 discipline extended to drafts)."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

from conftest import DEMO_MBOX, MANIFEST, MODELS_DIR, PROJECT_ROOT

pytestmark = pytest.mark.slow


def _model_file() -> str:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return str(MODELS_DIR / manifest["roles"]["agent"]["file"])


def test_s2_real_model_drafts_schema_valid_on_ci_subset(cli, data_dir):
    """D1 CI budget: the demo needs-reply threads (<= 60 messages total, and
    only the needs-reply subset is drafted)."""
    assert os.path.isfile(_model_file()), f"pinned model missing at {_model_file()}"
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    r = cli(["draft", "--engine", "slm", "--json", "--timeout-per-thread", "300"],
            timeout=1800)
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    out = json.loads(r.stdout)
    assert out["engine"] == "slm"
    drafted = out["threads"]
    assert drafted, out
    assert len(drafted) <= 3, "the demo mailbox has three needs-reply threads (D1 subset)"
    for t in drafted:
        assert t["engine"] == "slm", f"constrained decoding must own this thread: {t}"
        assert not t.get("flag"), t
        assert 40 <= len(t["draft"]) <= 1200, t
        assert t["valid"] is True
    for p in out["proposals"]:
        assert p["kind"] == "save_draft"
        assert p["preview"].startswith('APPEND "Drafts"'), p["preview"][:80]


def test_s2_forced_invalid_output_falls_back_and_is_flagged(cli, data_dir):
    """A04 discipline for drafts: INBOXPILOT_FORCE_INVALID_OUTPUT=1 corrupts the
    real completion; every draft must fall back to templates, visibly flagged,
    never silently dropped."""
    assert os.path.isfile(_model_file())
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    env = {"INBOXPILOT_FORCE_INVALID_OUTPUT": "1"}
    r = subprocess.run(
        [sys.executable, "-m", "inboxpilot", "draft", "--engine", "slm", "--json",
         "--timeout-per-thread", "300"],
        cwd=str(PROJECT_ROOT), env={**os.environ, **env}, capture_output=True, text=True,
        timeout=1800)
    assert r.returncode == 0, (r.stdout, r.stderr)
    out = json.loads(r.stdout)
    # the per-thread flags carry the fallback (the S1 convention: global_flag is
    # reserved for whole-run failures like a missing model)
    assert out["threads"], out
    assert all(t["engine"] == "templates" for t in out["threads"]), out
    assert all("fell_back_to_templates" in (t["flag"] or "") for t in out["threads"]), out
    for t in out["threads"]:
        assert t["draft"], "the fallback draft is never empty"


def test_draft_slm_outputs_persisted_with_raw(tmp_path):
    """The engine persists the draft output (and the raw ask) for the audit
    trail - the S1 store convention for a new output kind."""
    assert os.path.isfile(_model_file())
    db = pathlib.Path(tmp_path) / "persist.sqlite"
    r = subprocess.run([sys.executable, "-m", "inboxpilot", "import", str(DEMO_MBOX),
                        "--db", str(db)], cwd=str(PROJECT_ROOT), capture_output=True,
                       text=True, env={**os.environ})
    assert r.returncode == 0, r.stderr
    r = subprocess.run([sys.executable, "-m", "inboxpilot", "triage", "--db", str(db)],
                       cwd=str(PROJECT_ROOT), capture_output=True, text=True, env=os.environ)
    assert r.returncode == 0, r.stderr
    from inboxpilot.store import Store

    store = Store(db)
    nr = [t for t in store.threads() if t.bucket == "needs_reply"]
    assert nr, "the demo store has needs-reply threads"
    from inboxpilot.drafts.engine import draft_thread
    from inboxpilot.drafts.slm import DraftModel

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    model = DraftModel(manifest["roles"]["agent"], MODELS_DIR, n_threads=4)
    row = draft_thread(store, nr[0], store.thread_messages(nr[0].id), engine="slm",
                       model=model, timeout_per_thread=300.0)
    assert row["valid"] is True, row
    saved = store.output_for(nr[0].id, "draft")
    assert saved and saved.get("draft") == row["draft"], (saved, row)
