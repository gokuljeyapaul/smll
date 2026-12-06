#!/usr/bin/env python3
"""Generate docs/evidence/S1/summary.json - every acceptance status is COMPUTED
from the committed JUnit files and eval JSONs (never asserted by hand):
  * a status is PASS only when its named testcases passed in the committed JUnit;
  * A05/A06 additionally read the measured S1 eval JSONs and the ship-rule verdict;
  * the source_digest is computed from the tree via scripts/verify_evidence.py.
Run AFTER scripts/run_s1_final_evidence.sh is all-green AND the ledger flip
(docs/status.md + milestone-status.json current_slice=S1) - the flip happens
first by convention; verify_evidence binds the digest to the current slice."""
from __future__ import annotations

import json
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "S1"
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


def ref(junit_file: str, *names: str) -> dict:
    tests = [f"junit:docs/evidence/S1/junit/{junit_file}::{n}" for n in names]
    status = "PASS" if all(junit_passed(f"docs/evidence/S1/junit/{junit_file}", n) for n in names) \
        else "NOT_RUN"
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
    eval_dir = EV / "eval"
    manifest = load(ROOT / "scripts" / "model_manifest.json")
    agent = manifest["roles"]["agent"]["name"]
    acceptance: dict[str, dict] = {}

    # ---- A05: summaries - faithfulness >= 0.95, key-fact coverage >= 0.80 ----
    a05 = ref("host.xml",
              "test_extractive_summary_is_faithful_and_covers_gold",
              "test_thread_command_shows_summary_and_actions",
              "test_summary_covers_every_demo_thread",
              "test_s1_real_model_summaries_schema_valid_on_ci_subset")
    a05["tests"] += [
        "junit:docs/evidence/S1/junit/negative.xml::test_invalid_summary_output_falls_back_to_extractive_flagged",
        "junit:docs/evidence/S1/junit/negative.xml::test_cli_summary_with_missing_model_dir_fails_closed_visible",
        "junit:docs/evidence/S1/junit/bench-s1-baseline.xml::test_s1_eval[baseline]",
        f"junit:docs/evidence/S1/junit/bench-s1-{agent}.xml::test_s1_eval[{agent}]",
        "junit:docs/evidence/S1/junit/bench-s1-ship.xml::test_a05_a06_s1_ship_rule",
        "junit:docs/evidence/S1/junit/bench-s1-ship.xml::test_s1_throughput_consistency",
    ]
    a05["status"] = "PASS" if all(_passed_ref(r) for r in a05["tests"]) else "NOT_RUN"
    if (eval_dir / "ship_rule_s1.json").is_file():
        ship = load(eval_dir / "ship_rule_s1.json")
        base = load(eval_dir / "s1_baseline.json")
        slm = load(eval_dir / f"s1_{agent}.json")
        engine = ship["default_summary_engine"]
        rec = base if engine != "slm" else slm
        a05["notes"] = (
            f"shipped summary engine: {engine} (the S1 ship rule, applied by machine); measured on "
            f"the full 150-thread gold set: faithfulness {rec['summary']['faithfulness']}, key-fact "
            f"coverage {rec['summary']['key_fact_coverage']} "
            f"({rec['summary']['facts_covered']}/{rec['summary']['facts_total']} facts); the pinned "
            f"SLM ({agent}) measured faithfulness {slm['summary']['faithfulness']} / coverage "
            f"{slm['summary']['key_fact_coverage']} - {ship['decisions']['summary']}")
    else:
        a05["notes"] = "S1 ship rule not yet recorded"
    acceptance["A05"] = a05

    # ---- A06: actions/deadlines F1 >= 0.80 with resolved dates ----
    a06 = ref("host.xml",
              "test_plain_weekday_is_the_next_occurrence_strictly_after",
              "test_next_weekday_is_the_following_week",
              "test_the_15th_resolves_this_month_or_next",
              "test_resolve_deadline_from_text_and_rfc2822_header",
              "test_unknown_day_word_resolves_to_none",
              "test_gold_carries_s1_labels",
              "test_gold_deadlines_reproduce_with_the_product_resolver",
              "test_rules_extractor_matches_gold_exactly",
              "test_actions_have_resolved_absolute_dates",
              "test_s1_real_model_actions_schema_valid_on_ci_subset")
    a06["tests"] += [
        "junit:docs/evidence/S1/junit/negative.xml::test_invalid_actions_output_falls_back_to_rules_flagged",
        "junit:docs/evidence/S1/junit/negative.xml::test_missing_model_fails_closed_to_extractive_flagged",
        "junit:docs/evidence/S1/junit/negative.xml::test_actions_schema_rejects_bad_shapes",
        "junit:docs/evidence/S1/junit/bench-s1-baseline.xml::test_s1_eval[baseline]",
        f"junit:docs/evidence/S1/junit/bench-s1-{agent}.xml::test_s1_eval[{agent}]",
        "junit:docs/evidence/S1/junit/bench-s1-ship.xml::test_a05_a06_s1_ship_rule",
        "junit:docs/evidence/S1/junit/bench-s1-ship.xml::test_s1_throughput_consistency",
    ]
    a06["status"] = "PASS" if all(_passed_ref(r) for r in a06["tests"]) else "NOT_RUN"
    if (eval_dir / "ship_rule_s1.json").is_file():
        ship = load(eval_dir / "ship_rule_s1.json")
        base = load(eval_dir / "s1_baseline.json")
        slm = load(eval_dir / f"s1_{agent}.json")
        engine = ship["default_actions_engine"]
        rec = base if engine != "slm" else slm
        a06["notes"] = (
            f"shipped actions engine: {engine} (the S1 ship rule, applied by machine); measured on "
            f"the full gold set: precision {rec['actions']['precision']}, recall "
            f"{rec['actions']['recall']}, F1 {rec['actions']['f1']} (tp {rec['actions']['tp']}, "
            f"fp {rec['actions']['fp']}, fn {rec['actions']['fn']}); every deadline resolved to an "
            f"absolute ISO date against the message's sent time and timezone (the product resolver "
            f"and the fixture gold agree - test_gold_deadlines_reproduce_with_the_product_resolver); "
            f"the pinned SLM ({agent}) measured F1 {slm['actions']['f1']} - "
            f"{ship['decisions']['actions']}")
    else:
        a06["notes"] = "S1 ship rule not yet recorded"
    acceptance["A06"] = a06

    # ---- A07: a correction changes later triage for that sender/topic ----
    a07 = ref("host.xml",
              "test_correction_changes_later_triage_for_that_sender",
              "test_correction_refuses_unknown_bucket_and_thread",
              "test_correction_roundtrip_and_lookup",
              "test_correction_preempts_triage_for_that_sender",
              "test_correction_bucket_is_enum_validated",
              "test_uncorrected_triage_is_unchanged")
    a07["notes"] = (
        "`inboxpilot correct <id> --bucket <b>` records the user's correction for the thread's "
        "sender (or a topic substring); later triage of any thread from that sender/topic follows "
        "the correction with engine=corrections and a reason citing it (e2e + unit); the corrected "
        "thread re-triages immediately; unknown buckets/threads are refused; with no corrections "
        "the S0 triage behaviour is untouched.")
    acceptance["A07"] = a07

    summary = {
        "slice": "S1",
        "source_digest": source_digest(ROOT),
        "tested_on": tested_on_block(),
        "models": {},
        "acceptance": acceptance,
        "commands": {
            "red": {"command": ".venv/bin/python -m pytest tests -m 'fast or slow' (via scripts/run_s1_red.sh)",
                    "exit_code": 1, "evidence": "docs/evidence/S1/red.log"},
            "green": {"command": "scripts/run_s1_final_evidence.sh (lint, fast, slow, negative, bench, demo, e2e)",
                      "exit_code": 0, "evidence": "docs/evidence/S1/green.log"},
            "e2e": {"command": "inboxpilot import fixtures/mailboxes/demo.mbox && inboxpilot triage && "
                               "inboxpilot thread 7 && inboxpilot actions",
                    "exit_code": 0, "evidence": "docs/evidence/S1/e2e.log"},
            "negative": {"command": "pytest tests/negative + seeded CLI refusals",
                         "exit_code": 0, "evidence": "docs/evidence/S1/negative.log"},
            "bench": {"command": "INBOXPILOT_RUN_BENCH=1 pytest tests/bench (baseline + pinned SLM over the "
                                 "full fixture, sequential, 4 threads)",
                      "exit_code": 0, "evidence": "docs/evidence/S1/eval/"},
        },
        "limitations": [],
    }
    agent_entry = manifest["roles"]["agent"]
    summary["models"]["agent"] = {k: agent_entry.get(k) for k in
                                  ("repo", "revision", "file", "sha256", "license", "params", "quant")}
    summary["models"]["default_engines"] = {
        "triage": manifest.get("default_engine"),
        "summary": manifest.get("default_summary_engine"),
        "actions": manifest.get("default_actions_engine"),
    }
    lim_path = EV / "limitations.json"
    if lim_path.is_file():
        summary["limitations"] = load(lim_path).get("limitations", [])
    out = EV / "summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"gen_s1_summary: wrote {out}")
    for aid, entry in acceptance.items():
        print(f"  {aid}: {entry['status']}")
    return 0


def _passed_ref(refstr: str) -> bool:
    """'junit:docs/evidence/S1/junit/<file>::<testcase>' -> did it pass?"""
    rel, name = refstr.removeprefix("junit:").split("::", 1)
    return junit_passed(rel, name)


if __name__ == "__main__":
    sys.exit(main())
