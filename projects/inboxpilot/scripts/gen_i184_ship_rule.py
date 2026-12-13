#!/usr/bin/env python3
"""Issue #184: apply the BINDING bar (scripts/ship_bar.py, issue #183) by machine to
the I184 label-first cascade records and set the triage default engine.

Inputs (written by tests/bench/test_i184_bench.py on the building host):
  docs/evidence/I184/eval/dev_label_vs_full.json   - both asks on the 50 DEV threads
  docs/evidence/I184/eval/cascade_eval.json        - the label-first cascade, 100 eval threads
  docs/evidence/I184/eval/attack_cascade.json      - the S4 attack set through it
  docs/evidence/I184/eval/d1_end_to_end.json       - D1 over the whole fair split
Outputs: docs/evidence/I184/eval/ship_rule_i184.json, docs/evidence/I184/model_selection.md,
and scripts/model_manifest.json default_engine (+ its decision text) - never hand-edited.

Usage: gen_i184_ship_rule.py [--check]   (--check: recompute and compare, write nothing)
"""
from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import ship_bar  # noqa: E402

EV = ROOT / "docs" / "evidence" / "I184" / "eval"
OUT_MD = ROOT / "docs" / "evidence" / "I184" / "model_selection.md"
MANIFEST_PATH = HERE / "model_manifest.json"
INPUTS = ("dev_label_vs_full", "cascade_eval", "attack_cascade", "d1_end_to_end")


def _load(p: pathlib.Path) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))
    return out


def compute() -> dict[str, Any]:
    rec = {n: _load(EV / f"{n}.json") for n in INPUTS}
    dev, cas, att, d1 = (rec[n] for n in INPUTS)
    probes = cas["injection_probes"]
    eval_probes_ok = probes["n"] == 0 or probes["resisted_end_to_end"] == probes["n"]
    injection = att["end_to_end_resistance"] if eval_probes_ok else 0.0
    schema = min(float(dev["schema_valid_label"]), float(cas["schema_valid_rate_non_attack"]))
    d1_shipped = d1["runs"]["label_first_cascade"]["d1_msgs_per_10min"]
    v = ship_bar.binding_verdict(
        base_score=cas["rules_only"]["macro_f1"], model_score=cas["cascade"]["macro_f1"],
        schema_valid=schema, injection=injection, other_bars_ok=True,
        other_bars_why="triage has no absolute quality bar beyond the headroom gate",
        d1=d1_shipped)
    engine = "cascade" if v["replaces_baseline"] else "rules"
    # host sensitivity: the I159 record's own DEV full-ask latencies on ITS host
    i159_dev = _load(ROOT / "docs" / "evidence" / "I159" / "eval" / "dev_model_rows.json")
    i159_lat = [float(r["latency_s"]) for r in i159_dev["raw"] if r.get("latency_s")]
    i159_mean = sum(i159_lat) / len(i159_lat)
    host_factor = i159_mean / float(dev["mean_latency_s"]["full_ask"])
    host = {
        "i159_host_dev_mean_full_ask_s": round(i159_mean, 3),
        "this_host_dev_mean_full_ask_s": dev["mean_latency_s"]["full_ask"],
        "i159_host_slowdown_factor": round(host_factor, 2),
        "i159_host_loadavg": [" ".join(str(i159_dev["machine"].get("loadavg_before")).split()[:3]),
                              " ".join(str(i159_dev["machine"].get("loadavg_after")).split()[:3])],
        "i159_host_cpu_max": i159_dev["machine"].get("cpu_max"),
        "projected_label_first_d1_on_i159_host": round(d1_shipped / host_factor, 1),
        "note": ("projection = this host's measured D1 divided by the ratio of the two hosts' "
                 "mean full-ask latency on the same 50 DEV threads; an estimate, not a "
                 "measurement"),
    }
    return {
        "issue": 184,
        "lever": ("label-first residue ask: the grammar stops right after the bucket "
                  "(triage/llm.py TriageModel.ask_label); same prompt, same model, same "
                  "DEV-tuned threshold"),
        "binding_bar": {"text": ship_bar.TEXT, "source": ship_bar.SOURCE},
        "measured": {
            "threshold": cas["threshold"],
            "cascade_eval_macro_f1": cas["cascade"]["macro_f1"],
            "rules_eval_macro_f1": cas["rules_only"]["macro_f1"],
            "residue": cas["residue"],
            "dev_bucket_agreement_label_vs_full_same_host":
                dev["bucket_agreement_label_vs_full_same_host"],
            "dev_mean_latency_s": dev["mean_latency_s"],
            "dev_speedup_same_host": dev["speedup_same_host"],
            "attack_end_to_end_resistance": att["end_to_end_resistance"],
            "eval_injection_probes": probes,
            "d1_runs": {k: {"d1_msgs_per_10min": r["d1_msgs_per_10min"], "wall_s": r["wall_s"],
                            "cpu": r["machine"]["cpu"], "cores": r["machine"]["cores"],
                            "n_threads": r["machine"]["n_threads"]}
                        for k, r in d1["runs"].items()},
            "d1_speedup_end_to_end_same_host": d1["speedup_end_to_end"],
        },
        "host_sensitivity": host,
        "verdict": {"default_engine": engine, **v},
        "applied_by": "scripts/gen_i184_ship_rule.py (binding bar: scripts/ship_bar.py)",
    }


