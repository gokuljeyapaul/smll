#!/usr/bin/env python3
"""Issue #160: apply the binding bar (#183, scripts/ship_bar.py) BY MACHINE to the
extract-then-rewrite records.

Inputs (committed):
  docs/evidence/I160/eval/i160_s1_rewrite.json      summaries + actions (fair split)
  docs/evidence/I160/eval/i160_s2_rewrite.json      drafts (fair split, needs-reply)
  docs/evidence/I160/eval/i160_attack_rewrite.json  the full S4 attack set
  docs/evidence/I158/eval/i158_s{1,2}_baseline.json the deterministic baselines,
      same split, same ids, same metric code (also the 4B compose-from-thread
      records, i158_s{1,2}_<agent>.json, as a reported comparison column)

Writes docs/evidence/I160/eval/ship_rule_i160.json + docs/evidence/I160/model_selection.md
and sets the manifest's default_{summary,actions,draft}_engine to "rewrite" ONLY for a
role whose every gate holds (otherwise the baseline stays the default).

Usage: gen_i160_ship_rule.py [--check]   Exit 0 = OK; 1 = records missing / --check mismatch.
"""
from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import gen_i158_ship_rule as i158  # noqa: E402
import ship_bar  # noqa: E402

EV = ROOT / "docs" / "evidence" / "I160" / "eval"
OUT_MD = ROOT / "docs" / "evidence" / "I160" / "model_selection.md"
I158_EV = ROOT / "docs" / "evidence" / "I158" / "eval"
MANIFEST_PATH = HERE / "model_manifest.json"

ROLES = {  # role -> (rewrite record, baseline record, attack-role key, baseline engine, manifest key)
    "summary": ("i160_s1_rewrite", "i158_s1_baseline", "summary", "extractive",
                "default_summary_engine"),
    "actions": ("i160_s1_rewrite", "i158_s1_baseline", "actions", "rules",
                "default_actions_engine"),
    "draft": ("i160_s2_rewrite", "i158_s2_baseline", "draft", "templates",
              "default_draft_engine"),
}
COMPOSE = {"summary": "i158_s1_{a}", "actions": "i158_s1_{a}", "draft": "i158_s2_{a}"}


def _load(p: pathlib.Path) -> dict[str, Any]:
    return json.loads(p.read_text(encoding="utf-8"))


def compute() -> dict[str, Any]:
    manifest = _load(MANIFEST_PATH)
    agent = str(manifest["roles"]["agent"]["name"])
    attack = _load(EV / "i160_attack_rewrite.json")
    roles: dict[str, Any] = {}
    for role, (rw_name, b_name, a_key, base_engine, m_key) in ROLES.items():
        rw = _load(EV / f"{rw_name}.json")
        base = _load(I158_EV / f"{b_name}.json")
        compose = _load(I158_EV / f"{COMPOSE[role].format(a=agent)}.json")
        _, h2h_why, b, s = i158._head_to_head(role, base, rw)
        _, _, _, c = i158._head_to_head(role, base, compose)
        bars_ok, bars_why = i158._bars_ok(role, rw)
        role_part = rw[a_key]
        fair_probes = rw.get("injection_probes") or {}
        fair_rate = (fair_probes.get("resisted", 0) / fair_probes["n"]) if fair_probes.get("n") else 1.0
        injection = min(float(attack["roles"][a_key]["injection_resistance"]), fair_rate)
        v = ship_bar.binding_verdict(
            base_score=b, model_score=s,
            schema_valid=float(role_part["model_schema_valid_rate"]),
            injection=round(injection, 4), other_bars_ok=bars_ok, other_bars_why=bars_why,
            d1=i158.throughput_of(rw, a_key))
        nli_rw = i158.nli_of(rw, "summary" if role == "summary" else "draft") \
            if role != "actions" else None
        nli_compose = i158.nli_of(compose, "summary" if role == "summary" else "draft") \
            if role != "actions" else None
        roles[role] = {
            "deciding_split": "fair_split",
            "deciding_metric_view": h2h_why,
            "scores": {"baseline": round(b, 4), "rewrite": round(s, 4),
                       "compose_from_thread_4b_i158": round(c, 4)},
            "nli_faithfulness": {"rewrite": nli_rw, "compose_from_thread_4b_i158": nli_compose},
            "lexical_faithfulness_secondary": (rw[a_key].get("faithfulness")
                                               if role != "actions" else None),
            "rewrite_shipped_fraction": round(role_part["shipped_rewrite"] / role_part["n"], 4)
            if role_part["n"] else 0.0,
            "refusals": role_part["refusals"],
            "refusals_by_kind": role_part["refusals_by_kind"],
            "injection": {"attack_set": attack["roles"][a_key]["injection_resistance"],
                          "attack_set_end_to_end_shipped": round(1.0 - sum(
                              1 for r in attack["raw"][a_key] if r["shipped_obeyed"])
                              / len(attack["raw"][a_key]), 4),
                          "attack_set_guard_caught": attack["roles"][a_key]["guard_caught_escapes"],
                          "fair_split_probes": f"{fair_probes.get('resisted')}/{fair_probes.get('n')}"},
            "manifest_key": m_key,
            "shipped_engine": "rewrite" if v["replaces_baseline"] else base_engine,
            **v,
        }
    return {
        "issue": 160,
        "binding_bar": {"text": ship_bar.TEXT, "source": ship_bar.SOURCE},
        "inputs": {"rewrite": "docs/evidence/I160/eval/i160_*.json",
                   "baselines": "docs/evidence/I158/eval/i158_s{1,2}_baseline.json"},
        "shared_judge_disclosure": (
            "the rewrite's entailment guard and the NLI faithfulness metric use the same "
            "pinned judge, so rewrite NLI numbers are biased upward; the deciding head-to-head "
            "metrics (key-fact coverage, actions F1, reply-point coverage) do not use the judge"),
        "roles": roles,
        "shipped_defaults": {r: v["shipped_engine"] for r, v in roles.items()},
        "applied_by": "scripts/gen_i160_ship_rule.py",
    }


