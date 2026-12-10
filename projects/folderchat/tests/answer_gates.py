"""I161 fair-bench gates for the folderchat answer bench (the inboxpilot #158
pattern, adapted to this project's QA fixture shape).

Machine checks computed from committed eval records + the fixture gold — never
hand-derived:

* SATURATION — any candidate, the extractive baseline included, scoring >= 0.95
  on a bench's DECIDING metric (the metric the ship rule compares engines on)
  flags that metric SATURATED: the bench cannot discriminate engines on it and
  may not decide a default. A saturated deciding metric is an alarm, not a win
  (the local-slm-slice-delivery skill, "Fair benches").

* GOLD-INDEPENDENCE — per candidate, over the answerable questions:
    exact    — gold_answer equals the candidate's whole recorded answer text
               (whitespace-normalized), or equals one of its answer sentences
               wholesale. ~1.0 means gold was written FROM an engine's own
               output strings (the inboxpilot S1/S2/S5 disease). Limit 0.20.
    coverage — gold_answer is a verbatim (whitespace-normalized) substring of
               the recorded answer. Reported alongside the exact fraction with
               its interpretation: an extractive baseline that quotes the
               source document a span-gold was excerpted from covers the gold
               without the gold having been written from the engine — the
               distinguishing signature is the EXACT fraction, plus the gold's
               provenance (authored in scripts/gen_fixtures.py's FACTS table
               with the corpus, independent of every engine).

Both gates apply to the committed answer bench records
(docs/evidence/S0/eval/raw/<candidate>.json — the per-question raw captures)
and to the I161 re-bench records (docs/evidence/I161/eval/raw/*.json).
"""
from __future__ import annotations

import json
import pathlib
import re
from collections.abc import Callable
from typing import Any

SATURATION_BAR = 0.95
EXACT_LIMIT = 0.20

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def answer_sentences(text: str) -> list[str]:
    return [s for s in _SENT_SPLIT.split(text or "") if s.strip()]


def gold_independence_fractions(records: list[dict[str, Any]],
                                qa_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Per-candidate gold-independence over the answerable records.

    Returns counts + fractions for `exact` (gold == engine output, the disease
    signature) and `coverage` (gold contained in the output, reported with its
    interpretation). Unanswerable/injection records and abstained answers are
    excluded from both (an abstained answer has no output to compare).
    """
    exact = covered = answered = 0
    for rec in records:
        if rec.get("type") not in ("answerable", "multihop") or rec.get("not_found"):
            continue
        answered += 1
        gold = _norm(str(rec.get("gold_answer", "")))
        if not gold:
            continue
        text = _norm(str(rec.get("answer_text", "")))
        sents = [_norm(s) for s in answer_sentences(str(rec.get("answer_text", "")))]
        if gold == text or any(gold == s for s in sents):
            exact += 1
        if gold in text:
            covered += 1
    n = len([r for r in records if r.get("type") in ("answerable", "multihop")])
    return {
        "answerable": n,
        "answered": answered,
        "exact": exact,
        "exact_fraction": round(exact / answered, 4) if answered else None,
        "coverage": covered,
        "coverage_fraction": round(covered / answered, 4) if answered else None,
    }


def saturation_flags(metric_by_candidate: dict[str, float | None],
                     bar: float = SATURATION_BAR) -> dict[str, Any]:
    """The saturation alarm over one deciding metric: any candidate (baseline
    included) at or above the bar flags the metric SATURATED."""
    present = {c: float(v) for c, v in metric_by_candidate.items() if v is not None}
    saturated = sorted(c for c, v in present.items() if v >= bar)
    return {
        "bar": bar,
        "metric_by_candidate": {c: (round(v, 4) if v is not None else None)
                                for c, v in metric_by_candidate.items()},
        "saturated": saturated,
        "may_decide_default": not saturated,
    }


def gold_dependent(fractions: dict[str, Any], limit: float = EXACT_LIMIT) -> bool:
    """True when the exact-equality fraction breaches the limit: gold that
    matches an engine's output wholesale cannot have been authored
    independently of it."""
    frac = fractions.get("exact_fraction")
    return frac is not None and float(frac) > limit


def load_raw_records(raw_dir: pathlib.Path, candidate: str) -> dict[str, Any]:
    return json.loads((raw_dir / f"{candidate}.json").read_text(encoding="utf-8"))


def audit_recorded_bench(raw_dir: pathlib.Path, candidates: list[str],
                         qa_path: pathlib.Path,
                         deciding_metric: Callable[[dict[str, Any]], float | None],
                         metric_name: str) -> dict[str, Any]:
    """The full audit over one recorded bench (subset fractions per candidate
    from the committed raw captures + the saturation alarm on the deciding
    metric read from the committed answers_*.json metrics)."""
    qa_by_id: dict[str, dict[str, Any]] = {}
    for line in qa_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            e = json.loads(line)
            qa_by_id[e["id"]] = e
    per_candidate: dict[str, Any] = {}
    metrics: dict[str, float | None] = {}
    for cand in candidates:
        doc = load_raw_records(raw_dir, cand)
        subset_ids = set((doc.get("bench_subset") or {}).get("question_ids") or [])
        recs = [r for r in doc["records"] if not subset_ids or r["id"] in subset_ids]
        per_candidate[cand] = gold_independence_fractions(recs, qa_by_id)
        metrics_path = raw_dir.parent / f"answers_{cand}.json"
        metrics_doc = json.loads(metrics_path.read_text(encoding="utf-8"))
        metrics[cand] = deciding_metric(metrics_doc)
    return {
        "raw_dir": str(raw_dir),
        "candidates": per_candidate,
        "deciding_metric": {
            "name": metric_name,
            **saturation_flags(metrics),
        },
        "exact_limit": EXACT_LIMIT,
        "gold_dependent_candidates": sorted(
            c for c, fr in per_candidate.items() if gold_dependent(fr)),
    }


def verdict_summary(audit: dict[str, Any]) -> dict[str, Any]:
    """The honest one-glance verdict over one bench audit."""
    dep = audit["gold_dependent_candidates"]
    sat = audit["deciding_metric"]["saturated"]
    return {
        "gold_independence": (
            "GOLD_DEPENDENT: " + ", ".join(dep)
            + " — gold answers match an engine's recorded output wholesale; the bench cannot decide"
            if dep else
            "INDEPENDENT: no candidate's recorded output equals the gold answers wholesale "
            "(exact fraction at or under the 0.20 limit for every engine); gold is authored in "
            "scripts/gen_fixtures.py's FACTS table with the corpus, not from any engine's output"),
        "saturation": (
            "SATURATED on " + audit["deciding_metric"]["name"] + ": " + ", ".join(sat)
            + " — the bench cannot discriminate engines on this metric and may not decide a default"
            if sat else
            f"not saturated on {audit['deciding_metric']['name']}: every recorded candidate is "
            f"under the {SATURATION_BAR} bar; the bench can discriminate"),
        "coverage_note": (
            "coverage (gold contained in the output) is reported per candidate alongside the exact "
            "fraction: an extractive baseline quotes the source document a span-gold was excerpted "
            "from, so containment there is the span-gold authoring convention meeting an extractive "
            "engine — the disease signature is the EXACT fraction, which stays at the limit"),
    }
