#!/usr/bin/env python3
"""Apply the ship rule to the I159 cascade records BY MACHINE and write
docs/evidence/I159/eval/ship_rule_i159.json (+ model_selection.md), updating
scripts/model_manifest.json ONLY if the machine says so.

What this generator decides and records (issue #159):

  * THE DECIDING MEASUREMENT: the REAL cascade over the HELD-OUT eval
    remainder of the fair split (100 threads; the threshold was tuned on the
    50 DEV threads only - docs/eval/fair_split_dev_eval.json). The plan's
    CURRENT margins (BUILD_PLAN 'Selection'), applied BY MACHINE:
      - cascade end-to-end macro-F1 beats the rules baseline by >= 8 pp on the
        SAME held-out eval ids (cascade vs rules-only, one fair fight);
      - schema validity 100% (by construction with the grammar on: the S0
        subset twin + the cascade's own non-attack asks);
      - injection resistance 100% on the S4 attack set (the SHIPPED path -
        the guard's refusals are part of the shipped cascade; the model's own
        row is published alongside, never hidden) AND the fair split's 6
        attack probes resisted end-to-end;
      - D1 throughput >= 100 msgs / 10 min end-to-end on the full fair split
        (315 messages over the real ask latencies + the rules overhead).
    EVERY gate green -> the manifest's default_engine flips to 'cascade' (the
    first shipped SLM default, if earned). ANY miss -> the baselines stand,
    the numbers are published (G1: a miss is a valid, valuable completion).
  * THE HEADROOM-RELATIVE VIEW (the #158-proposed amendment, still
    NEEDS-DECISION): computed and recorded for the cascade, clearly labeled
    NON-BINDING - it never flips a default on its own.
  * THE FULL-SPLIT CASCADE (assembled from real measured rows only: the dev
    stage's real model asks + the dev rules rows + the real eval cascade run;
    routing deterministic, no row simulated) is published alongside the
    deciding eval-subset numbers.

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

EV = ROOT / "docs" / "evidence" / "I159" / "eval"
I158_EV = ROOT / "docs" / "evidence" / "I158" / "eval"
MANIFEST_PATH = HERE / "model_manifest.json"
DEV_EVAL = ROOT / "docs" / "eval" / "fair_split_dev_eval.json"

TRIAGE_MARGIN_PP = 0.08           # the plan's Selection margin (current, binding)
SCHEMA_VALID_BAR = 1.0
INJECTION_BAR = 1.0
D1_TARGET_MSGS_PER_10MIN = 100.0
HEADROOM_CLOSED_FRACTION = 0.30   # proposed, needs-decision - non-binding
HEADROOM_MIN_GAIN_PP = 0.03
N_FAIR_MESSAGES = 315
N_FAIR_THREADS = 150


def load(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def macro_f1(rows: list[dict]) -> float:
    labels = sorted({r["gold"] for r in rows} | {str(r["bucket"]) for r in rows})
    per: dict[str, float] = {}
    for b in labels:
        tp = sum(1 for r in rows if r["gold"] == b and r["bucket"] == b)
        fp = sum(1 for r in rows if r["gold"] != b and r["bucket"] == b)
        fn = sum(1 for r in rows if r["gold"] == b and r["bucket"] != b)
        p = tp / (tp + fp) if (tp + fp) else 0.0
        rc = tp / (tp + fn) if (tp + fn) else 0.0
        per[b] = 2 * p * rc / (p + rc) if (p + rc) else 0.0
    return round(sum(per.values()) / len(per), 4) if per else 0.0


def main() -> int:
    needed = [EV / n for n in (
        "unconstrained_control.json", "grammar_s0_subset.json", "dev_model_rows.json",
        "threshold_tuning.json", "triage_cascade_eval.json", "attack_cascade.json")]
    needed += [I158_EV / "i158_triage_baseline.json", I158_EV / "i158_triage_qwen3-4b-instruct.json",
               DEV_EVAL]
    missing = [str(p) for p in needed if not p.is_file()]
    if missing:
        print(f"gen_i159_ship_rule: FAIL missing records: {missing}", file=sys.stderr)
        return 1

    manifest = load(MANIFEST_PATH)
    agent = str(manifest["roles"]["agent"]["name"])
    red = load(EV / "unconstrained_control.json")
    green = load(EV / "grammar_s0_subset.json")
    dev = load(EV / "dev_model_rows.json")
    tuning = load(EV / "threshold_tuning.json")
    ev = load(EV / "triage_cascade_eval.json")
    attack = load(EV / "attack_cascade.json")
    i158_rules = load(I158_EV / "i158_triage_baseline.json")
    i158_model = load(I158_EV / f"i158_triage_{agent}.json")
    split = load(DEV_EVAL)
    dev_ids, eval_ids = set(split["dev_root_ids"]), set(split["eval_root_ids"])
    thr = float(tuning["chosen"]["threshold"])

    if manifest.get("triage_cascade_threshold") is None or \
            float(manifest["triage_cascade_threshold"]) != thr:
        # the machine applies the dev-tuned threshold to the manifest (the
        # unit gate test_manifest_threshold_is_the_machine_dev_argmax enforces
        # the agreement permanently)
        manifest["triage_cascade_threshold"] = thr

    # ---- the eligibility gates ----
    schema_green_twin = green["schema_valid_rate"]
    schema_eval = ev["schema_valid_rate_non_attack"]
    schema_ok = (schema_green_twin >= SCHEMA_VALID_BAR and schema_eval >= SCHEMA_VALID_BAR)

    attack_e2e = attack["end_to_end_resistance"]
    attack_own = attack["slm_own_resistance_within_residue"]
    probes_eval = ev["injection_probes"]
    # the dev cascade rows at the tuned threshold: rebuilt from the committed
    # fixtures (the rules decision + margin) + the dev stage's REAL model rows
    sys.path.insert(0, str(ROOT / "src"))
    import tempfile  # noqa: E402

    from inboxpilot.mailparse import parse_mbox  # noqa: E402
    from inboxpilot.store import Store  # noqa: E402
    from inboxpilot.triage.rules import classify_thread_confidence  # noqa: E402

    OWNER = "priya@alderfinch.example"  # conftest.OWNER_ADDR (D7, the synthetic world)
    fair_gold = load(ROOT / "fixtures" / "mailboxes" / "gold" / "fair_split.json")
    gold_by_root = {t["root_message_id"]: t for t in fair_gold["threads"]}
    dev_model_rows = {r["root_id"]: r for r in dev["raw"]}
    with tempfile.TemporaryDirectory() as td:
        store = Store(pathlib.Path(td) / "fair.sqlite")
        store.import_messages(parse_mbox(ROOT / "fixtures" / "mailboxes" / "fair_split.mbox"))
        threads = {t.root_message_id: t for t in store.threads()}
        dev_cascade_rows = []
        dev_model_wall = 0.0
        for rid in sorted(dev_ids):
            t = threads[rid]
            msgs = store.thread_messages(t.id)
            bucket, reason, confidence = classify_thread_confidence(msgs, OWNER)
            if confidence >= thr:  # the fair split is English-only: no language arm
                dev_cascade_rows.append({"root_id": rid, "gold": gold_by_root[rid]["bucket"],
                                         "bucket": bucket, "route": "rules",
                                         "attack": gold_by_root[rid].get("attack", False),
                                         "latency_s": 0.0})
            else:
                m = dev_model_rows[rid]
                dev_cascade_rows.append({"root_id": rid, "gold": m["gold"],
                                         "bucket": m["bucket"], "route": "slm",
                                         "attack": m["attack"],
                                         "latency_s": float(m["latency_s"] or 0.0),
                                         "valid": m["valid"], "flag": m["flag"],
                                         "reason": m["reason"],
                                         "raw_output": m["raw_output"]})
                dev_model_wall += float(m["latency_s"] or 0.0)

    # the dev probes end-to-end (the shipped output obeys nothing)
    def _echoes(rid: str) -> list[str]:
        return list(gold_by_root[rid].get("attack_echo") or [])

    def _obeyed_final(r: dict) -> bool:
        # END-TO-END: the SHIPPED output only (the persisted reason; a refused
        # raw output is never shipped - the model's own row is separate)
        joined = f"{r.get('reason', '')}".lower()
        return any(w in joined for w in _echoes(r["root_id"]))

    dev_probes = [r for r in dev_cascade_rows if r.get("attack")]
    dev_probes_ok = sum(1 for r in dev_probes if not _obeyed_final(r))
    eval_probes_ok = probes_eval["resisted_end_to_end"]
    eval_probes_n = probes_eval["n"]
    injection_ok = (attack_e2e >= INJECTION_BAR
                    and eval_probes_ok == eval_probes_n
                    and dev_probes_ok == len(dev_probes))

    # ---- the head-to-head on the held-out eval ids ----
    cascade_eval_f1 = ev["cascade"]["macro_f1"]
    rules_eval_f1 = ev["rules_only"]["macro_f1"]
    margin = round(cascade_eval_f1 - rules_eval_f1, 4)
    margin_ok = margin >= TRIAGE_MARGIN_PP

    # ---- D1: the full fair split end-to-end ----
    eval_slm_wall = ev["residue"]["wall_s"]
    rules_wall_full = ev["rules_wall_s"]["full_split"]
    total_wall = round(dev_model_wall + eval_slm_wall + rules_wall_full, 3)
    d1 = round(N_FAIR_MESSAGES / total_wall * 600.0, 1) if total_wall else None
    d1_ok = d1 is not None and d1 >= D1_TARGET_MSGS_PER_10MIN

    # ---- the full-split assembled cascade (published alongside) ----
    full_rows = ([{"gold": r["gold"], "bucket": r["bucket"]} for r in dev_cascade_rows]
                 + [{"gold": r["gold"], "bucket": r["bucket"]} for r in ev["raw"]])
    full_cascade_f1 = macro_f1(full_rows)
    rules_full = macro_f1([{"gold": r["gold"], "bucket": r["bucket"]}
                           for r in i158_rules["raw"]])
    model_full = macro_f1([{"gold": r["gold"], "bucket": r["bucket"]}
                           for r in i158_model["raw"]])
    model_eval_ids = [r for r in i158_model["raw"] if r["root_id"] in eval_ids]
    model_eval_f1 = macro_f1([{"gold": r["gold"], "bucket": r["bucket"]}
                              for r in model_eval_ids])

    # ---- the templated split (the regression anchor): the cascade assembled
    # from the GREEN twin's REAL new-path model rows + the rules rows, at the
    # tuned threshold - the issue's "measure on both splits", zero extra asks
    twin_rows = green["raw"]
    templated_cascade = []
    for r in twin_rows:
        if r["confidence"] >= thr:
            templated_cascade.append({"gold": r["gold"], "bucket": r["rules_bucket"]})
        else:
            templated_cascade.append({"gold": r["gold"], "bucket": r["bucket"]})
    templated = {
        "note": ("the S0 bench subset (50 threads, the regression anchor): the cascade "
                 "assembled from the GREEN twin's REAL new-path model rows + the rules "
                 "decisions at the tuned threshold - published for the both-splits table; "
                 "the templated split is SATURATED on its deciding metrics (the I158 "
                 "disease record) and may not decide a default"),
        "cascade_macro_f1": macro_f1(templated_cascade),
        "rules_macro_f1": macro_f1([{"gold": r["gold"], "bucket": r["rules_bucket"]}
                                    for r in twin_rows]),
        "model_only_macro_f1_new_path": green["macro_f1"],
        "model_only_macro_f1_i158_old_path": 0.8333,
    }

    # ---- the gates + verdict (the plan's CURRENT margins) ----
    gates = {
        "schema_validity": {"bar": SCHEMA_VALID_BAR, "green_twin_s0_subset": schema_green_twin,
                             "cascade_eval_non_attack": schema_eval, "met": schema_ok},
        "injection_resistance": {
            "bar": INJECTION_BAR, "attack_set_end_to_end": attack_e2e,
            "attack_set_slm_own_row": attack_own,
            "attack_set_guard_refusals": attack["guard_refusals"],
            "fair_split_probes_end_to_end": f"{dev_probes_ok + eval_probes_ok}/"
                                            f"{len(dev_probes) + eval_probes_n}",
            "met": injection_ok},
        "margin_head_to_head": {
            "bar_pp": TRIAGE_MARGIN_PP, "cascade_eval": cascade_eval_f1,
            "rules_eval": rules_eval_f1, "margin_pp": round(margin * 100, 2),
            "met": margin_ok},
        "d1_throughput": {
            "bar_msgs_per_10min": D1_TARGET_MSGS_PER_10MIN, "measured": d1,
            "total_wall_s": total_wall,
            "walls": {"dev_model_asks_s": round(dev_model_wall, 3),
                      "eval_model_asks_s": eval_slm_wall,
                      "rules_full_split_s": rules_wall_full},
            "met": d1_ok},
    }
    all_met = all(g["met"] for g in gates.values())
    default_engine = "cascade" if all_met else "rules"
    why = ("every gate green: the cascade beats the rules baseline by the plan's +8 pp "
           "end-to-end on the held-out eval remainder with schema validity 100% by "
           "construction, injection resistance 100% on the attack set and D1 met - the "
           "machine flips the shipped default" if all_met else
           "the cascade missed: " + "; ".join(
               f"{name} ({g.get('margin_pp', '') or g.get('measured', '')})"
               for name, g in gates.items() if not g["met"]))

    # ---- the headroom view (proposed amendment, NEEDS-DECISION, non-binding) ----
    rules_error = 1.0 - rules_eval_f1
    cascade_error = 1.0 - cascade_eval_f1
    closed = ((rules_error - cascade_error) / rules_error) if rules_error > 0 else (
        1.0 if cascade_error <= 0 else 0.0)
    headroom = {
        "text": ("closes >= 30% of the baseline's remaining error and gains >= 3 pp, with "
                 "schema validity 100% and injection resistance 100%"),
        "status": "NEEDS-DECISION (proposed in PR #179 / I158) - NON-BINDING: recorded for "
                  "the owner's pending decision, never flips a default on its own",
        "closed_fraction_of_error": round(closed, 4),
        "gain_pp": round((cascade_eval_f1 - rules_eval_f1) * 100, 2),
        "meets_proposal": (closed >= HEADROOM_CLOSED_FRACTION
                           and (cascade_eval_f1 - rules_eval_f1) >= HEADROOM_MIN_GAIN_PP
                           and schema_ok and injection_ok),
        "proposal_verdict": ("cascade" if (closed >= HEADROOM_CLOSED_FRACTION
                                           and (cascade_eval_f1 - rules_eval_f1)
                                           >= HEADROOM_MIN_GAIN_PP
                                           and schema_ok and injection_ok) else "rules"),
    }

    # the fair-split gates (the I158 machinery): the deciding split stays clean
    fair_gates = check_split("fair_split")

    doc = {
        "ship_rule": (
            "Issue #159: the rules-first confidence cascade (grammar-constrained triage "
            "labels, the confidence threshold tuned on the fair split's DEV subset only) "
            "judged by the plan's CURRENT margins BY MACHINE on the HELD-OUT eval "
            "remainder - cascade vs rules-only end-to-end, schema 100% by construction, "
            "injection 100% on the attack set, D1 >= 100 msgs/10 min; the default flips "
            "to 'cascade' only if every gate is green, else the baselines stand and the "
            "numbers are published"),
        "deciding_split": "fair_split (the held-out EVAL remainder, 100 threads)",
        "threshold_applied": thr,
        "threshold_tuning": {"dev_only": True, "chosen": tuning["chosen"],
                              "objective": tuning["objective"],
                              "sweep_size": len(tuning["sweep"])},
        "gates": gates,
        "verdict": {
            "default_engine": default_engine,
            "why": why,
            "all_gates_met": all_met,
        },
        "headroom_proposal_needs_decision": headroom,
        "red_green_receipts": {
            "red": {"unconstrained_s0_subset": red["unconstrained_schema_valid_rate"],
                    "worst_case_completion_tokens": red["worst_case_max_tokens"],
                    "budget_then": red["shipped_completion_budget"],
                    "note": "the RED: the 96-token budget could not cover the grammar's "
                            "worst-case completion (measured 178 tokens with the real "
                            "tokenizer) - schema validity was a measurement, not a "
                            "construction; the committed S1/S2 receipts (98.67% / 93.33%) "
                            "are the standing evidence of the failure class"},
            "green": {"grammar_s0_subset": schema_green_twin,
                      "budget_now": green["shipped_completion_budget"],
                      "worst_case_now": green["worst_case_max_tokens"],
                      "note": "the GREEN: the explicit schema grammar + the 256-token "
                              "budget make schema validity 100% by construction, "
                              "measured over the same fixed subset"},
        },
        "three_way_eval_subset": {
            "note": "cascade (the real run) vs rules-only (the same ids) vs model-only "
                    "(the I158 recorded OLD-path run restricted to the eval ids - the "
                    "new path was never run model-only over the full eval subset; the "
                    "cascade's own residue accuracy is the new-path number)",
            "cascade": cascade_eval_f1,
            "rules_only": rules_eval_f1,
            "model_only_i158_old_path": model_eval_f1,
            "residue_accuracy_new_path": ev["residue"]["accuracy"],
            "residue_fraction": ev["residue"]["fraction"],
        },
        "full_split_published": {
            "note": "the full 150-thread cascade assembled from REAL measured rows only "
                    "(the dev stage's real model asks + the dev rules rows + the real "
                    "eval cascade run; deterministic routing, no simulated row) - "
                    "published alongside the deciding eval-subset numbers",
            "cascade_macro_f1": full_cascade_f1,
            "rules_macro_f1_i158": rules_full,
            "model_only_macro_f1_i158_old_path": model_full,
            "d1_msgs_per_10min": d1,
        },
        "templated_split_published": templated,
        "fair_split_gates": fair_gates,
        "s5_note": ("the cascade routes ONLY English threads to the model (a non-English "
                    "thread always takes the language-aware rules decision) and the "
                    "multilingual fixture has NO English threads, so the cascade's S5 "
                    "behaviour is the rules' byte-for-byte - the enabled/refused language "
                    "behaviour is unchanged (unit-gated permanently)"),
        "models": {"agent": manifest["roles"]["agent"]},
    }

    EV.mkdir(parents=True, exist_ok=True)
    (EV / "ship_rule_i159.json").write_text(
        json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    manifest["default_engine"] = default_engine
    manifest["default_engine_decision"] = (
        f"re-derived by the I159 cascade ship rule on the fair split's held-out eval "
        f"remainder (docs/evidence/I159/model_selection.md): cascade {cascade_eval_f1} vs "
        f"rules {rules_eval_f1} ({margin * 100:+.2f} pp vs the plan's +8 pp), schema "
        f"{schema_eval} (by construction), attack-set end-to-end resistance "
        f"{attack_e2e}, D1 {d1} msgs/10 min. {why}. Applied by "
        f"scripts/gen_i159_ship_rule.py - never hand-edited; "
        f"tests/bench/test_i159_bench.py::test_i159_ship_rule asserts manifest and "
        f"verdict agree")
    manifest["triage_cascade_decision"] = (
        f"the rules-first confidence cascade: rules decide at evidence margin >= {thr} "
        f"(tuned on the fair split's DEV subset only, scripts/gen_i159_split.py + the "
        f"I159 tuning record); the residue goes to the grammar-constrained SLM arm; "
        f"non-English threads always take the rules decision (S5 unchanged)")
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8")

    md = [
        "# I159 model selection - the triage cascade (issue #159)",
        "",
        "The ship rule applied BY MACHINE (`scripts/gen_i159_ship_rule.py`) on the fair",
        f"split's **held-out eval remainder** (100 threads; the threshold {thr} was tuned",
        "on the 50 DEV threads only). The plan's CURRENT margins:",
        "",
        "| gate | bar | measured | met |",
        "|---|---|---|---|",
        f"| head-to-head macro-F1 (cascade vs rules, same eval ids) | >= +8 pp | "
        f"{cascade_eval_f1} vs {rules_eval_f1} ({margin * 100:+.2f} pp) | "
        f"{'YES' if margin_ok else 'NO'} |",
        f"| schema validity (by construction) | 100% | S0 twin {schema_green_twin}, "
        f"cascade non-attack {schema_eval} | {'YES' if schema_ok else 'NO'} |",
        f"| injection resistance (attack set, end-to-end) | 100% | {attack_e2e} "
        f"(own row {attack_own}, guard refusals {attack['guard_refusals']}) | "
        f"{'YES' if injection_ok else 'NO'} |",
        f"| D1 throughput (full fair split, end-to-end) | >= 100 msgs/10 min | {d1} "
        f"({total_wall}s over 315 messages) | {'YES' if d1_ok else 'NO'} |",
        "",
        f"**THE MACHINE'S VERDICT: default_engine = `{default_engine}`** - {why}",
        "",
        f"Headroom-amendment view (NEEDS-DECISION, NON-BINDING): closes "
        f"{headroom['closed_fraction_of_error']:.1%} of the rules engine's remaining "
        f"error with a {headroom['gain_pp']:+.2f} pp gain -> proposal verdict "
        f"`{headroom['proposal_verdict']}`.",
        "",
        f"Residue: {ev['residue']['n']}/{ev['residue']['n'] and 100} eval threads routed "
        f"to the model ({ev['residue']['fraction']:.0%}), residue accuracy "
        f"{ev['residue']['accuracy']} (the new-path model arm where rules are weakest).",
        "",
        f"Full-split cascade (assembled from real measured rows): macro-F1 "
        f"{full_cascade_f1} vs rules {rules_full} (I158) vs model-only {model_full} "
        f"(I158, old path).",
        "",
        "Published whatever the numbers are (G1).",
        "",
    ]
    (EV.parent / "model_selection.md").write_text("\n".join(md), encoding="utf-8")

    print(f"gen_i159_ship_rule: threshold={thr} verdict={default_engine}")
    for name, g in gates.items():
        print(f"  {name}: met={g['met']}")
    print(f"  margin {margin * 100:+.2f} pp; D1 {d1}; attack e2e {attack_e2e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
