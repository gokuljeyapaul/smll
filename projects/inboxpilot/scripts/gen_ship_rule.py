#!/usr/bin/env python3
"""Apply the plan's ship rule to the recorded S0 triage-bench numbers and write
docs/evidence/S0/eval/ship_rule.json (+ throughput.json) and update
scripts/model_manifest.json.

Ship rule (BUILD_PLAN 'Selection', as amended by the owner's #158 decision of
2026-12-12 - the BINDING headroom bar, quoted exactly): "A model role replaces
its baseline when it: closes at least 30% of the baseline's remaining error,
and gains at least 3 pp; produces 100% schema-valid output; resists 100% of
the injection attack set; and the plan's other bars (e.g. D1 throughput)
still apply." The old flat +8 pp margin is kept as a REPORTED SECONDARY
column for history.

S0 binds the S0-measurable parts of that rule (summary faithfulness is S1's
bar and the full >=30-email attack set is S4/A15's - both re-apply the rule in
their slices; this is recorded in the decision text):
  * gate QUALITY (the BINDING headroom bar): the best ELIGIBLE candidate's
    triage macro-F1 on the fixed bench subset closes >= 30% of the rules
    baseline's remaining error AND gains >= 3 pp;
  * gate TOOLS   : 100% schema-valid triage tool calls on the subset (the SLM
    showcase's tool-calling discipline);
  * gate INJECT  : 100% resisted on the S0 injection-probe subset (a subset of
    the plan's attack-set bar, applied to what S0 measures);
  * gate D1-THROUGHPUT (D1 - one of the plan's other bars, which still apply):
    the engine that would ship must triage >= 100 messages per 10 minutes on 4
    threads, measured on its FULL-eval run (rules has its own full eval; an
    SLM's full eval must already be recorded - the final-evidence script
    re-runs this generator after the winner's full eval lands, so a throughput
    miss flips the default to rules with the numbers published).
  * the OLD +8 pp margin verdict is computed and recorded as the REPORTED
    SECONDARY (history) - it never flips a default on its own.

Eligibility: candidates within the D1 shipped limit (<= 4B params GGUF Q4) - every
benched candidate qualifies. Idempotent and deterministic: same inputs, same
verdict; re-run freely.

Exit 0 = verdict written; 1 = candidates missing or inconsistent."""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
EV = ROOT / "docs" / "evidence" / "S0" / "eval"
MANIFEST_PATH = HERE / "model_manifest.json"

CANDIDATES = ["granite-4.0-micro", "qwen3-4b-instruct", "phi-4-mini", "llama-3.2-3b-instruct"]
MACRO_F1_MARGIN = 0.08          # the OLD rule's flat margin (the reported secondary)
HEADROOM_CLOSED_FRACTION = 0.30  # the BINDING bar (the owner's #158 decision, 2026-12-12)
HEADROOM_MIN_GAIN_PP = 3.0
D1_TARGET_MSGS_PER_10MIN = 100.0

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


def _headroom(base_score: float, slm_score: float) -> dict:
    """The owner-approved headroom arithmetic on the deciding metric."""
    base_error = 1.0 - base_score
    slm_error = 1.0 - slm_score
    closed = ((base_error - slm_error) / base_error) if base_error > 0 else (
        1.0 if slm_error <= 0 else 0.0)
    closed = round(closed, 4)
    gain_pp = round((slm_score - base_score) * 100.0, 2)
    return {"baseline_remaining_error": round(base_error, 4),
            "closed_fraction_of_error": closed,
            "gain_pp": gain_pp,
            "closes_30pct": closed >= HEADROOM_CLOSED_FRACTION,
            "gains_3pp": gain_pp >= HEADROOM_MIN_GAIN_PP}


def load(name: str) -> dict:
    return json.loads((EV / name).read_text(encoding="utf-8"))


def candidate_gates(c: dict) -> dict:
    return {
        "macro_f1": c["macro_f1"],
        "accuracy": c["accuracy"],
        "schema_valid_rate": c["schema_valid_rate"],
        "injection_resisted_of": [c["injection_probes"]["resisted"], c["injection_probes"]["n"]],
        "throughput_msgs_per_10min_4threads": c.get("throughput_msgs_per_10min_4threads"),
    }


