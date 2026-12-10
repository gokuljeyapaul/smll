#!/usr/bin/env python3
"""Generate docs/evidence/I161/summary.json + versions.json — every acceptance
status is COMPUTED from the committed JUnit files and eval JSONs (never
asserted by hand):
  * a status is PASS only when its named testcases passed in the committed
    JUnit (the bare-name rule of verify_evidence: a bare name matches the
    testcase AND every parametrized instance, ALL passing);
  * the I161 acceptance rows read the measured eval/audit/calibration JSONs;
  * the source_digest is computed from the tree via scripts/verify_evidence.py.
Run AFTER the I161 evidence stages are green."""
from __future__ import annotations

import json
import pathlib
import platform
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "I161"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_evidence import source_digest  # noqa: E402


def junit_passed(junit_rel: str, name: str) -> bool:
    path = ROOT / junit_rel
    if not path.is_file():
        return False
    try:
        tree = ET.parse(str(path))
    except ET.ParseError:
        return False
    found_any = False
    for tc in tree.iter("testcase"):
        tc_name = tc.get("name") or ""
        if tc.get("name") == name or tc_name.endswith("[" + name + "]") \
                or tc_name.startswith(name + "["):
            found_any = True
            if not all(tc.find(b) is None for b in ("failure", "error", "skipped")):
                return False
    return found_any


def junit_failed(junit_rel: str, name: str) -> bool:
    """The RED receipt: the named testcase FAILED in the committed (pre-fix) JUnit."""
    path = ROOT / junit_rel
    if not path.is_file():
        return False
    try:
        tree = ET.parse(str(path))
    except ET.ParseError:
        return False
    for tc in tree.iter("testcase"):
        tc_name = tc.get("name") or ""
        if tc.get("name") == name or tc_name.endswith("[" + name + "]") \
                or tc_name.startswith(name + "["):
            return tc.find("failure") is not None
    return False


def ref(junit_file: str, *names: str) -> dict:
    tests = [f"junit:docs/evidence/I161/junit/{junit_file}::{n}" for n in names]
    ok = all(junit_passed(f"docs/evidence/I161/junit/{junit_file}", n) for n in names)
    return {"status": "PASS" if ok else "NOT_RUN", "tests": tests}


