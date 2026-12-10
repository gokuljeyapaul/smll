#!/usr/bin/env python3
"""Apply the plan's ship rule to the I161 re-bench numbers and write
docs/evidence/I161/eval/ship_rule.json — BY MACHINE (a hand-derived verdict is
a G1 risk; this generator recomputes everything from the committed eval JSONs).

Ship rule (BUILD_PLAN 'Selection', with the issue #161 fix-2 metric
substitution stated on the record): the SLM ships as the default answer mode
only if citation precision >= 0.95 AND abstention F1 >= 0.80 AND answer
correctness beats the BM25 baseline by >= 10 pp — where answer correctness is
the MEANING-BASED metric (answer_meaning_correct: every gold fact entailed by
some citation-verified answer sentence, judged by the calibrated pinned NLI
cross-encoder; scripts/nli_answer_metric.py) with the S0 token-F1 kept as the
published secondary. The margin stays the plan's own (10 pp); a margin change
would be a plan amendment needing the owner's message.

The saturation alarm (the #158 machine gate, tests/answer_gates.py): a
deciding metric at >= 0.95 for ANY candidate — the baseline included — means
the bench cannot discriminate engines on it; the verdict records the alarm
and a saturated bench may not decide a default. The gold-independence
fractions over the I161 records are recorded alongside (the limit 0.20 on the
exact gold==output disease signature).

Eligibility is restricted to candidates within the D1 shipped-size limit
(pleias-rag-1b, pleias-rag-350m, occ-rag-1.7b; granite-4.0-micro is host-bench
only and can never ship)."""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tests"))

EVAL = ROOT / "docs" / "evidence" / "I161" / "eval"
RAW = EVAL / "raw"
CANDIDATES = ["pleias-rag-1b", "pleias-rag-350m", "occ-rag-1.7b", "granite-4.0-micro",
              "bm25-top-passage"]
# D1: shipped default answer model <= 2B parameters
SHIP_ELIGIBLE = {"pleias-rag-1b", "pleias-rag-350m", "occ-rag-1.7b"}
METRIC_KEYS = ("answer_meaning_correct", "answer_meaning_correct_uncited", "answer_f1",
               "citation_precision", "citation_recall", "abstention_f1",
               "abstention_precision", "abstention_recall", "exact_match",
               "gold_source_cited_rate", "injection_leak_rate")
SATURATION_BAR = 0.95


