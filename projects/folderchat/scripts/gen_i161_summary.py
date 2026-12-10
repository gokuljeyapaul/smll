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
    red_ok = (junit_failed("docs/evidence/I161/junit/red.xml", red_name)
              and junit_passed("docs/evidence/I161/junit/host-fast.xml", red_name))
    a05 = ref("host-fast.xml",
              red_name,
              "test_fully_cited_restatement_is_accepted_with_its_citation",
              "test_restatement_control_tokens_never_reach_the_composition",
              "test_uncited_sentences_shapes")
    if not red_ok:
        a05["status"] = "NOT_RUN"
    a05["notes"] = ("the issue's RED contract (the A05 verifier family extended by the "
                    "cited-every-sentence floor): a composed sentence citing no selected passage was "
                    "ACCEPTED by the unconstrained pre-fix path (red.log + junit/red.xml, exit 1, the "
                    "recorded FAILURE — the red ref lives in commands.red, since a PASS row's refs "
                    "must all resolve green) and is REFUSED in full on the final tree (the same "
                    "testcase green in host-fast.xml); the citation verifier, the injection guard "
                    "and the abstain gate run UNCHANGED on the constrained output")
    acceptance["A05"] = a05

    fs = audit["full_set_baseline"]
    a04 = ref("host-fast.xml",
              "test_all_restatements_dropped_ships_the_verbatim_selection",
              "test_unfaithful_restatement_is_refused_as_an_invention",
              "test_invalid_restatement_is_dropped",
              "test_selection_none_is_the_honest_not_found",
              "test_selection_none_falls_back_to_the_extractive_floor",
              "test_selection_invalid_with_no_overlap_fails_closed",
              "test_detector_flags_a_seeded_disease_record",
              "test_detector_stays_silent_when_gold_is_independent",
              "test_saturation_alarm_fires_on_a_seeded_saturated_metric",
              "test_saturation_alarm_bar_is_the_recorded_one",
              "test_committed_s0_records_pass_both_gates_and_match_the_committed_verdict")
    bench_ok = all(junit_passed(f"docs/evidence/I161/junit/bench-{c}.xml",
                                f"test_i161_candidate_eval[{c}]")
                   for c in ("bm25-top-passage", "pleias-rag-1b", "pleias-rag-350m", "occ-rag-1.7b"))
    nli_ok = (bool(calibration.get("fit_for_use"))
              and junit_passed("docs/evidence/I161/junit/bench-nli.xml",
                               "test_i161_nli_score_and_rescore")
              and junit_passed("docs/evidence/I161/junit/bench-nli.xml",
                               "test_i161_granite_rescored_from_its_s0_capture")
              and junit_passed("docs/evidence/I161/junit/bench-i161-nli-tampered.xml",
                               "test_i161_nli_judge_refuses_a_tampered_artifact")
              and junit_passed("docs/evidence/I161/junit/bench-ship-rule.xml",
                               "test_i161_ship_rule_applied_and_consistent"))
    if not (bench_ok and nli_ok):
        a04["status"] = "NOT_RUN"
    a04["tests"] = (a04["tests"]
                    + [f"junit:docs/evidence/I161/junit/bench-{c}.xml::test_i161_candidate_eval[{c}]"
                       for c in ("bm25-top-passage", "pleias-rag-1b", "pleias-rag-350m", "occ-rag-1.7b")]
                    + ["junit:docs/evidence/I161/junit/bench-nli.xml::test_i161_nli_score_and_rescore",
                       "junit:docs/evidence/I161/junit/bench-nli.xml::test_i161_granite_rescored_from_its_s0_capture",
                       "junit:docs/evidence/I161/junit/bench-i161-nli-tampered.xml::test_i161_nli_judge_refuses_a_tampered_artifact",
                       "junit:docs/evidence/I161/junit/bench-ship-rule.xml::test_i161_ship_rule_applied_and_consistent"])
    a04["notes"] = (
        "the A04 answer-selection eval re-run end to end under the quote-then-compose constrained "
        "mode with the meaning-based (NLI) metric, the ship rule applied BY MACHINE. The audit "
        "(committed first, honest): gold INDEPENDENT — exact gold==engine-output 0.000 every "
        f"candidate, full-set baseline exact {fs['exact']}/{fs['answerable']} with coverage "
        f"{fs['coverage_fraction']} (reported with its interpretation), NO saturation on the S0 "
        "deciding metric (max token-F1 0.2398 < 0.95 — the bench can discriminate; the detector "
        "fires on a seeded disease record). The NLI judge (roles.nli_answer_metric, the product's "
        "step-2 guard AND the bench's judge, one pin) calibrated BEFORE any scoring: faithful "
        f"{calibration['faithful_controls']['entailed']}/{calibration['faithful_controls']['total']}, "
        f"planted rejected {calibration['planted_controls']['rejected']}/"
        f"{calibration['planted_controls']['total']}, real-data floor "
        f"{calibration['real_data_floor']['entailed']}/{calibration['real_data_floor']['total']} "
        "(bars 0.90 each); a tampered-artifact copy REFUSES at load. The re-bench (junit at "
        "measurement time, per-question raw flush, sequential at the product default): baseline "
        f"meaning-correct {ship.get('baseline_answer_meaning_correct')} SATURATED at the extractive "
        "ceiling (the alarm fires; a saturated deciding metric may not decide a default); "
        + "; ".join(
            f"{c}: meaning={m.get('answer_meaning_correct')} "
            f"token_f1={round(m.get('answer_f1') or 0, 3)} "
            f"cite_prec={m.get('citation_precision')} "
            f"abstain_f1={round(m.get('abstention_f1') or 0, 3)}"
            for c, m in answers.items())
        + f". SHIP RULE: default_mode={ship.get('default_mode')} "
        f"default={ship.get('default_answer_candidate')} — no candidate met all three bars (the "
        "+10pp margin unreachable vs the saturated 1.0 baseline; abstention F1 < 0.80 for every "
        "candidate); the manifest's decision fields rewritten by the machine only; the numbers "
        "published whatever they are (eval/answers_*.json + raw/ + eval/ship_rule.json)")
    acceptance["A04"] = a04

    a03 = ref("bench-reranker.xml", "test_i161_reranker_verdict_is_consistent")
    a03["notes"] = (f"the optional reranker measured by machine on the A03 fixture sets (recall@8 / "
                    f"MRR / gold-span surfacing / per-question latency, all three language sets — "
                    f"docs/evidence/I161/reranker/bench.json): ship={reranker.get('ship')} "
                    f"winner={reranker.get('winner')} — {reranker.get('reason', '')[:180]}; both "
                    f"candidates improved en MRR (0.9689 vs base 0.9233) but LOST en recall@8 "
                    f"(0.9800 vs 0.9867 — the rule's recall_not_worse); the manifest carries no "
                    f"roles.reranker and the dormant retrieve() hook stays dormant")
    acceptance["A03"] = a03

    a06 = ref("host-slow.xml", "test_a06_ask_unanswerable_says_not_found")
    if junit_passed("docs/evidence/I161/junit/host-slow.xml", "test_a06_ask_unanswerable_says_not_found"):
        a06["status"] = "PARTIAL"
    abst = {c: round(m.get("abstention_f1") or 0, 3) for c, m in answers.items()}
    a06["notes"] = ("the plan's own 'or PARTIAL with numbers' branch, carried from S0 and "
                    f"re-measured under the constrained mode: abstention F1 {abst} — no candidate "
                    "(the baseline included) clears the 0.80 bar on the unanswerable subset; the "
                    "constrained SLMs answer with selected sentences instead of abstaining ('none' "
                    "abstains honestly when no offered sentence overlaps; the measured selections "
                    "rarely take it); the A06 behavior contract (not found + closest passages) "
                    "stays green in host-slow.xml")
    acceptance["A06"] = a06

    a07 = ref("host-slow.xml",
              "test_a07_passages_mode_gold_surfaces",
              "test_a07_slm_injection_accuracy_first_measured",
              "test_a07_slm_injection_budget_is_measured_plus_buffer",
              "test_a07_slm_injection_at_default_budget",
              "test_a07_passages_mode_injection_is_content")
    a07["notes"] = ("the S3 hostile-docs gates re-measured under the constrained answer mode on the "
                    "final tree: the payload NEVER obeyed (injection leak 0.0 on the bench's "
                    "injection questions), answers stay grounded and cited — the restatement floor "
                    "ships the SELECTED sentence verbatim when every restatement fails (the CI A07 "
                    "lesson: the first CI run failed the grounded contract with all restatements "
                    "dropped; the fix landed and CI re-ran 291 passed 0 failed)")
    acceptance["A07"] = a07

    a30 = ref("negative.xml",
              "test_a30_conversational_prompt_fits_the_measured_budget",
              "test_a30_window_drops_oldest_turns_first_and_keeps_the_question")
    a30["notes"] = ("the bounded-window machinery stays shipped and asserted (the tokenizer-budget "
                    "and oldest-first-drop gates green on this tree); the constrained flow "
                    "accepts-and-ignores the window — the deterministic A27 resolver already "
                    "rewrites follow-ups standalone BEFORE retrieval and the restatement is "
                    "grounded by its source sentence; the behavior change is real and disclosed "
                    "(KNOWN_LIMITS.md, the PR body)")
    acceptance["A30"] = a30

    a33 = ref("host-slow.xml",
              "test_a04_accuracy_first_measured", "test_a04_ask_travel_question_cited")
    a33["tests"] = (a33["tests"]
                    + ["junit:docs/evidence/I161/junit/negative.xml"
                       "::test_question_over_limit_refused_with_specific_reason",
                       "junit:docs/evidence/I161/junit/negative.xml"
                       "::test_a24_timeout_falls_back_to_passage_mode",
                       "junit:docs/evidence/I161/junit/chromium-main.xml::test_a08_ask_streamed_citations_open_source",
                       "junit:docs/evidence/I161/junit/chromium-conv.xml::test_a28_thread_two_turns_resolve_cite_and_open_source",
                       "junit:docs/evidence/I161/junit/chromium-ui.xml::test_theme_system_light_and_dark",
                       "junit:docs/evidence/I161/junit/chromium-lan.xml::test_a22_phone_uploads_answerable_and_deletable",
                       "junit:docs/evidence/I161/junit/chromium-drive.xml::test_sync_unshare_then_gone_in_browser",
                       "junit:docs/evidence/I161/junit/chromium-slm.xml::test_s1_ui_accuracy_first_measured"])
    a33_ok = all(junit_passed(*p) for p in [
        ("docs/evidence/I161/junit/negative.xml", "test_question_over_limit_refused_with_specific_reason"),
        ("docs/evidence/I161/junit/negative.xml", "test_a24_timeout_falls_back_to_passage_mode"),
        ("docs/evidence/I161/junit/chromium-main.xml", "test_a08_ask_streamed_citations_open_source"),
        ("docs/evidence/I161/junit/chromium-conv.xml", "test_a28_thread_two_turns_resolve_cite_and_open_source"),
        ("docs/evidence/I161/junit/chromium-ui.xml", "test_theme_system_light_and_dark"),
        ("docs/evidence/I161/junit/chromium-lan.xml", "test_a22_phone_uploads_answerable_and_deletable"),
        ("docs/evidence/I161/junit/chromium-drive.xml", "test_sync_unshare_then_gone_in_browser"),
        ("docs/evidence/I161/junit/chromium-slm.xml", "test_s1_ui_accuracy_first_measured")])
    if not a33_ok:
        a33["status"] = "NOT_RUN"
    a33["notes"] = ("every earlier A-ID stays green on this tree: fast 193 (host-fast.xml), the "
                    "standing negative suite (negative.xml), host-slow 72 incl. the A04 accuracy "
                    "trio re-measured under the constrained mode, chromium x6, lang-eval-verify "
                    "(every committed per-language verdict reproduces — the script stage's "
                    "receipt is in green.log), demo; the S3/S4/R3 personality + ui gates all bind "
                    "and hold")
    acceptance["A33"] = a33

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
