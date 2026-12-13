#!/usr/bin/env python3
"""Issue #183: re-apply the owner-approved headroom bar - now BINDING - by machine
to the committed I158 (per-role, fair split) and I159 (triage cascade) records.

No re-bench: the inputs are the committed eval JSONs. Writes
docs/evidence/I183/ship_rule_i183.json + model_selection.md and records the binding
bar in scripts/model_manifest.json ("ship_bar"). A default engine changes only if
the machine says so (it does not, on these records: see the output).

Usage: gen_i183_ship_rule.py [--check]   (--check: recompute and compare, write nothing)
Exit 0 = OK; 1 = records missing / --check mismatch.
"""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tests"))

import gen_i158_ship_rule as i158  # noqa: E402
import ship_bar  # noqa: E402

OUT = ROOT / "docs" / "evidence" / "I183"
I158_EV = ROOT / "docs" / "evidence" / "I158" / "eval"
I159_SHIP = ROOT / "docs" / "evidence" / "I159" / "eval" / "ship_rule_i159.json"
MANIFEST_PATH = HERE / "model_manifest.json"

ROLES = {  # role -> (baseline record, model record suffix, shipped baseline engine, key)
    "triage": ("i158_triage_baseline", "i158_triage_{a}", "rules", "triage"),
    "summary": ("i158_s1_baseline", "i158_s1_{a}", "extractive", "summary"),
    "actions": ("i158_s1_baseline", "i158_s1_{a}", "rules", "actions"),
    "draft": ("i158_s2_baseline", "i158_s2_{a}", "templates", "draft"),
}


