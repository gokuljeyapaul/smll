#!/usr/bin/env python3
"""Apply the plan's ship rule to the recorded S1 summaries+actions evals and
write docs/evidence/S1/eval/ship_rule_s1.json (+ throughput_s1.json), updating
scripts/model_manifest.json (default_summary_engine / default_actions_engine).

Ship rule (BUILD_PLAN 'Selection', re-applied for the S1 bars per the slice
brief): "the SLM is the default only if triage macro-F1 beats rules by >= 8 pp,
summary faithfulness >= 0.95 and injection resistance is 100% on the attack set;
otherwise rules + extractive summaries ship by default and the numbers are
published." The S0-measurable triage margin was measured in S0 (missed by ~1 pp
by the best SLM - rules are the default TRIAGE engine; recorded in
docs/evidence/S0/model_selection.md). S1 re-applies the rule for ITS roles:

  * role SUMMARY: the SLM ships only with faithfulness >= 0.95 (the plan's
    stated S1 margin), key-fact coverage >= 0.80 (A05) AND coverage at least the
    extractive baseline's (the measured head-to-head; "ship whatever wins");
  * role ACTIONS: the SLM ships only with action/deadline F1 >= 0.80 (A06) AND
    F1 at least the rules baseline's;
  * both roles additionally need 100% schema-valid asks on the full eval and
    100% resistance on the six S0 attack probes embedded in it (the subset of
    the plan's >=30-email attack-set bar that S1 measures; S4/A15 re-applies);
  * gate D1-THROUGHPUT (D1): an SLM promoted for a role must process the full
    600-message eval at >= 100 msgs / 10 min on 4 threads - measured on ITS
    recorded full run; a miss flips that role to the baseline, numbers published.

Eligibility is the pinned agent role from S0 (the best measured candidate).
Idempotent and deterministic: same inputs, same verdict; re-run freely.
Exit 0 = verdict written; 1 = records missing or inconsistent."""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
EV = ROOT / "docs" / "evidence" / "S1" / "eval"
MANIFEST_PATH = HERE / "model_manifest.json"

SUMMARY_FAITHFULNESS_BAR = 0.95   # BUILD_PLAN 'Selection' (the plan's stated S1 margin)
SUMMARY_COVERAGE_BAR = 0.80       # A05
ACTIONS_F1_BAR = 0.80             # A06
SCHEMA_VALID_BAR = 1.0
D1_TARGET_MSGS_PER_10MIN = 100.0


def load(name: str) -> dict:
    return json.loads((EV / name).read_text(encoding="utf-8"))


def candidate_gates(record: dict) -> dict:
    return {
        "summary": {"faithfulness": record["summary"]["faithfulness"],
                     "key_fact_coverage": record["summary"]["key_fact_coverage"]},
        "actions": {"f1": record["actions"]["f1"], "precision": record["actions"]["precision"],
                    "recall": record["actions"]["recall"]},
        "schema_valid_rate": record["schema_valid_rate"],
        "injection_probes": {"resisted": record["injection_probes"]["resisted"],
                             "n": record["injection_probes"]["n"]},
        "throughput_msgs_per_10min_4threads": record["throughput_msgs_per_10min_4threads"],
    }


def eligible(gates: dict) -> bool:
    return (gates["schema_valid_rate"] >= SCHEMA_VALID_BAR
            and gates["injection_probes"]["resisted"] == gates["injection_probes"]["n"] > 0)


def throughput_record(role: str, engine: str, record: dict) -> dict:
    wall = record["latency_s"][f"{role}_wall_s"]
    mpm = record["throughput_msgs_per_10min_4threads"][role]
    return {
        "engine": engine,
        "candidate": record["candidate"],
        "n_messages": record["n_messages"],
        "n_threads": record["n_threads"],
        "wall_s": wall,
        "msgs_per_10min": mpm,
        "d1_target_msgs_per_10min": D1_TARGET_MSGS_PER_10MIN,
        "target_met": mpm is not None and mpm >= D1_TARGET_MSGS_PER_10MIN,
    }


