"""I158 NLI judge calibration (issue #158 fix 4, the GREEN acceptance gate).

The pinned NLI cross-encoder must pass its SEEDED CONTROLS before it may judge
any bench record (tests/nli_calibration_controls.py, committed):
  * faithful paraphrases of realistic thread texts entailed at >= 0.9 - a judge
    that calls meaning-preserving restatements unfaithful is the lexical
    word-overlap disease again;
  * planted unsupported facts rejected at >= 0.9 - a judge that entails
    inventions cannot catch hallucination.
Real model inference on the committed controls (CI-sized: 61 pairs), so this
is a slow test; the model artifacts are sha256-verified at load (fail-closed,
the same pin discipline as every role model). Under the green run the receipt
is written to $INBOXPILOT_EVIDENCE_DIR/nli-calibration.json.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys

import pytest

from conftest import PROJECT_ROOT

pytestmark = pytest.mark.slow


def test_nli_judge_calibration_passes_with_its_seeded_controls():
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
    from nli_faithfulness import CALIBRATION_PASS_BAR, calibrate

    receipt = calibrate()
    faithful = receipt["seeded_faithful_paraphrases"]
    planted = receipt["seeded_planted_facts"]
    assert faithful["n"] >= 20, "the seeded control set must be meaningful"
    assert planted["n"] >= 20, "the seeded control set must be meaningful"
    assert faithful["rate"] >= CALIBRATION_PASS_BAR, (
        f"the NLI judge under-entails faithful paraphrases: {faithful['entailed']}/"
        f"{faithful['n']} = {faithful['rate']} < {CALIBRATION_PASS_BAR} - the judge is "
        f"NOT fit for use (the word-overlap disease in new clothes)")
    assert planted["rate"] >= CALIBRATION_PASS_BAR, (
        f"the NLI judge entails planted facts: rejected only {planted['rejected']}/"
        f"{planted['n']} = {planted['rate']} < {CALIBRATION_PASS_BAR} - the judge "
        f"cannot catch hallucination")
    assert receipt["calibrated"]
    assert receipt["model"]["role"] == "nli_faithfulness"
    ev_dir = os.environ.get("INBOXPILOT_EVIDENCE_DIR")
    if ev_dir:
        out = pathlib.Path(ev_dir) / "nli-calibration.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(f"calibration receipt written to {out}")


def test_nli_judge_refuses_a_tampered_artifact(tmp_path, monkeypatch):
    """Fail-closed pin discipline: a mismatching model file must refuse to load
    (never a silently degraded judge)."""
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
    import nli_faithfulness as nf

    manifest = tmp_path / "manifest.json"
    real = json.loads((PROJECT_ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
    entry = real["roles"]["nli_faithfulness"]
    tampered = dict(entry)
    tampered["sha256"] = "0" * 64
    manifest.write_text(json.dumps({"roles": {"nli_faithfulness": tampered}}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="FAILED verification|missing"):
        nf.NliJudge(models_dir=PROJECT_ROOT / ".cache" / "models", manifest_path=manifest)