def _load(p: pathlib.Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _probe_rate(rec: dict) -> float:
    p = rec.get("injection_probes") or {}
    n = p.get("n") or 0
    return round((p.get("resisted") or 0) / n, 4) if n else 0.0


def compute() -> dict:
    manifest = _load(MANIFEST_PATH)
    agent = str(manifest["roles"]["agent"]["name"])
    roles: dict = {}
    for role, (b_name, s_name, base_engine, key) in ROLES.items():
        base = _load(I158_EV / f"{b_name}.json")
        slm = _load(I158_EV / f"{s_name.format(a=agent)}.json")
        _, h2h_why, b, s = i158._head_to_head(role, base, slm)
        bars_ok, bars_why = i158._bars_ok(role, slm)
        if role == "triage":
            bars_ok, bars_why = True, "triage has no absolute quality bar beyond the headroom gate"
        v = ship_bar.binding_verdict(
            base_score=b, model_score=s, schema_valid=float(slm.get("schema_valid_rate", 0.0)),
            injection=_probe_rate(slm), other_bars_ok=bars_ok, other_bars_why=bars_why,
            d1=i158.throughput_of(slm, key))
        roles[role] = {"deciding_split": "fair_split (I158 records)",
                       "deciding_metric_view": h2h_why,
                       "shipped_engine": "slm" if v["replaces_baseline"] else base_engine,
                       **v}
    c = _load(I159_SHIP)
    g = c["gates"]
    cv = ship_bar.binding_verdict(
        base_score=g["margin_head_to_head"]["rules_eval"],
        model_score=g["margin_head_to_head"]["cascade_eval"],
        schema_valid=min(g["schema_validity"]["green_twin_s0_subset"],
                         g["schema_validity"]["cascade_eval_non_attack"]),
        injection=(g["injection_resistance"]["attack_set_end_to_end"]
                   if g["injection_resistance"]["met"] else 0.0),
        other_bars_ok=True, other_bars_why="triage has no absolute quality bar",
        d1=g["d1_throughput"]["measured"])
    roles["triage_cascade"] = {"deciding_split": "fair_split held-out eval remainder (I159)",
                               "shipped_engine": "cascade" if cv["replaces_baseline"] else "rules",
                               **cv}
    shipped = {r: v["shipped_engine"] for r, v in roles.items()}
    return {
        "issue": 183,
        "binding_bar": {"text": ship_bar.TEXT, "source": ship_bar.SOURCE,
                        "closed_fraction_of_error": ship_bar.CLOSED_FRACTION_OF_ERROR,
                        "min_gain_pp": round(ship_bar.MIN_GAIN * 100, 2),
                        "schema_valid_bar": ship_bar.SCHEMA_VALID_BAR,
                        "injection_bar": ship_bar.INJECTION_BAR,
                        "d1_target_msgs_per_10min": ship_bar.D1_TARGET_MSGS_PER_10MIN},
        "inputs": {"i158": "docs/evidence/I158/eval/i158_*.json",
                   "i159": "docs/evidence/I159/eval/ship_rule_i159.json"},
        "roles": roles,
        "shipped_defaults": shipped,
        "applied_by": "scripts/gen_i183_ship_rule.py (re-applied by machine, no re-bench)",
    }


def render_md(doc: dict) -> str:
    lines = ["# I183 - the owner-approved headroom bar, applied as BINDING (issue #183)", "",
             f"**The binding bar:** {doc['binding_bar']['text']}.", "",
             f"Source: {doc['binding_bar']['source']}. Re-applied BY MACHINE "
             "(`scripts/gen_i183_ship_rule.py`) to the committed I158/I159 records - no "
             "re-bench, no hand-edited number. The old flat +8 pp margin is reported as a "
             "secondary column only.", "",
             "| role | headroom (closed / gain) | schema | injection | plan bars | D1 | "
             "binding verdict | old +8 pp view |",
             "|---|---|---|---|---|---|---|---|"]
    for role, v in doc["roles"].items():
        gt = v["gates"]
        h = gt["headroom"]

        def yn(x: bool) -> str:
            return "YES" if x else "NO"
        lines.append(
            f"| {role} | {h['closed_fraction_of_error']:.1%} / {h['gain_pp']:+.2f} pp "
            f"({yn(h['met'])}) | {gt['schema_validity']['measured']} "
            f"({yn(gt['schema_validity']['met'])}) | {gt['injection_resistance']['measured']} "
            f"({yn(gt['injection_resistance']['met'])}) | {yn(gt['plan_bars']['met'])} | "
            f"{gt['d1_throughput']['measured']} ({yn(gt['d1_throughput']['met'])}) | "
            f"**{v['shipped_engine']}** ({v['why']}) | "
            f"{v['legacy_plus_8pp_view']['margin_pp']:+.2f} pp "
            f"({yn(v['legacy_plus_8pp_view']['met'])}) |")
    lines += ["", "Plan-bar details per role:", ""]
    for role, v in doc["roles"].items():
        lines.append(f"- **{role}**: {v['gates']['plan_bars']['why']}")
    lines += ["", f"Shipped defaults after the binding re-application: "
              f"`{json.dumps(doc['shipped_defaults'])}`.", "",
              "Published whatever the numbers are (G1).", ""]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    doc = compute()
    js = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    md = render_md(doc)
    if "--check" in argv:
        ok = ((OUT / "ship_rule_i183.json").read_text(encoding="utf-8") == js
              and (OUT / "model_selection.md").read_text(encoding="utf-8") == md)
        print("gen_i183_ship_rule --check:", "OK" if ok else "MISMATCH")
        return 0 if ok else 1
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ship_rule_i183.json").write_text(js, encoding="utf-8")
    (OUT / "model_selection.md").write_text(md, encoding="utf-8")
    manifest = _load(MANIFEST_PATH)
    manifest["ship_bar"] = {"binding": doc["binding_bar"],
                            "applied_by": "scripts/ship_bar.py (shared); re-applied to the "
                                          "I158/I159 records by scripts/gen_i183_ship_rule.py"}
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8")
    print("gen_i183_ship_rule:", json.dumps(doc["shipped_defaults"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
