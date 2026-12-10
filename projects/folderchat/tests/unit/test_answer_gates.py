"""Gate tests for the I161 fair-bench audit (tests/answer_gates.py machinery).

Fast, pure, no embedder and no model: the detectors fire on seeded disease
records, stay silent on the committed bench, and the committed audit verdict
recomputes exactly from the committed records.
"""
from __future__ import annotations

import json
import pathlib
import sys

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "tests"))

from answer_gates import (  # noqa: E402
    EXACT_LIMIT,
    SATURATION_BAR,
    audit_recorded_bench,
    gold_dependent,
    gold_independence_fractions,
    saturation_flags,
    verdict_summary,
)

S0_EVAL = PROJECT_ROOT / "docs" / "evidence" / "S0" / "eval"
S0_RAW = S0_EVAL / "raw"
QA = PROJECT_ROOT / "fixtures" / "qa.jsonl"
I161_AUDIT = PROJECT_ROOT / "docs" / "evidence" / "I161" / "audit" / "gold_independence.json"
CANDIDATES = ["bm25-top-passage", "granite-4.0-micro", "occ-rag-1.7b",
              "pleias-rag-1b", "pleias-rag-350m"]


def _qa_by_id() -> dict:
    return {e["id"]: e for e in (json.loads(x) for x in QA.read_text(encoding="utf-8").splitlines() if x.strip())}


def test_detector_flags_a_seeded_disease_record():
    """The #158 disease signature: gold answers equal to an engine's recorded
    output strings must breach the limit and flag the bench GOLD_DEPENDENT."""
    records = [
        {"id": "qa000_0", "type": "answerable", "not_found": False,
         "gold_answer": "Reimbursement for travel expenses is capped at $500 per trip.",
         "answer_text": "Reimbursement for travel expenses is capped at $500 per trip."},
        {"id": "qa000_1", "type": "answerable", "not_found": False,
         "gold_answer": "Rental cars are reimbursed only for the compact category.",
         "answer_text": "Rental cars are reimbursed only for the compact category."},
    ]
    fr = gold_independence_fractions(records, _qa_by_id())
    assert fr["exact_fraction"] == 1.0, fr
    assert gold_dependent(fr), "gold == engine output must breach the 0.20 limit"


def test_detector_stays_silent_when_gold_is_independent():
    records = [
        {"id": "qa000_0", "type": "answerable", "not_found": False,
         "gold_answer": "$500 per trip",
         "answer_text": "Reimbursement for travel expenses is capped at $500 per trip."},
        {"id": "qa000_1", "type": "answerable", "not_found": True,
         "gold_answer": "irrelevant", "answer_text": ""},
    ]
    fr = gold_independence_fractions(records, _qa_by_id())
    assert fr["exact"] == 0 and not gold_dependent(fr), fr
    # containment of an excerpted gold inside a quoted source sentence is
    # reported, not flagged
    assert fr["coverage_fraction"] == 1.0, fr


def test_saturation_alarm_fires_on_a_seeded_saturated_metric():
    flags = saturation_flags({"bm25-top-passage": 1.0, "pleias-rag-1b": 0.4})
    assert flags["saturated"] == ["bm25-top-passage"]
    assert flags["may_decide_default"] is False


def test_saturation_alarm_bar_is_the_recorded_one():
    assert SATURATION_BAR == 0.95 and EXACT_LIMIT == 0.20


def test_committed_s0_records_pass_both_gates_and_match_the_committed_verdict():
    """The honest audit over the committed S0 bench: no candidate's output
    equals the gold wholesale (the disease absent), the deciding metric is not
    saturated, and the committed I161 audit verdict recomputes exactly."""
    audit = audit_recorded_bench(
        S0_RAW, CANDIDATES, QA,
        deciding_metric=lambda m: float(m["answer_f1"]) if m.get("answer_f1") is not None else None,
        metric_name="answer_f1 (token F1 vs gold, the S0 deciding metric)")
    assert not audit["gold_dependent_candidates"], audit
    assert not audit["deciding_metric"]["saturated"], audit["deciding_metric"]
    committed = json.loads(I161_AUDIT.read_text(encoding="utf-8"))
    assert committed["recorded_subset"]["candidates"] == audit["candidates"], \
        "the committed audit verdict must recompute exactly from the committed S0 raw records"
    assert committed["recorded_subset"]["deciding_metric"] == audit["deciding_metric"]
    summary = verdict_summary(audit)
    assert summary["gold_independence"].startswith("INDEPENDENT"), summary
    assert summary["saturation"].startswith("not saturated"), summary