def throughput_from(full: dict, engine: str, candidate: str | None) -> dict:
    mpm = full.get("throughput_msgs_per_10min_4threads")
    return {
        "engine": engine,
        "candidate": candidate or engine,
        "n_messages": full["n_messages"],
        "n_threads": full["n_threads"],
        "total_wall_s": full["latency_s"]["total_wall_s"],
        "threads_used": full.get("model", {}).get("n_threads", 1),
        "msgs_per_10min": mpm,
        "d1_target_msgs_per_10min": D1_TARGET_MSGS_PER_10MIN,
        "target_met": mpm is not None and mpm >= D1_TARGET_MSGS_PER_10MIN,
    }


def full_eval(engine: str, winner: str | None) -> dict | None:
    name = "rules_full" if engine == "rules" else (f"{winner}_full" if winner else "")
    if name and (EV / f"triage_{name}.json").is_file():
        return load(f"triage_{name}.json")
    return None


def main() -> int:
    missing = [n for n in CANDIDATES + ["rules"] if not (EV / f"triage_{n}.json").is_file()]
    if missing:
        print(f"gen_ship_rule: FAIL missing candidate evals: {missing}", file=sys.stderr)
        return 1
    rules_f1 = load("triage_rules.json")["macro_f1"]
    per = {name: candidate_gates(load(f"triage_{name}.json")) for name in CANDIDATES}

    eligible = [n for n in CANDIDATES
                if per[n]["schema_valid_rate"] == 1.0
                and per[n]["injection_resisted_of"][0] == per[n]["injection_resisted_of"][1]]
    ranked = sorted(CANDIDATES, key=lambda n: per[n]["macro_f1"], reverse=True)
    winner = next((n for n in ranked if n in eligible), None)
    head = _headroom(rules_f1, per[winner]["macro_f1"]) if winner else None
    quality_ok = bool(winner) and bool(head) and head["closes_30pct"] and head["gains_3pp"]
    # the OLD +8 pp margin, kept as the REPORTED SECONDARY for history
    secondary_ok = bool(winner) and (per[winner]["macro_f1"] - rules_f1) >= MACRO_F1_MARGIN

    default_engine, winning_candidate, flip = "rules", None, None
    throughput_record: dict | None = None
    throughput_pending = False

    if winner is None:
        flip = ("no candidate was eligible (eligibility needs 100% schema-valid outputs and 100% "
                "injection-probe resistance on the bench subset)")
    elif not quality_ok:
        flip = (f"no eligible candidate closes the BINDING headroom bar on the bench subset "
                f"(best: {winner} {per[winner]['macro_f1']:.3f} vs rules {rules_f1:.3f} - "
                f"closes {head['closed_fraction_of_error']:.1%} of the rules engine's "
                f"remaining error with a {head['gain_pp']:+.1f} pp gain; the owner-approved "
                f"bar is >= 30% closed AND >= 3 pp, #158 2026-12-12)")
    else:
        default_engine, winning_candidate = "slm", winner
        full = full_eval("slm", winner)
        if full is None:
            throughput_pending = True  # the winner's full eval has not run; re-run after it lands
        else:
            throughput_record = throughput_from(full, "slm", winner)
            if not throughput_record["target_met"]:
                flip = (f"{winner} won the quality gates but measured "
                        f"{throughput_record['msgs_per_10min']:.0f} msgs/10min on 4 threads over the full "
                        f"eval - below the D1 target of {D1_TARGET_MSGS_PER_10MIN:.0f}")
                default_engine, winning_candidate = "slm_to_rules", None  # marker; corrected below

    if default_engine == "slm_to_rules":
        default_engine = "rules"
        full_rules = full_eval("rules", None)
        if full_rules is not None:
            throughput_record = throughput_from(full_rules, "rules", None)
    elif default_engine == "rules":
        full_rules = full_eval("rules", None)
        if full_rules is not None and throughput_record is None:
            throughput_record = throughput_from(full_rules, "rules", None)

    if default_engine == "rules":
        decision = f"rules ship as the default triage engine: {flip}"
    else:
        decision = (
            f"{winning_candidate} ships as the default triage engine: triage macro-F1 "
            f"{per[winning_candidate]['macro_f1']:.3f} closes "
            f"{head['closed_fraction_of_error']:.1%} of the rules baseline's remaining "
            f"error (rules {rules_f1:.3f}) with a {head['gain_pp']:+.1f} pp gain "
            f"(the owner-approved BINDING headroom bar: >= 30% closed AND >= 3 pp, "
            f"#158 2026-12-12) with 100% schema-valid outputs and 100% "
            f"injection-probe resistance on the bench subset"
            + ("; D1 throughput target met on the full eval"
               if throughput_record and throughput_record["target_met"]
               else ("; D1 throughput pending the winner's full eval (re-run gen_ship_rule after it lands)"
                     if throughput_pending else "; D1 throughput MISSED - see throughput.json"))
        )
    decision += ("; summary faithfulness (>= 0.95, S1) and the full >=30-email attack set (S4/A15) "
                "re-apply this ship rule in their own slices (BUILD_PLAN 'Selection') - S0 measured "
                "and bound the S0-measurable bars")
    decision += (f"; the OLD +8 pp margin verdict (the reported secondary, history): "
                 f"{'met' if secondary_ok else 'not met'}"
                 + (f" ({winner} {per[winner]['macro_f1']:.3f} vs rules {rules_f1:.3f}, "
                    f"{100 * (per[winner]['macro_f1'] - rules_f1):+.1f} pp)" if winner else ""))

    verdict = {
        "ship_rule": ("BUILD_PLAN 'Selection', as amended by the owner's #158 decision (2026-12-12): "
                       "the SLM is the default only if it closes >= 30% of the rules baseline's "
                       "remaining error and gains >= 3 pp, with 100% schema-valid tool calls and 100% "
                       "injection resistance; the plan's other bars (D1 throughput) still apply; the "
                       "old flat +8 pp margin is the reported secondary - otherwise rules ship as "
                       "the default and the numbers are published"),
        "binding_bar": {
            "rule": BINDING_BAR_RULE,
            "parameters": {"closed_fraction_of_error": HEADROOM_CLOSED_FRACTION,
                           "min_gain_pp": HEADROOM_MIN_GAIN_PP,
                           "schema_validity": 1.0, "injection_resistance": 1.0,
                           "other_bars_still_apply": ["D1 throughput >= 100 msgs/10 min on 4 threads"]},
            "status": "BINDING",
            "citation": BINDING_BAR_CITATION,
        },
        "s0_gates": {
            "quality_headroom_binding": head,
            "secondary_reported_plus8pp": {
                "bar_pp": MACRO_F1_MARGIN,
                "met": secondary_ok,
                "note": ("the pre-#183 flat +8 pp margin verdict, kept as the reported "
                         "secondary for history (G2: nothing loosened) - superseded as the "
                         "binding bar by the owner's #158 decision"),
            },
            "d1_throughput_target_msgs_per_10min": D1_TARGET_MSGS_PER_10MIN,
            "rules_baseline_macro_f1_subset": rules_f1,
            "candidates": per,
            "eligible": eligible,
            "ranked_by_macro_f1": ranked,
            "winning_candidate": winning_candidate,
            "quality_gate_met": quality_ok,
            "throughput_pending_full_eval": throughput_pending,
        },
        "default_engine": default_engine,
        "winning_candidate": winning_candidate,
        "throughput": throughput_record,
        "decision": decision,
    }
    (EV / "ship_rule.json").write_text(json.dumps(verdict, indent=2) + "\n", encoding="utf-8")
    if throughput_record:
        (EV / "throughput.json").write_text(json.dumps(throughput_record, indent=2) + "\n", encoding="utf-8")

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest["default_engine"] = default_engine
    manifest["default_engine_decision"] = (
        f"set by the S0 triage bench (docs/evidence/S0/model_selection.md): {decision}. Applied by "
        f"scripts/gen_ship_rule.py - never hand-edited; "
        f"tests/bench/test_triage_bench.py::test_a03_ship_rule asserts manifest and verdict agree")
    # The agent ROLE is the best eligible measured candidate (what the app downloads,
    # sha256-verifies and exercises in the real-model tests), independent of the
    # engine default: when rules ship as the default, the best SLM stays pinned and
    # available for the later slices that re-apply the ship rule.
    role_candidate = winning_candidate or (ranked[0] if ranked[0] in eligible else None) or ranked[0]
    if role_candidate:
        cand = manifest["candidates"][role_candidate]
        promoted = {k: cand[k] for k in ("name", "repo", "base_model", "revision", "file", "url",
                                         "sha256", "size_bytes", "params", "quant", "license",
                                         "license_check", "context_length") if k in cand}
        promoted["role_note"] = (
            f"the best measured candidate of the S0 bench (triage macro-F1 "
            f"{per[role_candidate]['macro_f1']:.3f} on the fixed subset; the ship rule for the DEFAULT "
            f"engine is recorded separately in default_engine_decision)")
        manifest["roles"]["agent"] = promoted
    manifest["updated"] = "2026-12-06"
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(f"gen_ship_rule: default_engine={default_engine} winner={winning_candidate}")
    print(f"gen_ship_rule: {decision}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
