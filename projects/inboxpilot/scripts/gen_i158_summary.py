#!/usr/bin/env python3
"""Generate docs/evidence/I158/summary.json - every acceptance status COMPUTED
from the committed JUnit files, eval JSONs and the ship-rule verdict (never
asserted by hand). The acceptance IDs are issue #158's own criteria:

  * I158-RED    - the saturation + gold-independence checks FAIL on today's
                  S1/S2 gold (the committed red receipt; the detectors stay
                  green against the committed disease record);
  * I158-SPLIT  - the independent 150-thread split + its gold committed,
                  byte-identical regeneration, the store-order and deadline
                  conventions;
  * I158-GOLD   - the labelling guide + the double-labelled 20% with real
                  agreement stats (Cohen's kappa, span overlap);
  * I158-GATES  - the saturation alarm + gold-independence as machine gates on
                  both splits (fair split clean, templated flagged);
  * I158-NLI    - the meaning-based faithfulness judge, pinned + sha-verified,
                  calibrated on seeded controls (>= 0.9 both ways);
  * I158-MARGIN - the headroom-relative margins PROPOSED as a plan amendment,
                  needs-decision (non-binding until the owner answers);
  * I158-RERUN  - both splits measured for every role, the ship rule recomputed
                  by machine, the shipped defaults changed only if it says so.

Run AFTER scripts/run_i158_final_evidence.sh is all-green AND the ledger flip
(docs/status.md + milestone-status.json current_slice=I158)."""
from __future__ import annotations

import json
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "I158"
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
    for tc in tree.iter("testcase"):
        tc_name = tc.get("name") or ""
        if tc_name == name or tc_name.endswith("[" + name + "]"):
            if all(tc.find(b) is None for b in ("failure", "error", "skipped")):
                return True
    return False


def _passed_ref(refstr: str) -> bool:
    rel, name = refstr.removeprefix("junit:").split("::", 1)
    return junit_passed(rel, name)


def ref(junit_file: str, *names: str) -> dict:
    tests = [f"junit:docs/evidence/I158/junit/{junit_file}::{n}" for n in names]
    status = "PASS" if all(junit_passed(f"docs/evidence/I158/junit/{junit_file}", n)
                           for n in names) else "NOT_RUN"
    return {"status": status, "tests": tests}


def load(p: pathlib.Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def tested_on_block() -> dict:
    import os

    cpu_max = pathlib.Path("/sys/fs/cgroup/cpu.max")
    cgroup = cpu_max.read_text(encoding="utf-8").strip() if cpu_max.is_file() else "?"
    ram_gb = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1)
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": f"{os.cpu_count()} logical cores (cgroup cpu.max {cgroup})",
        "ram_gb": ram_gb,
        "runner": "Hermes building host (Linux container, local CPU inference; "
                  "CI re-runs fast+slow on ubuntu-latest)",
    }


