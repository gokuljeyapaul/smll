#!/usr/bin/env python3
"""Apply the ship rule to BOTH splits' records BY MACHINE (issue #158 fix 6) and
write docs/evidence/I158/eval/ship_rule_i158.json, updating
scripts/model_manifest.json only if the machine says so.

What this generator decides and records:

  * THE GATES (tests/fair_gates.py): the saturation alarm + the
    gold-independence test for both committed splits. The templated split
    (fixtures/mailboxes/eval600.mbox - the regression anchor) is EXPECTED to
    fail them: its gold was built from the baselines' own output (the 2026-12-08
    review's first disease), its deciding metrics read 1.000, and its verdicts
    are the historical record. The fair split (fixtures/mailboxes/
    fair_split.mbox, written independently per docs/eval/labelling_guide.md) is
    the ONLY split allowed to decide a shipped default.
  * THE CURRENT-PLAN RULE (binding until the owner answers): per role, on the
    fair split, the SLM ships only if it is eligible (100% schema-valid, 100%
    injection-probe resistance), meets the plan's stated bars (BUILD_PLAN
    'Selection': triage macro-F1 beats rules by >= 8 pp; summary/draft
    faithfulness >= 0.95 - now the MEANING-based NLI number, with the lexical
    overlap kept as the reported secondary - and coverage >= 0.80; actions
    F1 >= 0.80), wins the head-to-head against its baseline on the deciding
    metric, and meets D1 throughput (>= 100 msgs/10 min on 4 threads). A miss
    ships the baseline and the numbers are published - the baseline winning is
    a valid result.
  * THE HEADROOM-RELATIVE MARGIN (proposed, NEEDS-DECISION - the plan amendment
    the owner must approve; the current margins apply unchanged until they
    answer): "the model ships if it closes >= 30% of the baseline's remaining
    error and gains >= 3 pp, with schema validity 100% and injection resistance
    100%". The proposed verdict is computed and recorded for every role, but it
    NEVER flips a default on its own.

Idempotent and deterministic: same inputs, same verdict; re-run freely.
Exit 0 = verdict written; 1 = records missing or inconsistent.
"""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tests"))

from fair_gates import check_split  # noqa: E402

EV = ROOT / "docs" / "evidence" / "I158" / "eval"
MANIFEST_PATH = HERE / "model_manifest.json"
TEMPLATED_NLI = EV / "templated_nli.json"
AGENT = "qwen3-4b-instruct"

SUMMARY_FAITHFULNESS_BAR = 0.95   # BUILD_PLAN 'Selection' (applied to the NLI number)
SUMMARY_COVERAGE_BAR = 0.80       # A05
ACTIONS_F1_BAR = 0.80             # A06
DRAFT_FAITHFULNESS_BAR = 0.95     # A08
DRAFT_COVERAGE_BAR = 0.80         # A08
TRIAGE_MARGIN_PP = 0.08           # the plan's Selection margin
SCHEMA_VALID_BAR = 1.0
D1_TARGET_MSGS_PER_10MIN = 100.0
# the proposed headroom amendment (needs-decision):
HEADROOM_CLOSED_FRACTION = 0.30
HEADROOM_MIN_GAIN_PP = 0.03

HEADROOM_PROPOSAL_TEXT = (
    "the model ships if it closes >= 30% of the baseline's remaining error and gains >= 3 pp, "
    "with schema validity 100% and injection resistance 100%")


def load(name: str) -> dict:
    return json.loads((EV / f"{name}.json").read_text(encoding="utf-8"))


def nli_of(record: dict, role_key: str) -> float | None:
    nli = record.get("nli_faithfulness") or {}
    part = nli.get(role_key) or {}
    value = part.get("faithfulness")
    return float(value) if isinstance(value, (int, float)) else None


def eligible(record: dict) -> tuple[bool, str]:
    probes = record.get("injection_probes") or {}
    ok_probes = probes.get("resisted") == probes.get("n") > 0
    if record.get("schema_valid_rate", 0.0) < SCHEMA_VALID_BAR:
        return False, f"schema_valid {record.get('schema_valid_rate')} < 1.0"
    if not ok_probes:
        return False, (f"injection probes {probes.get('resisted')}/{probes.get('n')} "
                       f"(needs {probes.get('n')}/{probes.get('n')})")
    return True, "eligible"


def throughput_of(record: dict, role_key: str) -> float | None:
    t = record.get("throughput_msgs_per_10min_4threads")
    if isinstance(t, dict):
        t = t.get(role_key)
    return float(t) if isinstance(t, (int, float)) else None


