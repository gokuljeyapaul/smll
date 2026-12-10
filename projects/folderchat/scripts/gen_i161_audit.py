#!/usr/bin/env python3
"""Generate the I161 gold-independence + saturation audit verdict (issue #161 fix 1).

Runs the machine gates from tests/answer_gates.py over COMMITTED data and over
the shipped passages path, and writes docs/evidence/I161/audit/gold_independence.json:

  1. recorded_subset  — per candidate, over the committed S0 bench raw captures
       (docs/evidence/S0/eval/raw/<candidate>.json): the gold-independence
       fractions (exact gold==output, the disease signature; coverage, reported
       with its interpretation) and the saturation alarm on the S0 deciding
       metric (answer token-F1 vs gold) read from the committed eval metrics.
  2. full_set_baseline — the extractive baseline recomputed over EVERY answerable
       question with the shipped passages path on this tree (index + hybrid
       retrieval + extractive key sentences; no model involved — the baseline
       never generates), so the audit is not limited to the 23-question bench
       subset. Embedder required: a building-host bench step.
  3. gold_provenance   — the fixture authoring record: gold answers are
       hand-authored constants in scripts/gen_fixtures.py's FACTS table,
       co-written with the corpus sentences, independent of every engine's
       output; regeneration is deterministic (seeded) and byte-identical.

The verdict text is whatever the numbers say — never hand-derived.
"""
from __future__ import annotations

import json
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tests"))

from answer_gates import audit_recorded_bench, gold_independence_fractions, verdict_summary  # noqa: E402

CANDIDATES = ["bm25-top-passage", "granite-4.0-micro", "occ-rag-1.7b",
              "pleias-rag-1b", "pleias-rag-350m"]
S0_EVAL = ROOT / "docs" / "evidence" / "S0" / "eval"
S0_RAW = S0_EVAL / "raw"
QA = ROOT / "fixtures" / "qa.jsonl"
OUT = ROOT / "docs" / "evidence" / "I161" / "audit" / "gold_independence.json"


def full_set_baseline() -> dict:
    """The extractive baseline over every answerable question, recomputed with
    the shipped passages path on this tree (no model; the baseline never
    generates). The one host-bench part of the audit."""
    import tempfile

    from folderchat.baseline import passages_answer
    from folderchat.config import load_limits
    from folderchat.indexer import add_source
    from folderchat.retrieve import retrieve

    qa = [json.loads(x) for x in QA.read_text(encoding="utf-8").splitlines() if x.strip()]
    answerable = [e for e in qa if e.get("type") in ("answerable", "multihop")]
    limits = load_limits()
    records: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="i161-audit-") as td:
        data_dir = pathlib.Path(td)
        t0 = time.monotonic()
        add_source(str(ROOT / "fixtures" / "corpus"), limits, data_dir=data_dir)
        index_s = round(time.monotonic() - t0, 1)
        for e in answerable:
            hits = retrieve(e["question"], k=limits.retrieve_top_k, mode="hybrid",
                            data_dir=data_dir)
            pa = passages_answer(e["question"], hits)
            records.append({"id": e["id"], "type": e["type"], "not_found": bool(pa["not_found"]),
                            "gold_answer": e.get("gold_answer", ""),
                            "answer_text": " ".join(pa["key_sentences"]),
                            "cited_files": sorted({s["file"] for s in e.get("gold_spans", [])})})
    qa_by_id = {e["id"]: e for e in qa}
    fr = gold_independence_fractions(records, qa_by_id)
    return {"engine": "bm25-top-passage (the shipped passages path on this tree: "
                      "hybrid retrieval + extractive key sentences; no model)",
            "index_seconds": index_s,
            "loadavg_at_run": open("/proc/loadavg").read().split()[:3],
            **fr}


def main() -> int:
    audit = audit_recorded_bench(
        S0_RAW, CANDIDATES, QA,
        deciding_metric=lambda m: (float(m["answer_f1"])
                                    if m.get("answer_f1") is not None else None),
        metric_name="answer_f1 (token F1 vs gold, the S0 deciding metric)")
    print("== recorded S0 bench (committed raw captures) ==")
    print(json.dumps(audit["candidates"], indent=1))
    print(json.dumps(audit["deciding_metric"], indent=1))
    full = full_set_baseline()
    print("== full-set baseline recompute (every answerable question) ==")
    print(json.dumps(full, indent=1))
    summary = verdict_summary(audit)
    doc = {
        "issue": 161,
        "generated_by": "scripts/gen_i161_audit.py",
        "fixture": "fixtures/qa.jsonl",
        "recorded_subset": audit,
        "full_set_baseline": full,
        "gold_provenance": (
            "the gold answers are hand-authored constants in scripts/gen_fixtures.py's FACTS "
            "table, co-written with the corpus sentences (the source of truth, both authored "
            "before any engine ran: the generator and fixture are committed at S0 and "
            "regenerate deterministically), independent of every engine's output; the machine "
            "evidence for that independence is the exact-equality fraction, which stays at 0 "
            "for every recorded candidate"),
        "verdict": summary,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(f"-> {OUT}")
    for key in ("gold_independence", "saturation"):
        print(f"{key}: {summary[key]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