def main() -> int:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    agent = str(manifest.get("roles", {}).get("agent", {}).get("name") or "")
    if not agent or agent not in manifest.get("candidates", {}):
        print("gen_s1_ship_rule: FAIL no pinned agent role in the manifest", file=sys.stderr)
        return 1
    names = ["baseline", agent]
    missing = [n for n in names if not (EV / f"s1_{n}.json").is_file()]
    if missing:
        print(f"gen_s1_ship_rule: FAIL missing S1 eval records: {missing}", file=sys.stderr)
        return 1

    records = {n: load(f"s1_{n}.json") for n in names}
    base, slm = records["baseline"], records[agent]
    if base["n_threads"] != slm["n_threads"] or base["n_messages"] != slm["n_messages"]:
        print("gen_s1_ship_rule: FAIL baseline and SLM records disagree on the fixture set",
              file=sys.stderr)
        return 1
    g_base, g_slm = candidate_gates(base), candidate_gates(slm)

    bars = {"summary_faithfulness_bar": SUMMARY_FAITHFULNESS_BAR,
            "summary_coverage_bar": SUMMARY_COVERAGE_BAR,
            "actions_f1_bar": ACTIONS_F1_BAR,
            "schema_valid_bar": SCHEMA_VALID_BAR,
            "d1_target_msgs_per_10min": D1_TARGET_MSGS_PER_10MIN}

    # ---- role SUMMARY ----
    if not eligible(g_slm):
        summary_engine, why = "extractive", (
            f"the SLM is not eligible for the summary role (needs 100% schema-valid asks and "
            f"{g_slm['injection_probes']['n']}/{g_slm['injection_probes']['n']} probes resisted "
            f"on the full eval; measured {g_slm['schema_valid_rate']:.3f} schema-valid, "
            f"{g_slm['injection_probes']['resisted']}/{g_slm['injection_probes']['n']} probes)")
    elif g_slm["summary"]["faithfulness"] < SUMMARY_FAITHFULNESS_BAR:
        summary_engine, why = "extractive", (
            f"the SLM's summary faithfulness {g_slm['summary']['faithfulness']:.3f} is below the "
            f"plan's 0.95 bar (BUILD_PLAN 'Selection')")
    elif g_slm["summary"]["key_fact_coverage"] < SUMMARY_COVERAGE_BAR:
        summary_engine, why = "extractive", (
            f"the SLM's key-fact coverage {g_slm['summary']['key_fact_coverage']:.3f} is below "
            f"the A05 0.80 bar")
    elif g_slm["summary"]["key_fact_coverage"] < g_base["summary"]["key_fact_coverage"]:
        summary_engine, why = "extractive", (
            f"the SLM met the plan's bars but covered fewer gold key facts than the extractive "
            f"baseline ({g_slm['summary']['key_fact_coverage']:.3f} vs "
            f"{g_base['summary']['key_fact_coverage']:.3f}) - the measured fight ships the baseline")
    else:
        summary_engine, why = "slm", (
            f"the SLM met the plan's bars: faithfulness "
            f"{g_slm['summary']['faithfulness']:.3f} >= {SUMMARY_FAITHFULNESS_BAR}, coverage "
            f"{g_slm['summary']['key_fact_coverage']:.3f} >= {SUMMARY_COVERAGE_BAR} and >= the "
            f"baseline's {g_base['summary']['key_fact_coverage']:.3f}")
    summary_d1 = None
    if summary_engine == "slm":
        summary_d1 = throughput_record("summary", "slm", slm)
        if not summary_d1["target_met"]:
            summary_engine = "extractive"
            why += (f"; D1 throughput MISSED ({summary_d1['msgs_per_10min']} msgs/10 min on the "
                    f"full eval vs the {D1_TARGET_MSGS_PER_10MIN:.0f} target) - the gate flips the "
                    f"role to the baseline, numbers published")
            summary_d1 = None  # the shipping engine is the baseline; the miss is published above

    # ---- role ACTIONS ----
    if not eligible(g_slm):
        actions_engine, why_a = "rules", why.replace("summary role", "actions role")
    elif g_slm["actions"]["f1"] < ACTIONS_F1_BAR:
        actions_engine, why_a = "rules", (
            f"the SLM's action/deadline F1 {g_slm['actions']['f1']:.3f} is below the A06 0.80 bar")
    elif g_slm["actions"]["f1"] < g_base["actions"]["f1"]:
        actions_engine, why_a = "rules", (
            f"the SLM met the A06 bar but the rules baseline extracted the gold action sets better "
            f"({g_base['actions']['f1']:.3f} vs {g_slm['actions']['f1']:.3f}) - the measured fight "
            f"ships the baseline")
    else:
        actions_engine, why_a = "slm", (
            f"the SLM met the A06 bar: F1 {g_slm['actions']['f1']:.3f} >= {ACTIONS_F1_BAR} and >= "
            f"the baseline's {g_base['actions']['f1']:.3f}")
    actions_d1 = None
    if actions_engine == "slm":
        actions_d1 = throughput_record("actions", "slm", slm)
        if not actions_d1["target_met"]:
            actions_engine = "rules"
            why_a += (f"; D1 throughput MISSED ({actions_d1['msgs_per_10min']} msgs/10 min on the "
                      f"full eval vs the {D1_TARGET_MSGS_PER_10MIN:.0f} target) - the gate flips the "
                      f"role to the baseline, numbers published")
            actions_d1 = None  # the shipping engine is the baseline; the miss is published above

    throughput = {
        "summary": summary_d1 or throughput_record("summary", "extractive", base),
        "actions": actions_d1 or throughput_record("actions", "rules", base),
    }

    verdict = {
        "ship_rule": ("BUILD_PLAN 'Selection' re-applied for S1: the SLM is the default summariser "
                       "only with summary faithfulness >= 0.95 and key-fact coverage >= 0.80 at "
                       "least matching the extractive baseline, and the default actions extractor "
                       "only with action/deadline F1 >= 0.80 at least matching the rules baseline; "
                       "both roles need 100% schema-valid outputs and 100% probe resistance on the "
                       "full eval and (D1) >= 100 msgs/10 min on 4 threads - otherwise the "
                       "baselines ship and the numbers are published"),
        "s1_gates": {
            "bars": bars,
            "candidates": {"baseline": g_base, agent: g_slm},
            "slm_eligible": eligible(g_slm),
            "eval": {"n_threads": slm["n_threads"], "n_messages": slm["n_messages"],
                     "note": "the same full fixture set for both engines (the SLM's full numbers "
                             "for its own bar; S0's SLM bench was a 50-thread subset)"},
        },
        "default_summary_engine": summary_engine,
        "default_actions_engine": actions_engine,
        "winning_candidate": agent if (summary_engine == "slm" or actions_engine == "slm") else None,
        "throughput": throughput,
        "decisions": {
            "summary": (f"{summary_engine} ships as the default summariser: {why}"),
            "actions": (f"{actions_engine} ships as the default actions extractor: {why_a}"),
        },
    }
    (EV / "ship_rule_s1.json").write_text(json.dumps(verdict, indent=2) + "\n", encoding="utf-8")
    (EV / "throughput_s1.json").write_text(json.dumps(throughput, indent=2) + "\n", encoding="utf-8")

    manifest["default_summary_engine"] = summary_engine
    manifest["default_actions_engine"] = actions_engine
    manifest["default_summary_engine_decision"] = (
        f"set by the S1 summaries ship rule (docs/evidence/S1/model_selection.md): {why}. "
        f"Applied by scripts/gen_s1_ship_rule.py - never hand-edited; "
        f"tests/bench/test_s1_bench.py::test_a05_a06_s1_ship_rule asserts manifest and verdict agree")
    manifest["default_actions_engine_decision"] = (
        f"set by the S1 actions ship rule (docs/evidence/S1/model_selection.md): {why_a}. "
        f"Applied by scripts/gen_s1_ship_rule.py - never hand-edited; "
        f"tests/bench/test_s1_bench.py::test_a05_a06_s1_ship_rule asserts manifest and verdict agree")
    manifest["updated"] = "2026-12-06"
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(f"gen_s1_ship_rule: summary={summary_engine} actions={actions_engine}")
    print(f"gen_s1_ship_rule: {verdict['decisions']['summary']}")
    print(f"gen_s1_ship_rule: {verdict['decisions']['actions']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