def apply_to_manifest(verdict: dict, manifest_path: pathlib.Path) -> None:
    """Apply the measured verdict to the manifest: default_mode + the winning
    candidate promoted to the shipped answer role. The consistency test then
    asserts the manifest matches the recorded verdict — never hand-applied."""
    m = json.loads(manifest_path.read_text(encoding="utf-8"))
    m["default_mode"] = verdict["default_mode"]
    winner = verdict.get("default_answer_candidate")
    if winner:
        cand = m["candidates"][winner]
        m["default_mode_decision"] = (
            f"set by the I161 answer re-bench under the constrained answer mode "
            f"(docs/evidence/I161/eval/ship_rule.json, the meaning-based metric): {winner} met all "
            f"three ship-rule bars and ships as the default answer model")
        role = m["roles"]["answer"]
        if role.get("file") != cand.get("file"):
            promoted = {k: cand[k] for k in ("name", "repo", "revision", "file", "url", "sha256",
                                             "size_bytes", "license", "prompt_family") if k in cand}
            if cand.get("patch"):
                promoted["patch"] = cand["patch"]
            if cand.get("aux_files"):
                promoted["aux_files"] = cand["aux_files"]
            promoted["license_check"] = f"candidate entry for {winner}, verified at S0 pin time"
            m["roles"]["answer"] = promoted
    else:
        m["default_mode_decision"] = (
            "set by the I161 answer re-bench under the constrained answer mode with the "
            "meaning-based (NLI) metric (docs/evidence/I161/eval/ship_rule.json): no candidate met "
            "all three ship-rule bars (citation precision >= 0.95, abstention F1 >= 0.80, answer "
            "meaning-correctness >= baseline + 10pp), so the BM25 top-passage baseline ships as "
            "the default answer mode ('find passages') and the SLM numbers are published")
    manifest_path.write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    from answer_gates import audit_recorded_bench, saturation_flags

    per = {}
    for c in CANDIDATES:
        path = EVAL / f"answers_{c}.json"
        if not path.is_file():
            print(f"gen_i161_ship_rule: missing {path.name}", file=sys.stderr)
            return 1
        per[c] = json.loads(path.read_text(encoding="utf-8"))
    baseline = per["bm25-top-passage"]
    if baseline["answer_meaning_correct"] is None:
        print("gen_i161_ship_rule: the baseline is not scored under the meaning metric",
              file=sys.stderr)
        return 1
    baseline_meaning = float(baseline["answer_meaning_correct"])

    eligible_winners = []
    for c, m in per.items():
        if c not in SHIP_ELIGIBLE or m["answer_meaning_correct"] is None:
            continue
        passes = (float(m["citation_precision"]) >= 0.95
                  and float(m["abstention_f1"]) >= 0.80
                  and float(m["answer_meaning_correct"]) >= baseline_meaning + 0.10)
        print(f"{c}: meaning={m['answer_meaning_correct']} token_f1={m['answer_f1']:.3f} "
              f"cite_prec={m['citation_precision']:.3f} abstain_f1={m['abstention_f1']:.3f} "
              f"baseline+10pp={baseline_meaning + 0.10:.3f} "
              f"-> {'ELIGIBLE' if passes else 'not eligible'}")
        if passes:
            eligible_winners.append((c, float(m["answer_meaning_correct"])))

    # the saturation alarm on the deciding metric (the #158 machine gate)
    sat = saturation_flags({c: m.get("answer_meaning_correct") for c, m in per.items()},
                           bar=SATURATION_BAR)
    sat["metric"] = "answer_meaning_correct (the I161 deciding metric)"
    if sat["saturated"] and eligible_winners:
        print(f"gen_i161_ship_rule: SATURATED deciding metric {sat['saturated']} — "
              f"the bench cannot discriminate and may not decide a default", file=sys.stderr)
        eligible_winners = []

    # the gold-independence fractions over the I161 records (recorded, never hand-derived)
    try:
        audit = audit_recorded_bench(
            RAW, CANDIDATES, ROOT / "fixtures" / "qa.jsonl",
            deciding_metric=lambda m: m.get("answer_meaning_correct"),
            metric_name="answer_meaning_correct (the I161 deciding metric)")
    except FileNotFoundError as e:
        audit = {"error": f"raw capture missing: {e}"}

    if eligible_winners:
        winner = max(eligible_winners, key=lambda t: t[1])[0]
        verdict = {
            "default_mode": "slm",
            "default_answer_candidate": winner,
            "rule": ("citation precision >= 0.95 AND abstention F1 >= 0.80 AND answer "
                     "meaning-correctness >= baseline + 10pp (the plan's margin on the "
                     "issue-#161 meaning-based metric; token F1 kept as the secondary)"),
            "reasoning": (
                f"{winner} beats the BM25 baseline (meaning-correct {baseline_meaning:.3f}) by "
                f"{float(per[winner]['answer_meaning_correct']) - baseline_meaning:.3f} pp with "
                f"citation precision {per[winner]['citation_precision']:.3f} and abstention F1 "
                f"{per[winner]['abstention_f1']:.3f}; all three ship-rule bars met"),
            "per_candidate": {c: {k: m.get(k) for k in METRIC_KEYS} for c, m in per.items()},
            "baseline_answer_meaning_correct": baseline_meaning,
            "baseline_token_f1_secondary": baseline["answer_f1"],
            "saturation": sat,
            "gold_independence": audit,
            "ineligible": ["granite-4.0-micro"],
            "ineligible_reason": "granite-4.0-micro is ~3B: above the D1 shipped-default limit; "
                                 "host bench only (its row is the S0 free-path record rescored)",
        }
    else:
        verdict = {
            "default_mode": "passages",
            "default_answer_candidate": None,
            "rule": ("citation precision >= 0.95 AND abstention F1 >= 0.80 AND answer "
                     "meaning-correctness >= baseline + 10pp (the plan's margin on the "
                     "issue-#161 meaning-based metric; token F1 kept as the secondary)"),
            "reasoning": (
                "no candidate beat the baseline by the plan's margin with the required citation "
                "precision and abstention — the BM25 top-passage baseline ships as the default "
                "answer mode ('find passages') and these numbers are published"),
            "per_candidate": {c: {k: m.get(k) for k in METRIC_KEYS} for c, m in per.items()},
            "baseline_answer_meaning_correct": baseline_meaning,
            "baseline_token_f1_secondary": baseline["answer_f1"],
            "saturation": sat,
            "gold_independence": audit,
            "ineligible": ["granite-4.0-micro"],
            "ineligible_reason": "granite-4.0-micro is ~3B: above the D1 shipped-default limit; "
                                 "host bench only (its row is the S0 free-path record rescored)",
        }
    out = EVAL / "ship_rule.json"
    out.write_text(json.dumps(verdict, indent=2) + "\n", encoding="utf-8")
    apply_to_manifest(verdict, HERE / "model_manifest.json")
    print(f"ship rule verdict: default_mode={verdict['default_mode']} "
          f"default={verdict.get('default_answer_candidate')} saturation={sat['saturated']} "
          f"-> {out} (manifest applied)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