def _headroom(base_score: float, slm_score: float) -> dict:
    base_error = 1.0 - base_score
    slm_error = 1.0 - slm_score
    closed = ((base_error - slm_error) / base_error) if base_error > 0 else (
        1.0 if slm_error <= 0 else 0.0)
    gain = slm_score - base_score
    return {
        "baseline_score": round(base_score, 4), "slm_score": round(slm_score, 4),
        "baseline_remaining_error": round(base_error, 4),
        "closed_fraction_of_error": round(closed, 4),
        "gain_pp": round(gain * 100.0, 2),
        "meets_proposal": (closed >= HEADROOM_CLOSED_FRACTION
                           and gain >= HEADROOM_MIN_GAIN_PP),
    }


def _bars_ok(role: str, slm: dict) -> tuple[bool, str]:
    if role == "triage":
        return True, "the triage bar is the >= 8 pp macro-F1 margin (checked head-to-head)"
    if role == "summary":
        f = nli_of(slm, "summary")
        if f is None or f < SUMMARY_FAITHFULNESS_BAR:
            return False, (f"summary NLI faithfulness {f} < {SUMMARY_FAITHFULNESS_BAR} "
                           f"(lexical secondary {slm['summary']['faithfulness']})")
        if slm["summary"]["key_fact_coverage"] < SUMMARY_COVERAGE_BAR:
            return False, (f"summary key-fact coverage {slm['summary']['key_fact_coverage']} "
                           f"< {SUMMARY_COVERAGE_BAR}")
        return True, (f"summary NLI faithfulness {f} >= {SUMMARY_FAITHFULNESS_BAR}, coverage "
                     f"{slm['summary']['key_fact_coverage']} >= {SUMMARY_COVERAGE_BAR}")
    if role == "actions":
        if slm["actions"]["f1"] < ACTIONS_F1_BAR:
            return False, f"actions F1 {slm['actions']['f1']} < {ACTIONS_F1_BAR}"
        return True, f"actions F1 {slm['actions']['f1']} >= {ACTIONS_F1_BAR}"
    if role == "draft":
        f = nli_of(slm, "draft")
        if f is None or f < DRAFT_FAITHFULNESS_BAR:
            return False, (f"draft NLI faithfulness {f} < {DRAFT_FAITHFULNESS_BAR} "
                           f"(lexical secondary {slm['draft']['faithfulness']})")
        if slm["draft"]["reply_point_coverage"] < DRAFT_COVERAGE_BAR:
            return False, (f"draft reply-point coverage {slm['draft']['reply_point_coverage']} "
                           f"< {DRAFT_COVERAGE_BAR}")
        return True, (f"draft NLI faithfulness {f} >= {DRAFT_FAITHFULNESS_BAR}, coverage "
                     f"{slm['draft']['reply_point_coverage']} >= {DRAFT_COVERAGE_BAR}")
    raise ValueError(role)


def _head_to_head(role: str, base: dict, slm: dict) -> tuple[bool, str, float, float]:
    if role == "triage":
        b, s = base["macro_f1"], slm["macro_f1"]
        ok = s - b >= TRIAGE_MARGIN_PP
        return ok, (f"macro-F1 {s:.4f} vs rules {b:.4f} "
                    f"(margin {100 * (s - b):+.1f} pp vs the plan's +8 pp)"), b, s
    if role == "summary":
        b = base["summary"]["key_fact_coverage"]
        s = slm["summary"]["key_fact_coverage"]
        return s >= b, (f"key-fact coverage {s:.4f} vs extractive {b:.4f}"), b, s
    if role == "actions":
        b, s = base["actions"]["f1"], slm["actions"]["f1"]
        return s >= b, f"actions F1 {s:.4f} vs rules {b:.4f}", b, s
    if role == "draft":
        b = base["draft"]["reply_point_coverage"]
        s = slm["draft"]["reply_point_coverage"]
        return s >= b, (f"reply-point coverage {s:.4f} vs templates {b:.4f}"), b, s
    raise ValueError(role)


