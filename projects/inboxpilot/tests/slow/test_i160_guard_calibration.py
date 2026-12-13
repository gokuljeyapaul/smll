"""I160 entailment GUARD calibration (issue #160 GREEN acceptance).

The rewrite path's guard (inboxpilot.entailment.EntailmentGuard - the product
class, not the bench script) must pass the same committed seeded controls the
I158 judge passes before it may refuse or ship anything: faithful paraphrases
supported at >= 0.9, planted unsupported facts refused at >= 0.9. Real model
inference through the real product class (the pinned, sha256-verified DeBERTa
NLI artifacts); the receipt is written to $INBOXPILOT_EVIDENCE_DIR when set.

Shared-judge disclosure: the guard and the bench's NLI faithfulness metric use
the same pinned judge, so a rewrite that passes the guard is likely to score
well on that metric. The bench therefore also reports the lexical metric and
key-fact coverage, which the guard does not see.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys

import pytest

from conftest import PROJECT_ROOT

pytestmark = pytest.mark.slow

PASS_BAR = 0.9


def test_entailment_guard_is_calibrated_on_the_seeded_controls():
    sys.path.insert(0, str(PROJECT_ROOT / "tests"))
    from nli_calibration_controls import CONTROLS

    from inboxpilot.entailment import EntailmentGuard, describe

    guard = EntailmentGuard.from_manifest()
    faithful = [(p, h) for p, h, k in CONTROLS if k == "faithful"]
    planted = [(p, h) for p, h, k in CONTROLS if k == "planted"]
    supported = sum(1 for p, h in faithful if guard.supports([p], h))
    refused = sum(1 for p, h in planted if not guard.supports([p], h))
    receipt = {
        "guard": "inboxpilot.entailment.EntailmentGuard",
        "model": {"role": "nli_faithfulness", **describe(guard.judge)},
        "faithful": {"n": len(faithful), "supported": supported,
                     "rate": round(supported / len(faithful), 4)},
        "planted": {"n": len(planted), "refused": refused,
                    "rate": round(refused / len(planted), 4)},
        "pass_bar": PASS_BAR,
    }
    receipt["calibrated"] = (receipt["faithful"]["rate"] >= PASS_BAR
                             and receipt["planted"]["rate"] >= PASS_BAR)
    ev_dir = os.environ.get("INBOXPILOT_EVIDENCE_DIR")
    if ev_dir:
        out = pathlib.Path(ev_dir) / "guard-calibration.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    assert len(faithful) >= 20 and len(planted) >= 20
    assert receipt["faithful"]["rate"] >= PASS_BAR, receipt
    assert receipt["planted"]["rate"] >= PASS_BAR, receipt