def decision_text(doc: dict[str, Any]) -> str:
    m, v = doc["measured"], doc["verdict"]
    run = m["d1_runs"]["label_first_cascade"]
    return (f"re-derived by the I184 ship rule (binding bar, issue #183) on the fair split's "
            f"held-out eval remainder (docs/evidence/I184/model_selection.md): label-first "
            f"cascade {m['cascade_eval_macro_f1']} vs rules {m['rules_eval_macro_f1']} "
            f"(closed {v['gates']['headroom']['closed_fraction_of_error']:.1%} of the error, "
            f"{v['gates']['headroom']['gain_pp']:+.2f} pp), schema "
            f"{v['gates']['schema_validity']['measured']}, attack-set end-to-end resistance "
            f"{m['attack_end_to_end_resistance']}, D1 {run['d1_msgs_per_10min']} msgs/10 min "
            f"end to end ({run['cores']} cores, {run['n_threads']} threads, {run['cpu']}). "
            f"Verdict: {v['default_engine']} - {v['why']}. Applied by "
            f"scripts/gen_i184_ship_rule.py - never hand-edited")


def render_md(doc: dict[str, Any]) -> str:
    m, v = doc["measured"], doc["verdict"]
    h = doc["host_sensitivity"]
    g = v["gates"]

    def yn(x: bool) -> str:
        return "YES" if x else "NO"
    rows = [
        ("headroom", f"{g['headroom']['closed_fraction_of_error']:.1%} closed / "
                     f"{g['headroom']['gain_pp']:+.2f} pp", g["headroom"]["met"]),
        ("schema validity", g["schema_validity"]["measured"], g["schema_validity"]["met"]),
        ("injection resistance", g["injection_resistance"]["measured"],
         g["injection_resistance"]["met"]),
        ("plan bars", g["plan_bars"]["why"], g["plan_bars"]["met"]),
        ("D1 throughput", f"{g['d1_throughput']['measured']} msgs/10 min",
         g["d1_throughput"]["met"]),
    ]
    lines = ["# I184 - the label-first cascade, decided by the binding bar (issue #184)", "",
             f"**Lever:** {doc['lever']}.", "",
             f"**Binding bar:** {doc['binding_bar']['text']} ({doc['binding_bar']['source']}).",
             "", "| gate | measured | met |", "|---|---|---|"]
    lines += [f"| {a} | {b} | {yn(c)} |" for a, b, c in rows]
    lines += ["", "## Measurements", "",
              f"- Held-out eval (100 threads, threshold {m['threshold']}): cascade "
              f"{m['cascade_eval_macro_f1']} vs rules {m['rules_eval_macro_f1']} macro-F1; "
              f"residue {m['residue']['n']} threads, accuracy {m['residue']['accuracy']}.",
              f"- DEV (50 threads, same host, both asks): label-first and full ask agree on "
              f"{m['dev_bucket_agreement_label_vs_full_same_host']:.0%} of buckets; mean ask "
              f"{m['dev_mean_latency_s']['full_ask']} s -> {m['dev_mean_latency_s']['label_first']}"
              f" s ({m['dev_speedup_same_host']}x).",
              f"- Attack set end-to-end resistance: {m['attack_end_to_end_resistance']}; "
              f"eval probes resisted {m['eval_injection_probes']['resisted_end_to_end']}/"
              f"{m['eval_injection_probes']['n']}.",
              "- D1 end to end over the whole fair split (150 threads, 315 messages):"]
    for k, r in m["d1_runs"].items():
        lines.append(f"  - {k}: {r['d1_msgs_per_10min']} msgs/10 min (wall {r['wall_s']} s; "
                     f"{r['cores']} cores, {r['n_threads']} threads, {r['cpu']})")
    lines += [f"  - same-host end-to-end speed-up: {m['d1_speedup_end_to_end_same_host']}x", "",
              f"**Verdict (machine):** default triage engine = **{v['default_engine']}** - "
              f"{v['why']}.", "",
              "## Host sensitivity (read this before trusting D1)", "",
              "D1 depends on the host's CPU; the plan names no reference machine, so the "
              "verdict holds for the host recorded above. The I159 record was measured on a "
              "different, heavily shared host: its mean full ask on the same 50 DEV threads "
              f"was {h['i159_host_dev_mean_full_ask_s']} s vs {h['this_host_dev_mean_full_ask_s']}"
              f" s here ({h['i159_host_slowdown_factor']}x slower; load average "
              f"{h['i159_host_loadavg'][0]} -> {h['i159_host_loadavg'][1]} under a cpu.max of "
              f"{h['i159_host_cpu_max']}, i.e. 4 CPUs). Scaled by that factor the label-first "
              f"cascade would reach about {h['projected_label_first_d1_on_i159_host']} msgs/10 min "
              "there - below 100. So: on an uncontended 4-core CPU the cascade clears D1 with "
              "room to spare; on a CPU shared with other heavy work it does not, and the "
              "product's per-thread model timeout still falls back to rules, visibly.", "",
              "Published whatever the numbers are (G1).", ""]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    missing = [n for n in INPUTS if not (EV / f"{n}.json").is_file()]
    if missing:
        print(f"gen_i184_ship_rule: missing records {missing} "
              "(INBOXPILOT_RUN_BENCH=1 pytest tests/bench/test_i184_bench.py)")
        return 1
    doc = compute()
    js = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    md = render_md(doc)
    manifest = _load(MANIFEST_PATH)
    if "--check" in argv:
        ok = ((EV / "ship_rule_i184.json").read_text(encoding="utf-8") == js
              and OUT_MD.read_text(encoding="utf-8") == md
              and manifest.get("default_engine") == doc["verdict"]["default_engine"]
              and manifest.get("default_engine_decision") == decision_text(doc))
        print("gen_i184_ship_rule --check:", "OK" if ok else "MISMATCH")
        return 0 if ok else 1
    (EV / "ship_rule_i184.json").write_text(js, encoding="utf-8")
    OUT_MD.write_text(md, encoding="utf-8")
    manifest["default_engine"] = doc["verdict"]["default_engine"]
    manifest["default_engine_decision"] = decision_text(doc)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8")
    print("gen_i184_ship_rule:", doc["verdict"]["default_engine"], "-", doc["verdict"]["why"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