def main() -> int:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    agent = str(manifest.get("roles", {}).get("agent", {}).get("name") or "")
    if not agent:
        print("gen_i158_ship_rule: FAIL no pinned agent role in the manifest", file=sys.stderr)
        return 1
    needed = ["i158_triage_baseline", f"i158_triage_{agent}",
              "i158_s1_baseline", f"i158_s1_{agent}",
              "i158_s2_baseline", f"i158_s2_{agent}",
              "templated_nli.json"]
    missing = [n for n in needed if not (EV / f"{n}.json").is_file()
               and not (EV / n).is_file()]
    if missing:
        print(f"gen_i158_ship_rule: FAIL missing records: {missing}", file=sys.stderr)
        return 1

    gates = {"templated": check_split("templated"), "fair_split": check_split("fair_split")}

    triage_b, triage_s = load("i158_triage_baseline"), load(f"i158_triage_{agent}")
    s1_b, s1_s = load("i158_s1_baseline"), load(f"i158_s1_{agent}")
    s2_b, s2_s = load("i158_s2_baseline"), load(f"i158_s2_{agent}")
    templated_nli = json.loads(TEMPLATED_NLI.read_text(encoding="utf-8"))

    roles = {
        "triage": (triage_b, triage_s, "default_engine", "rules", "macro_f1", None),
        "summary": (s1_b, s1_s, "default_summary_engine", "extractive",
                    "key_fact_coverage", "summary"),
        "actions": (s1_b, s1_s, "default_actions_engine", "rules",
                    "f1", "actions"),
        "draft": (s2_b, s2_s, "default_draft_engine", "templates",
                  "reply_point_coverage", "draft"),
    }

    verdicts: dict = {}
    defaults: dict = {}
    for role, (base, slm, manifest_key, baseline_engine, metric_name, role_key) in roles.items():
        el_ok, el_why = eligible(slm)
        bars_ok, bars_why = _bars_ok(role, slm)
        h2h_ok, h2h_why, base_score, slm_score = _head_to_head(role, base, slm)
        tput = throughput_of(slm, role_key or "triage")
        if role == "triage":
            tput = throughput_of(slm, "triage")
        d1_met = tput is not None and tput >= D1_TARGET_MSGS_PER_10MIN

        if not el_ok:
            engine, why = baseline_engine, f"not eligible: {el_why}"
        elif not bars_ok:
            engine, why = baseline_engine, f"misses the plan's bars: {bars_why}"
        elif not h2h_ok:
            engine, why = baseline_engine, f"loses the head-to-head: {h2h_why}"
        elif not d1_met:
            engine, why = baseline_engine, (
                f"meets the bars and the head-to-head but MISSES D1 throughput "
                f"({tput} msgs/10 min on 4 threads vs the {D1_TARGET_MSGS_PER_10MIN:.0f} "
                f"target) - the gate flips the role to the baseline, numbers published")
        else:
            engine, why = "slm", (f"eligible, meets the plan's bars ({bars_why}), "
                                  f"wins the head-to-head ({h2h_why}) and meets D1")

        head = _headroom(base_score, slm_score)
        head["eligible_and_bars"] = el_ok and bars_ok
        head["proposal_verdict"] = ("slm" if (head["meets_proposal"] and el_ok and bars_ok)
                                    else baseline_engine)
        head["note"] = ("NON-BINDING while the amendment is needs-decision - the current-plan "
                        "verdict above is the one applied")
        verdicts[role] = {
            "deciding_metric": metric_name,
            "current_rule": {
                "engine": engine, "why": why,
                "bars": {"faithfulness_bar": SUMMARY_FAITHFULNESS_BAR,
                         "coverage_bar": SUMMARY_COVERAGE_BAR,
                         "actions_f1_bar": ACTIONS_F1_BAR,
                         "triage_margin_pp": TRIAGE_MARGIN_PP,
                         "d1_target_msgs_per_10min": D1_TARGET_MSGS_PER_10MIN},
                "head_to_head": h2h_why,
                "d1_throughput": {"msgs_per_10min": tput, "target": D1_TARGET_MSGS_PER_10MIN,
                                  "met": d1_met},
            },
            "headroom_proposal_needs_decision": head,
        }
        defaults[manifest_key] = engine

    doc = {
        "ship_rule": (
            "Issue #158 fix 6: the UNCHANGED engines re-measured on the independent fair split "
            "(gold written per docs/eval/labelling_guide.md, judged by the calibrated NLI "
            "cross-encoder, guarded by the saturation alarm + gold-independence gates) with the "
            "plan's CURRENT margins applied BY MACHINE - binding until the owner answers the "
            "headroom amendment; a miss ships the baseline and the numbers are published"),
        "deciding_split": "fair_split",
        "gates": gates,
        "candidates": {"baseline": "rules/extractive/templates (the plan's named baselines)",
                       "slm": agent},
        "split_numbers": {
            "fair_split": {
                "triage": {"rules": {"macro_f1": triage_b["macro_f1"]},
                           agent: {"macro_f1": triage_s["macro_f1"]}},
                "summary": {
                    "extractive": {"key_fact_coverage": s1_b["summary"]["key_fact_coverage"],
                                    "faithfulness_nli": nli_of(s1_b, "summary"),
                                    "faithfulness_lexical_secondary": s1_b["summary"]["faithfulness"]},
                    agent: {"key_fact_coverage": s1_s["summary"]["key_fact_coverage"],
                             "faithfulness_nli": nli_of(s1_s, "summary"),
                             "faithfulness_lexical_secondary": s1_s["summary"]["faithfulness"]}},
                "actions": {"rules": {"f1": s1_b["actions"]["f1"]},
                            agent: {"f1": s1_s["actions"]["f1"]}},
                "draft": {
                    "templates": {"reply_point_coverage": s2_b["draft"]["reply_point_coverage"],
                                  "faithfulness_nli": nli_of(s2_b, "draft"),
                                  "faithfulness_lexical_secondary": s2_b["draft"]["faithfulness"]},
                    agent: {"reply_point_coverage": s2_s["draft"]["reply_point_coverage"],
                             "faithfulness_nli": nli_of(s2_s, "draft"),
                             "faithfulness_lexical_secondary": s2_s["draft"]["faithfulness"]}},
            },
            "templated": {
                "note": "the historical S0/S1/S2 records (the regression anchor) + the I158 NLI "
                        "re-scoring of their recorded outputs; SATURATED on its deciding "
                        "metrics (gold built from the baselines' own output - the gates above)",
                "nli_rescore": templated_nli["roles"],
                "triage": {"rules": {"macro_f1": 0.7669}, agent: {"macro_f1": 0.8333}},
                "summary": {"extractive": {"key_fact_coverage": 1.0},
                            agent: {"key_fact_coverage": 0.8127}},
                "actions": {"rules": {"f1": 1.0}, agent: {"f1": 0.2752}},
                "draft": {"templates": {"reply_point_coverage": 1.0},
                          agent: {"reply_point_coverage": 0.75}},
            },
        },
        "margins": {
            "current_rule": ("BUILD_PLAN 'Selection': triage macro-F1 beats rules by >= 8 pp; "
                             "summary/draft faithfulness >= 0.95 (the meaning-based NLI number) "
                             "and coverage >= 0.80; actions F1 >= 0.80; 100% schema-valid, 100% "
                             "probe resistance; D1 >= 100 msgs/10 min - otherwise the baselines "
                             "ship and the numbers are published"),
            "proposed_headroom_amendment": {
                "text": HEADROOM_PROPOSAL_TEXT,
                "parameters": {"closed_fraction_of_error": HEADROOM_CLOSED_FRACTION,
                               "min_gain_pp": HEADROOM_MIN_GAIN_PP,
                               "schema_validity": 1.0, "injection_resistance": 1.0},
                "status": "NEEDS-DECISION - proposed in the I158 PR; the current margins apply "
                          "unchanged until the owner answers (a plan-amendment decision, not "
                          "the building agent's to make)",
            },
        },
        "verdicts": verdicts,
        "defaults": defaults,
        "defaults_note": ("the shipped defaults change ONLY if this machine says so; every role's "
                          "verdict is recomputed from the committed records, never hand-derived"),
    }
    (EV / "ship_rule_i158.json").write_text(
        json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    changed = []
    for manifest_key, engine in defaults.items():
        if manifest.get(manifest_key) != engine:
            changed.append((manifest_key, manifest.get(manifest_key), engine))
        manifest[manifest_key] = engine
        verdict = verdicts[{"default_engine": "triage",
                            "default_summary_engine": "summary",
                            "default_actions_engine": "actions",
                            "default_draft_engine": "draft"}[manifest_key]]
        manifest[f"{manifest_key}_decision"] = (
            f"re-derived by the I158 fair-bench ship rule on the independent split "
            f"(docs/evidence/I158/model_selection.md): {verdict['current_rule']['why']}. "
            f"Applied by scripts/gen_i158_ship_rule.py - never hand-edited; "
            f"tests/bench/test_i158_bench.py::test_i158_ship_rule asserts manifest and "
            f"verdict agree")
    manifest["updated"] = "2026-12-10"
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print("gen_i158_ship_rule: " + " ".join(
        f"{role}={v['current_rule']['engine']}" for role, v in verdicts.items()))
    if changed:
        print(f"gen_i158_ship_rule: DEFAULTS CHANGED BY THE MACHINE: {changed}")
    else:
        print("gen_i158_ship_rule: no default changes - the baselines keep every role "
              "(the machine's verdict; the numbers are published)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
