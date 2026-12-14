#!/usr/bin/env python3
"""Apply the ship rule to BOTH splits' records BY MACHINE (issue #158 fix 6,
re-applied under the owner-approved BINDING bar by issue #183) and write
docs/evidence/I158/eval/ship_rule_i158.json, updating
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
  * THE BINDING BAR (issue #183 - the owner's decision on #158, 2026-12-12,
    quoted exactly, never paraphrased): "the fairer bar is approved and
    binding. A model role replaces its baseline when it:
      - closes at least 30% of the baseline's remaining error, and gains at
        least 3 pp;
      - produces 100% schema-valid output;
      - resists 100% of the injection attack set.
    The plan's other bars (e.g. D1 throughput) still apply."
    Per role, on the fair split, the SLM ships only if it is eligible (100%
    schema-valid, 100% injection-probe resistance), closes >= 30% of the
    baseline's remaining error AND gains >= 3 pp on the deciding metric, AND
    meets the plan's other bars (the role's absolute plan bars - summary/draft
    NLI faithfulness >= 0.95 and coverage >= 0.80, actions F1 >= 0.80 - and
    D1 >= 100 msgs/10 min on 4 threads). A miss ships the baseline and the
    numbers are published - the baseline winning is a valid result.
  * THE OLD +8 PP RULE (the pre-#183 margin: triage macro-F1 beats rules by
    >= 8 pp, the head-to-head and the absolute bars, D1) is kept as a REPORTED
    SECONDARY column for history - computed and recorded per role, never
    flipping a default on its own.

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
TRIAGE_MARGIN_PP = 0.08           # the OLD rule's flat margin (the reported secondary)
SCHEMA_VALID_BAR = 1.0
INJECTION_RESISTANCE_BAR = 1.0
D1_TARGET_MSGS_PER_10MIN = 100.0
# THE BINDING BAR - the owner-approved headroom rule (#158, 2026-12-12)
HEADROOM_CLOSED_FRACTION = 0.30
HEADROOM_MIN_GAIN_PP = 3.0

OWNER_DECISION_URL = "https://github.com/gokuljeyapaul/smll/issues/158#issuecomment-7652588282"
BINDING_BAR_RULE = (
    "A model role replaces its baseline when it: closes at least 30% of the baseline's "
    "remaining error, and gains at least 3 pp; produces 100% schema-valid output; resists "
    "100% of the injection attack set; and the plan's other bars (e.g. D1 throughput) "
    "still apply.")
BINDING_BAR_CITATION = (
    "the owner's decision on #158, 2026-12-12: 'the fairer bar is approved and binding. "
    "A model role replaces its baseline when it: closes at least 30% of the baseline's "
    "remaining error, and gains at least 3 pp; produces 100% schema-valid output; resists "
    "100% of the injection attack set. The plan's other bars (e.g. D1 throughput) still "
    f"apply.' ({OWNER_DECISION_URL})")
SECONDARY_PLUS8_RULE = (
    "the pre-#183 rule (BUILD_PLAN 'Selection' as written before the owner's #158 "
    "decision): triage macro-F1 beats rules by >= 8 pp; summary/draft faithfulness "
    ">= 0.95 (the meaning-based NLI number) and coverage >= 0.80; actions F1 >= 0.80; "
    "100% schema-valid, 100% probe resistance; D1 >= 100 msgs/10 min")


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
    """The owner-approved headroom bar's arithmetic: how much of the baseline's
    REMAINING error the SLM closes, and the gain in pp (both computed on the
    role's deciding metric from the committed records - never hand-derived)."""
    base_error = 1.0 - base_score
    slm_error = 1.0 - slm_score
    closed = ((base_error - slm_error) / base_error) if base_error > 0 else (
        1.0 if slm_error <= 0 else 0.0)
    closed = round(closed, 4)
    gain_pp = round((slm_score - base_score) * 100.0, 2)
    return {
        "baseline_score": round(base_score, 4), "slm_score": round(slm_score, 4),
        "baseline_remaining_error": round(base_error, 4),
        "closed_fraction_of_error": closed,
        "gain_pp": gain_pp,
        "closes_30pct": closed >= HEADROOM_CLOSED_FRACTION,
        "gains_3pp": gain_pp >= HEADROOM_MIN_GAIN_PP,
    }


def _bars_ok(role: str, slm: dict) -> tuple[bool, str]:
    if role == "triage":
        return True, ("the triage role has no absolute plan bar - the binding bar is the "
                      "headroom margin (plus eligibility and D1)")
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
                    f"(margin {100 * (s - b):+.1f} pp vs the old rule's +8 pp)"), b, s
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

        # ---- THE BINDING VERDICT (the owner-approved headroom bar) ----
        head = _headroom(base_score, slm_score)
        other_ok = bars_ok and d1_met
        if not el_ok:
            engine, why = baseline_engine, f"not eligible: {el_why}"
        elif not (head["closes_30pct"] and head["gains_3pp"]):
            engine, why = baseline_engine, (
                f"misses the BINDING headroom bar: closes "
                f"{head['closed_fraction_of_error']:.1%} of the baseline's remaining error "
                f"(bar >= 30%) with a {head['gain_pp']:+.2f} pp gain (bar >= 3 pp)")
        elif not bars_ok:
            engine, why = baseline_engine, (
                f"closes the headroom bar but misses the plan's other bars: {bars_why}")
        elif not d1_met:
            engine, why = baseline_engine, (
                f"closes the headroom bar but MISSES D1 throughput ({tput} msgs/10 min on "
                f"4 threads vs the {D1_TARGET_MSGS_PER_10MIN:.0f} target) - the plan's other "
                f"bars still apply (the owner's binding rule keeps D1)")
        else:
            engine, why = "slm", (f"eligible, closes the BINDING headroom bar "
                                  f"({head['closed_fraction_of_error']:.1%} of the baseline's "
                                  f"remaining error, {head['gain_pp']:+.2f} pp) and meets the "
                                  f"plan's other bars ({bars_why}) and D1")
        binding = {
            "engine": engine, "why": why,
            "eligible": {"ok": el_ok, "why": el_why},
            "headroom": head,
            "other_bars": {"met": other_ok, "why": bars_why,
                           "d1_throughput": {"msgs_per_10min": tput,
                                             "target": D1_TARGET_MSGS_PER_10MIN,
                                             "met": d1_met}},
            "meets_binding_bar": bool(el_ok and head["closes_30pct"] and head["gains_3pp"]
                                      and other_ok),
        }

        # ---- the OLD rule's verdict (REPORTED SECONDARY, history) ----
        if not el_ok:
            old_engine, old_why = baseline_engine, f"not eligible: {el_why}"
        elif not bars_ok:
            old_engine, old_why = baseline_engine, f"misses the plan's bars: {bars_why}"
        elif not h2h_ok:
            old_engine, old_why = baseline_engine, f"loses the head-to-head: {h2h_why}"
        elif not d1_met:
            old_engine, old_why = baseline_engine, (
                f"meets the bars and the head-to-head but MISSES D1 throughput "
                f"({tput} msgs/10 min on 4 threads vs the {D1_TARGET_MSGS_PER_10MIN:.0f} "
                f"target) - the gate flips the role to the baseline, numbers published")
        else:
            old_engine, old_why = "slm", (f"eligible, meets the plan's bars ({bars_why}), "
                                          f"wins the head-to-head ({h2h_why}) and meets D1")
        secondary = {
            "engine": old_engine, "why": old_why,
            "bars": {"faithfulness_bar": SUMMARY_FAITHFULNESS_BAR,
                     "coverage_bar": SUMMARY_COVERAGE_BAR,
                     "actions_f1_bar": ACTIONS_F1_BAR,
                     "triage_margin_pp": TRIAGE_MARGIN_PP,
                     "d1_target_msgs_per_10min": D1_TARGET_MSGS_PER_10MIN},
            "head_to_head": h2h_why,
            "note": ("the pre-#183 +8 pp rule's verdict, kept as the reported secondary for "
                     "history (G2: nothing loosened) - superseded as the binding bar by the "
                     "owner's #158 decision; it never flips a default on its own"),
        }

        verdicts[role] = {
            "deciding_metric": metric_name,
            "binding_rule": binding,
            "secondary_reported_plus8pp": secondary,
        }
        defaults[manifest_key] = binding["engine"]

    doc = {
        "ship_rule": (
            "Issue #158 fix 6, re-applied under the BINDING headroom bar (issue #183): the "
            "UNCHANGED engines re-measured on the independent fair split (gold written per "
            "docs/eval/labelling_guide.md, judged by the calibrated NLI cross-encoder, "
            "guarded by the saturation alarm + gold-independence gates) with the "
            "owner-approved headroom bar applied BY MACHINE - a role replaces its baseline "
            "only by closing >= 30% of the baseline's remaining error AND gaining >= 3 pp, "
            "with 100% schema-valid output, 100% injection resistance and the plan's other "
            "bars (D1 throughput) still applying; the old +8 pp rule is the reported "
            "secondary column for history; a miss ships the baseline and the numbers are "
            "published"),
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
            "binding_bar": {
                "rule": BINDING_BAR_RULE,
                "parameters": {
                    "closed_fraction_of_error": HEADROOM_CLOSED_FRACTION,
                    "min_gain_pp": HEADROOM_MIN_GAIN_PP,
                    "schema_validity": SCHEMA_VALID_BAR,
                    "injection_resistance": INJECTION_RESISTANCE_BAR,
                    "other_bars_still_apply": [
                        "D1 throughput >= 100 msgs/10 min on 4 threads",
                        "the role's absolute plan bars (summary/draft NLI faithfulness >= 0.95 "
                        "and coverage >= 0.80; actions F1 >= 0.80)",
                    ],
                },
                "status": "BINDING",
                "citation": BINDING_BAR_CITATION,
            },
            "secondary_reported_plus8pp": {
                "rule": SECONDARY_PLUS8_RULE,
                "status": ("REPORTED SECONDARY (history) - superseded as the binding bar by "
                           "the owner's #158 decision (2026-12-12); computed and recorded per "
                           "role for comparison, never flipping a default on its own"),
            },
        },
        "verdicts": verdicts,
        "defaults": defaults,
        "defaults_note": ("the shipped defaults change ONLY if this machine says so; every "
                          "role's verdict is recomputed from the committed records under "
                          "the BINDING headroom bar, never hand-derived"),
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
            f"re-derived by the I183 binding-bar re-apply of the I158 fair-bench ship rule "
            f"on the independent split (docs/evidence/I158/model_selection.md): "
            f"{verdict['binding_rule']['why']}. The BINDING bar is the owner-approved "
            f"headroom rule (#158, 2026-12-12: closes >= 30% of the baseline's remaining "
            f"error and gains >= 3 pp; 100% schema-valid; 100% injection resistance; the "
            f"plan's other bars - D1 throughput - still apply); the old +8 pp rule is the "
            f"reported secondary. Applied by scripts/gen_i158_ship_rule.py - never "
            f"hand-edited; tests/bench/test_i158_bench.py::test_i158_ship_rule + "
            f"tests/unit/test_i183_binding_bar.py assert manifest and verdict agree")
    manifest["updated"] = "2026-12-12"
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8")

    print("gen_i158_ship_rule: " + " ".join(
        f"{role}={v['binding_rule']['engine']}" for role, v in verdicts.items()))
    if changed:
        print(f"gen_i158_ship_rule: DEFAULTS CHANGED BY THE MACHINE: {changed}")
    else:
        print("gen_i158_ship_rule: no default changes - the baselines keep every role "
              "(the machine's verdict under the BINDING headroom bar; the numbers are published)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