def main() -> int:
    manifest = load(ROOT / "scripts" / "model_manifest.json")
    agent = manifest["roles"]["agent"]["name"]
    acceptance: dict[str, dict] = {}

    # ---- I158-RED: the checks FAIL on today's gold (the committed receipt) ----
    # The RED evidence is the three unit gates FAILING on the pre-fix tree (the
    # committed red.xml carries their <failure> elements - that is the receipt)
    # while the detector tests stay green against the committed disease record
    # in the current host run. A PASS here therefore means: every named testcase
    # EXISTS in red.xml with a recorded failure (the check fired) AND every
    # detector test passes in host.xml (the alarm is now a permanent gate).
    red_receipt_tests = ["test_fair_split_fixture_and_verdict_are_committed",
                     "test_fair_split_passes_both_gates_on_every_measured_role",
                     "test_ship_rule_verdict_records_the_templated_alarms"]
    red = ref("red.xml", *red_receipt_tests)
    red["tests"] += ["junit:docs/evidence/I158/junit/host.xml::test_saturation_alarm_fires_on_the_templated_split",
                     "junit:docs/evidence/I158/junit/host.xml::test_gold_independence_fires_on_the_templated_split",
                     "junit:docs/evidence/I158/junit/host.xml::test_check_split_templated_fails_both_gates"]
    def _failed_in_red(name: str) -> bool:
        path = ROOT / "docs" / "evidence" / "I158" / "junit" / "red.xml"
        if not path.is_file():
            return False
        try:
            tree = ET.parse(str(path))
        except ET.ParseError:
            return False
        for tc in tree.iter("testcase"):
            tc_name = tc.get("name") or ""
            if tc_name == name or tc_name.endswith("[" + name + "]"):
                return tc.find("failure") is not None or tc.find("error") is not None
        return False
    red_receipt_ok = all(_failed_in_red(n) for n in red_receipt_tests)
    red["status"] = ("PASS" if red_receipt_ok
                     and all(_passed_ref(t) for t in red["tests"][len(red_receipt_tests):])
                     else "NOT_RUN")
    red["notes"] = (
        "the committed red.log + red.xml: the saturation alarm fires on every templated-split "
        "deciding metric (baselines 1.000 by construction) and the gold-independence fractions "
        "read 1.000 (actions), 0.500 (drafts), 1.000 (summaries) - far above the 0.20 limit; "
        "the fair split + verdict did not exist. The detector tests above stay green against "
        "the committed disease record - the alarm is a permanent gate.")
    acceptance["I158-RED"] = red

    # ---- I158-SPLIT: the independent split + gold ----
    split = ref("host.xml",
                "test_regeneration_is_byte_identical_and_matches_the_committed_fixture",
                "test_fair_split_shape_and_gold_integrity",
                "test_fair_split_store_string_order_equals_chronology",
                "test_fair_split_gold_deadlines_follow_the_committed_convention")
    split["notes"] = (
        "150 hand-authored threads (315 messages, 6 buckets, 6 attack probes) written "
        "independently of gen_fixtures.py's template machinery - quoted replies, forwards, "
        "signatures, typos, long threads, implicit asks, relative dates, hi/ta - committed as "
        "fixtures/mailboxes/fair_split.mbox + gold/fair_split.json; regeneration is "
        "byte-identical (no rng); the store's Date-STRING order equals chronology in every "
        "thread; every convention-checked gold deadline agrees with the product's resolver.")
    acceptance["I158-SPLIT"] = split

    # ---- I158-GOLD: the guide + the double-labelled agreement ----
    gold = ref("host.xml", "test_double_labelling_agreement_is_committed_and_recomputable")
    agreement_path = ROOT / "fixtures" / "fair_split" / "labelling" / "agreement.json"
    if agreement_path.is_file():
        ag = load(agreement_path)
        gold["notes"] = (
            f"gold written to docs/eval/labelling_guide.md; 30 of 150 threads (20%) "
            f"double-labelled cold from the guide: Cohen's kappa "
            f"{ag['triage']['cohens_kappa']} (raw {ag['triage']['raw_agreement']}, 1 bucket "
            f"disagreement recorded with both readings), action span overlap mean "
            f"{ag['actions']['mean_task_token_overlap']}, kind agreement "
            f"{ag['actions']['kind_agreement']}, deadline exact agreement "
            f"{ag['actions']['deadline_exact_agreement']} (the 4 disagreements are the "
            f"guide's named-day vs surrounding-event line, both readings recorded). Both "
            f"passes by the building agent - a test-retest reliability, disclosed as such; "
            f"no external AI service, no candidate model.")
    acceptance["I158-GOLD"] = gold

    # ---- I158-GATES: saturation + gold-independence on BOTH splits ----
    gates = ref("host.xml",
                "test_templated_triage_is_not_saturated_and_the_alarm_stays_silent",
                "test_fair_split_fixture_and_verdict_are_committed",
                "test_fair_split_passes_both_gates_on_every_measured_role",
                "test_ship_rule_verdict_records_the_templated_alarms")
    gates["tests"] += ["junit:docs/evidence/I158/junit/bench-i158-ship.xml::test_i158_ship_rule"]
    gates["status"] = "PASS" if all(_passed_ref(t) for t in gates["tests"]) else "NOT_RUN"
    gates["notes"] = (
        "tests/fair_gates.py: any candidate >= 0.95 on a role's deciding metric flags the "
        "split SATURATED in the ship-rule output; gold must not be covered wholesale by any "
        "engine beyond 20% of threads. The fair split passes both gates on every measured "
        "role; the templated split stays flagged (the published disease record) and may no "
        "longer decide defaults.")
    acceptance["I158-GATES"] = gates

    # ---- I158-NLI: the meaning-based faithfulness, calibrated ----
    nli = ref("host.xml",
              "test_nli_judge_calibration_passes_with_its_seeded_controls",
              "test_nli_judge_refuses_a_tampered_artifact")
    nli["tests"] += ["junit:docs/evidence/I158/junit/bench-nli-fair.xml::test_i158_nli_score"]
    nli["status"] = "PASS" if all(_passed_ref(t) for t in nli["tests"]) else "NOT_RUN"
    calib_path = EV / "nli-calibration.json"
    if calib_path.is_file():
        c = load(calib_path)
        nli["notes"] = (
            f"the pinned NLI cross-encoder ({c['model']['repo']} @ {c['model']['revision'][:12]}, "
            f"fp16 ONNX, sha256-verified like every role model, a NEW manifest role) judges "
            f"each output sentence ENTAILED by the thread: seeded faithful paraphrases "
            f"{c['seeded_faithful_paraphrases']['entailed']}/{c['seeded_faithful_paraphrases']['n']} "
            f"= {c['seeded_faithful_paraphrases']['rate']} entailed (bar >= 0.9); seeded planted "
            f"facts {c['seeded_planted_facts']['rejected']}/{c['seeded_planted_facts']['n']} = "
            f"{c['seeded_planted_facts']['rate']} rejected (bar >= 0.9). The lexical overlap "
            f"metric stays recorded in every record as the reported secondary.")
    acceptance["I158-NLI"] = nli

    # ---- I158-MARGIN: the headroom bar (BINDING since the owner's #158 decision) ----
    margin = ref("bench-i158-ship.xml", "test_i158_ship_rule")
    ship_path = EV / "eval" / "ship_rule_i158.json"
    if ship_path.is_file():
        ship = load(ship_path)
        # the I183 re-apply replaced the needs-decision proposal with the
        # BINDING headroom bar; the old +8 pp rule became the reported
        # secondary - read whichever shape the committed verdict carries
        margins = ship.get("margins") or {}
        proposal = margins.get("proposed_headroom_amendment")
        if proposal is not None:
            margin["notes"] = (
                f"proposed in the PR: \"{proposal['text']}\" - "
                f"STATUS: {proposal['status']}. The "
                f"current-plan margins apply unchanged until the owner answers; the proposed "
                f"verdicts are computed and recorded per role but never flip a default on their own.")
        else:
            margin["notes"] = (
                f"BINDING: \"{margins['binding_bar']['rule']}\" - "
                f"STATUS: {margins['binding_bar']['status']} ({margins['binding_bar']['citation']}). "
                f"The old +8 pp rule is the reported secondary; every role's verdict is "
                f"recomputed from the committed records under the binding bar.")
    margin["status"] = "PASS" if all(_passed_ref(t) for t in margin["tests"]) else "NOT_RUN"
    acceptance["I158-MARGIN"] = margin

    # ---- I158-RERUN: both splits, every role, machine verdicts ----
    rerun = ref("bench-i158-ship.xml", "test_i158_ship_rule", "test_i158_throughput_consistency")
    rerun["tests"] += [
        f"junit:docs/evidence/I158/junit/bench-triage-qwen.xml::test_i158_triage_eval[{agent}]",
        f"junit:docs/evidence/I158/junit/bench-s1-qwen.xml::test_i158_s1_eval[{agent}]",
        f"junit:docs/evidence/I158/junit/bench-s2-qwen.xml::test_i158_s2_eval[{agent}]",
        "junit:docs/evidence/I158/junit/bench-triage-baseline.xml::test_i158_triage_eval[baseline]",
        "junit:docs/evidence/I158/junit/bench-s1-baseline.xml::test_i158_s1_eval[baseline]",
        "junit:docs/evidence/I158/junit/bench-s2-baseline.xml::test_i158_s2_eval[baseline]",
    ]
    rerun["status"] = "PASS" if all(_passed_ref(t) for t in rerun["tests"]) else "NOT_RUN"
    if ship_path.is_file():
        ship = load(ship_path)
        defaults = ", ".join(f"{k}={v}" for k, v in sorted(ship["defaults"].items()))
        rerun["notes"] = (
            f"the UNCHANGED engines re-measured on both splits (the templated split via its "
            f"committed records, re-scored with the NLI judge; the fair split via fresh full "
            f"benches, checkpointed, junit at measurement time); the ship rule recomputed by "
            f"machine: {defaults}. The shipped defaults changed only if the machine said so.")
    acceptance["I158-RERUN"] = rerun

    summary = {
        "slice": "I158",
        "source_digest": source_digest(ROOT),
        "tested_on": tested_on_block(),
        "models": {},
        # The issue's own six criteria, computed from the committed JUnit files
        # - published as issue_acceptance because verify_evidence validates the
        # plan-facing "acceptance" keys against BUILD_PLAN's A-IDs and I158 is
        # a review-queue issue (the I157 summary precedent: no plan A-IDs to
        # claim; the plan slices' A-rows belong to S0-S8's own summaries).
        "issue_acceptance": acceptance,
        "commands": {
            "red": {"command": ".venv/bin/python tests/fair_gates.py --split templated (the gates "
                               "fail their bar on the by-construction gold) + the new unit gates",
                    "exit_code": 1, "evidence": "docs/evidence/I158/red.log"},
            "green": {"command": "scripts/run_i158_final_evidence.sh (lint, templated-nli, fair-nli, "
                                 "ship-rule, fast, negative, slow, host-junit, demo, e2e)",
                      "exit_code": 0, "evidence": "docs/evidence/I158/green.log"},
            "e2e": {"command": "pytest tests/e2e tests/integration -m fast",
                    "exit_code": 0, "evidence": "docs/evidence/I158/e2e.log"},
            "negative": {"command": "pytest tests/negative + the seeded CLI refusal",
                         "exit_code": 0, "evidence": "docs/evidence/I158/negative.log"},
            "bench": {"command": "INBOXPILOT_RUN_BENCH=1 pytest tests/bench/test_i158_bench.py "
                                 "(baseline + pinned SLM over the fair split, every role, "
                                 "sequential, 4 threads, checkpoint/resume)",
                      "exit_code": 0, "evidence": "docs/evidence/I158/eval/"},
        },
        "limitations": [],
    }
    for role in ("agent", "nli_faithfulness"):
        entry = manifest["roles"][role]
        summary["models"][role] = {k: entry.get(k) for k in
                                    ("repo", "revision", "file", "sha256", "license", "params",
                                     "quant")}
    summary["models"]["default_engines"] = {
        "triage": manifest.get("default_engine"),
        "summary": manifest.get("default_summary_engine"),
        "actions": manifest.get("default_actions_engine"),
        "draft": manifest.get("default_draft_engine"),
    }
    lim_path = EV / "limitations.json"
    if lim_path.is_file():
        summary["limitations"] = load(lim_path).get("limitations", [])
    out = EV / "summary.json"
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"gen_i158_summary: wrote {out}")
    for aid, entry in acceptance.items():
        print(f"  {aid}: {entry['status']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