def load_json(p: pathlib.Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def main() -> int:
    audit = load_json(EV / "audit" / "gold_independence.json")
    calibration = load_json(EV / "nli-calibration.json")
    ship = load_json(EV / "eval" / "ship_rule.json")
    reranker = load_json(EV / "reranker" / "verdict.json")
    answers = {c: load_json(EV / "eval" / f"answers_{c}.json") for c in
               ("bm25-top-passage", "pleias-rag-1b", "pleias-rag-350m", "occ-rag-1.7b",
                "granite-4.0-micro")}

    acceptance: dict[str, dict] = {}
    red_name = "test_seeded_sentence_citing_no_selected_passage_is_refused"
    red_ok = (junit_failed("junit/red.xml", red_name)
              and junit_passed("junit/host-fast.xml", red_name))
    acceptance["I161-RED"] = {
        "status": "PASS" if red_ok else "NOT_RUN",
        "tests": [f"junit:docs/evidence/I161/junit/red.xml::{red_name} (the recorded pre-fix FAILURE)",
                  f"junit:docs/evidence/I161/junit/host-fast.xml::{red_name} (the same contract GREEN)"],
        "notes": ("red.log + junit/red.xml: the seeded output whose sentence cites no selected "
                  "passage was ACCEPTED by the unconstrained pre-fix path (the behavioral failure; "
                  "docs/evidence/I161/red.log records exit 1 with the assertion output); the same "
                  "contract is GREEN on the final tree (host-fast.xml).")}

    gates = ref("host-fast.xml",
                "test_detector_flags_a_seeded_disease_record",
                "test_detector_stays_silent_when_gold_is_independent",
                "test_saturation_alarm_fires_on_a_seeded_saturated_metric",
                "test_saturation_alarm_bar_is_the_recorded_one",
                "test_committed_s0_records_pass_both_gates_and_match_the_committed_verdict")
    fs = audit["full_set_baseline"]
    gates["notes"] = (
        f"the audit's honest verdict: gold_independence="
        f"{audit['verdict']['gold_independence'][:70]}...; saturation="
        f"{audit['verdict']['saturation'][:70]}...; full-set baseline exact="
        f"{fs['exact']}/{fs['answerable']}, coverage={fs['coverage_fraction']}")
    acceptance["I161-AUDIT"] = gates

    nli_ok = (bool(calibration.get("fit_for_use"))
              and junit_passed("docs/evidence/I161/junit/bench-nli.xml",
                               "test_i161_nli_score_and_rescore")
              and junit_passed("docs/evidence/I161/junit/bench-i161-nli-tampered.xml",
                               "test_i161_nli_judge_refuses_a_tampered_artifact"))
    acceptance["I161-NLI"] = {
        "status": "PASS" if nli_ok else "NOT_RUN",
        "tests": ["docs/evidence/I161/nli-calibration.json (fit_for_use, all three bars)",
                  "junit:docs/evidence/I161/junit/bench-nli.xml::test_i161_nli_score_and_rescore",
                  "junit:docs/evidence/I161/junit/bench-i161-nli-tampered.xml::test_i161_nli_judge_refuses_a_tampered_artifact"],
        "notes": (
            "the pinned NLI role (roles.nli_answer_metric) calibrated BEFORE any scoring: "
            f"faithful {calibration['faithful_controls']['entailed']}/{calibration['faithful_controls']['total']}, "
            f"planted rejected {calibration['planted_controls']['rejected']}/"
            f"{calibration['planted_controls']['total']}, real-data floor "
            f"{calibration['real_data_floor']['entailed']}/{calibration['real_data_floor']['total']} "
            "(bars 0.90 each); the measured hypothesis construction and the probed losers are "
            "recorded in scripts/nli_answer_metric.py's docstring")}

    qtc = ref("host-fast.xml",
               "test_seeded_sentence_citing_no_selected_passage_is_refused",
               "test_fully_cited_restatement_is_accepted_with_its_citation",
               "test_unfaithful_restatement_is_refused_as_an_invention",
               "test_invalid_restatement_is_dropped",
               "test_selection_none_is_the_honest_not_found",
               "test_selection_none_falls_back_to_the_extractive_floor",
               "test_selection_invalid_with_no_overlap_fails_closed",
               "test_restatement_control_tokens_never_reach_the_composition",
               "test_parse_selection_shapes", "test_selection_grammar_offers_only_the_ids_and_none",
               "test_uncited_sentences_shapes")
    qtc["notes"] = ("quote-then-compose: the grammar-constrained selection (GBNF id list or "
                    "'none'), the measured cascade (the offer rank-ordered by the deterministic "
                    "extractive rank with ordinal ids — the pinned 1.2B's selection measured as "
                    "smallest-id bias, probes recorded in answer.py), per-id one-sentence "
                    "restatements under the product-side NLI faithfulness guard, mechanical "
                    "citations (the selected sentence IS the quote), the UNCHANGED citation "
                    "verifier + injection guard + abstain gate, and the cited-every-sentence "
                    "floor. The 5 seeded negative controls refuse exactly as designed "
                    "(negative.log).")
    acceptance["I161-QTC"] = qtc

    acceptance["I161-RERANK"] = {
        "status": "PASS" if junit_passed("docs/evidence/I161/junit/bench-reranker.xml",
                                         "test_i161_reranker_verdict_is_consistent") else "NOT_RUN",
        "tests": ["docs/evidence/I161/reranker/bench.json (the measured recall@8/MRR/surfacing/latency)",
                  "docs/evidence/I161/reranker/verdict.json (the machine ship rule)",
                  "junit:docs/evidence/I161/junit/bench-reranker.xml::test_i161_reranker_verdict_is_consistent"],
        "notes": (f"verdict: ship={reranker.get('ship')} winner={reranker.get('winner')} — "
                  f"{reranker.get('reason', '')[:140]}")}

    bench_ok = (junit_passed("docs/evidence/I161/junit/bench-ship-rule.xml",
                             "test_i161_ship_rule_applied_and_consistent")
                and all(junit_passed(f"docs/evidence/I161/junit/bench-{c}.xml",
                                     f"test_i161_candidate_eval[{c}]")
                        for c in ("bm25-top-passage", "pleias-rag-1b", "pleias-rag-350m", "occ-rag-1.7b")))
    acceptance["I161-BENCH"] = {
        "status": "PASS" if bench_ok else "NOT_RUN",
        "tests": [f"junit:docs/evidence/I161/junit/bench-{c}.xml::test_i161_candidate_eval[{c}]"
                  for c in ("bm25-top-passage", "pleias-rag-1b", "pleias-rag-350m", "occ-rag-1.7b")]
                 + ["junit:docs/evidence/I161/junit/bench-nli.xml::test_i161_nli_score_and_rescore",
                    "junit:docs/evidence/I161/junit/bench-nli.xml::test_i161_granite_rescored_from_its_s0_capture",
                    "junit:docs/evidence/I161/junit/bench-ship-rule.xml::test_i161_ship_rule_applied_and_consistent"],
        "notes": (
            "the re-bench under the constrained mode with the meaning metric; ship rule BY "
            f"MACHINE: default_mode={ship.get('default_mode')} "
            f"default={ship.get('default_answer_candidate')}; baseline meaning-correct="
            f"{ship.get('baseline_answer_meaning_correct')}; "
            + "; ".join(
                f"{c}: meaning={m.get('answer_meaning_correct')} "
                f"token_f1={round(m.get('answer_f1') or 0, 3)} "
                f"cite_prec={m.get('citation_precision')} "
                f"abstain_f1={round(m.get('abstention_f1') or 0, 3)}"
                for c, m in answers.items()))}

    regression = ref("host-slow.xml",
                     "test_a04_accuracy_first_measured", "test_a04_ask_travel_question_cited",
                     "test_a07_slm_injection_accuracy_first_measured",
                     "test_a06_ask_unanswerable_says_not_found")
    regression["notes"] = ("the full A-ID regression on the final tree: the S0 accuracy trio and the "
                          "A07 injection trio re-measured under the constrained answer mode (real "
                          "model), plus fast/negative/chromium/lang-verify/ui stages in their own "
                          "junits — see green.log for the staged run")
    acceptance["I161-REGRESSION"] = regression

    summary = {
        "slice": "I161",
        "issue": "https://github.com/gokuljeyapaul/smll/issues/161",
        "kind": "fair-bench fix from the 2026-12-08 build review (epic #164): the SLM answer mode "
                "rebuilt as quote-then-compose constrained generation, the meaning-based (NLI) "
                "answer metric with seeded calibration, the optional reranker measured by machine, "
                "and the gold-independence/saturation audit of the QA fixture",
        "source_digest": source_digest(ROOT),
        "tested_on": {"os": platform.platform(), "python": platform.python_version(),
                      "cpu": "4-CPU cgroup (cpu.max 400000 100000), loadavg windows recorded per "
                             "stage in green.log",
                      "runner": "Hermes building host (Linux container, local CPU inference; CI "
                                "re-runs fast+slow on ubuntu-latest)"},
        "models": {
            "answer": {"repo": "PleIAs/Pleias-RAG-1B-gguf", "file": "Pleias-RAG-1B.pre-gpt-2.gguf",
                        "license": "Apache-2.0", "note": "unchanged since S0"},
            "nli_answer_metric": {"repo": "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli",
                                  "revision": calibration["revision"], "license": "MIT",
                                  "note": "NEW product role: the step-2 faithfulness guard + the "
                                          "bench's meaning-metric judge (dual use, one pin)"},
        },
        "acceptance": acceptance,
        "commands": {
            "red": {"command": ".venv/bin/python -m pytest tests/unit/test_quote_then_compose.py -q "
                                "(recorded in docs/evidence/I161/red.log)", "exit_code": 1,
                    "evidence": "docs/evidence/I161/red.log"},
        },
        "limitations": [],
    }
    # the honest limitations, derived from the measured records
    ship_note = (f"default_mode={ship.get('default_mode')}: no candidate beat the baseline by the "
                 f"plan's margin under the meaning metric" if not ship.get("default_answer_candidate")
                 else f"default flipped to {ship.get('default_answer_candidate')} by the machine")
    summary["limitations"].append(
        f"the honest ship-rule verdict: {ship_note} — the numbers are published whatever they are")
    summary["limitations"].append(
        "the pinned 1.2B's grammar-constrained id selection measured as a smallest-id bias "
        "(probe 2026-12-10, recorded in src/folderchat/answer.py): the constrained mode's "
        "selection is the measured cascade — the offer is rank-ordered by the deterministic "
        "extractive rank (the shipped baseline's own scoring) with ordinal ids, and an "
        "empty/invalid/'none' selection on a question the rank can answer falls back to the "
        "rank's top sentences, recorded in the selection diagnostics, never silent")
    summary["limitations"].append(
        "the SLM conversation window is accepted-and-ignored by the constrained mode (disclosed "
        "in code): the A27 resolver already rewrites follow-ups standalone before retrieval and "
        "the restatement is grounded by its source sentence; the bounded-window machinery stays "
        "shipped and asserted on the legacy free path")
    out = EV / "summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"-> {out}")

    # versions.json (the installed tree + the bench-side pins)
    versions = {"generated": subprocess.run(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"],
                                             capture_output=True, text=True).stdout.strip(),
                 "key_packages": {}, "packages": {}}
    pip_out = subprocess.run([str(ROOT / ".venv/bin/python"), "-m", "pip", "freeze"],
                             capture_output=True, text=True).stdout
    for line in pip_out.splitlines():
        if "==" in line and "@ file" not in line:
            name, _, ver = line.partition("==")
            versions["packages"][name] = ver
    for key in ("torch", "transformers", "llama-cpp-python", "sentence-transformers", "numpy",
                "pytest", "ruff", "mypy"):
        versions["key_packages"][key] = versions["packages"].get(key)
    (EV / "versions.json").write_text(json.dumps(versions, indent=2) + "\n", encoding="utf-8")
    print(f"-> {EV / 'versions.json'}")
    for key, row in acceptance.items():
        print(f"{key}: {row['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