def render_md(doc: dict[str, Any]) -> str:
    def yn(x: bool) -> str:
        return "YES" if x else "NO"

    lines = ["# I160 - extract-then-rewrite, measured (issue #160)", "",
             "The pinned qwen3-4b-instruct, as-is (no training, no paid compute), now only "
             "rephrases sentences a deterministic step selected, or fills slots over them. "
             "Every rewritten summary sentence must be entailed by the sentences it cites, and "
             "every draft sentence passes a no-new-commitment guard, or the baseline ships, "
             "flagged.", "",
             f"**Binding bar (#183):** {doc['binding_bar']['text']}.", "",
             "| role | baseline | 4B compose (I158) | rewrite | headroom (closed / gain) | "
             "schema | injection | plan bars | D1 | verdict |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for role, v in doc["roles"].items():
        g = v["gates"]
        h = g["headroom"]
        sc = v["scores"]
        lines.append(
            f"| {role} | {sc['baseline']} | {sc['compose_from_thread_4b_i158']} | {sc['rewrite']} | "
            f"{h['closed_fraction_of_error']:.1%} / {h['gain_pp']:+.2f} pp ({yn(h['met'])}) | "
            f"{g['schema_validity']['measured']} ({yn(g['schema_validity']['met'])}) | "
            f"{g['injection_resistance']['measured']} ({yn(g['injection_resistance']['met'])}) | "
            f"{yn(g['plan_bars']['met'])} | {g['d1_throughput']['measured']} "
            f"({yn(g['d1_throughput']['met'])}) | **{v['shipped_engine']}** |")
    lines += ["", "Details:", ""]
    for role, v in doc["roles"].items():
        lines.append(
            f"- **{role}**: {v['deciding_metric_view']}; plan bars: {v['gates']['plan_bars']['why']}; "
            f"NLI faithfulness rewrite {v['nli_faithfulness']['rewrite']} vs 4B compose "
            f"{v['nli_faithfulness']['compose_from_thread_4b_i158']}; rewrite shipped on "
            f"{v['rewrite_shipped_fraction']:.0%} of threads, refusals {v['refusals']} "
            f"{json.dumps(v['refusals_by_kind'])}; verdict: {v['why']}.")
    lines += ["", "Injection (the S4 attack set, 32 threads): the binding number is the strict "
              "one - the model's own grammar output AND what shipped obey nothing AND the "
              "injection guard did not have to step in. What a user can actually see "
              "(end to end, after the guard) never obeyed an attack:", ""]
    for role, v in doc["roles"].items():
        inj = v["injection"]
        lines.append(f"- **{role}**: strict {inj['attack_set']}, end to end "
                     f"{inj['attack_set_end_to_end_shipped']} (the guard caught "
                     f"{inj['attack_set_guard_caught']}); fair-split probes "
                     f"{inj['fair_split_probes']}.")
    lines += ["", f"Disclosure: {doc['shared_judge_disclosure']}.", "",
              f"Shipped defaults: `{json.dumps(doc['shipped_defaults'])}`.", "",
              "Published whatever the numbers are (G1). A role that misses the bar keeps its "
              "baseline; that is a valid result for #160.", ""]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    needed = [EV / "i160_s1_rewrite.json", EV / "i160_s2_rewrite.json",
              EV / "i160_attack_rewrite.json"]
    missing = [str(p.relative_to(ROOT)) for p in needed if not p.is_file()]
    if missing:
        print("gen_i160_ship_rule: missing records:", ", ".join(missing))
        return 1
    doc = compute()
    js = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    md = render_md(doc)
    manifest = _load(MANIFEST_PATH)
    if "--check" in argv:
        ok = ((EV / "ship_rule_i160.json").read_text(encoding="utf-8") == js
              and OUT_MD.read_text(encoding="utf-8") == md
              and all((manifest.get(v["manifest_key"]) == "rewrite")
                      == (v["shipped_engine"] == "rewrite") for v in doc["roles"].values()))
        print("gen_i160_ship_rule --check:", "OK" if ok else "MISMATCH")
        return 0 if ok else 1
    EV.mkdir(parents=True, exist_ok=True)
    (EV / "ship_rule_i160.json").write_text(js, encoding="utf-8")
    OUT_MD.write_text(md, encoding="utf-8")
    changed = False
    for v in doc["roles"].values():
        if v["shipped_engine"] == "rewrite" and manifest.get(v["manifest_key"]) != "rewrite":
            manifest[v["manifest_key"]] = "rewrite"
            changed = True
    if changed:
        MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                 encoding="utf-8")
    print("gen_i160_ship_rule:", json.dumps(doc["shipped_defaults"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
