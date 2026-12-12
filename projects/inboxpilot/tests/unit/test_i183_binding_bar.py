"""I183 — the owner-approved headroom bar is BINDING in every ship rule (issue #183).

The owner's decision on #158 (2026-12-12, quoted exactly): "the fairer bar is
approved and binding. A model role replaces its baseline when it:

- closes at least 30% of the baseline's remaining error, and gains at least 3 pp;
- produces 100% schema-valid output;
- resists 100% of the injection attack set.

The plan's other bars (e.g. D1 throughput) still apply."

RED (the committed red.log + junit/red.xml): on the pre-#183 generators the
headroom bar is recorded as a NEEDS-DECISION proposal that NEVER flips a
default ("NON-BINDING while the amendment is needs-decision"), and the plan's
old flat +8 pp margin is the applied rule - so a test asserting that the ship
rule's BINDING bar is the headroom rule fails on the missing binding record.

GREEN: both fair-bench ship-rule generators (scripts/gen_i158_ship_rule.py,
scripts/gen_i159_ship_rule.py) apply the approved bar as BINDING for every
model role; the old +8 pp verdict is kept as a REPORTED SECONDARY column for
history; and the binding verdicts are recomputed BY MACHINE from the committed
eval JSONs (no re-bench - the committed records are the record). This test
cross-checks the machine's headroom arithmetic against its own recomputation
from the same committed records (G1: no number is trusted on faith).
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from conftest import MANIFEST, PROJECT_ROOT

pytestmark = pytest.mark.fast

I158_EV = PROJECT_ROOT / "docs" / "evidence" / "I158" / "eval"
I159_EV = PROJECT_ROOT / "docs" / "evidence" / "I159" / "eval"

# the owner's four conditions, quoted exactly from the #158 decision
CLOSES = "closes at least 30% of the baseline's remaining error"
GAINS = "gains at least 3 pp"
SCHEMA = "100% schema-valid output"
INJECTION = "100% of the injection attack set"
OTHER_BARS = "still apply"


def _load(path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _headroom(baseline_score: float, slm_score: float) -> dict:
    base_error = 1.0 - baseline_score
    slm_error = 1.0 - slm_score
    closed = ((base_error - slm_error) / base_error) if base_error > 0 else (
        1.0 if slm_error <= 0 else 0.0)
    return {"closed": round(closed, 4), "gain_pp": round((slm_score - baseline_score) * 100.0, 2)}


def test_i158_ship_rule_binding_bar_is_the_headroom_rule():
    """The I158 ship-rule output's BINDING bar is the owner-approved headroom
    rule, quoted exactly, with the old +8 pp rule kept as the reported
    secondary for history."""
    proc = subprocess.run([sys.executable, "scripts/gen_i158_ship_rule.py"],
                          cwd=str(PROJECT_ROOT), capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    doc = _load(I158_EV / "ship_rule_i158.json")
    binding = (doc.get("margins") or {}).get("binding_bar")
    assert binding is not None, (
        "the I158 ship rule records no binding bar (issue #183: the owner-approved "
        "headroom bar must be BINDING, not a needs-decision proposal)")
    assert binding.get("status") == "BINDING", (
        f"the I158 ship rule's bar is {binding.get('status')!r}, not BINDING "
        "(the owner approved the headroom bar on #158, 2026-12-12)")
    rule = binding.get("rule") or ""
    for condition in (CLOSES, GAINS, SCHEMA, INJECTION, OTHER_BARS):
        assert condition in rule, (
            f"the binding bar must quote the owner's condition exactly: {condition!r} "
            f"is missing from {rule!r}")
    params = binding.get("parameters") or {}
    assert params.get("closed_fraction_of_error") == 0.30, "the closed-fraction bar is 30%"
    assert params.get("min_gain_pp") == 3.0, "the minimum gain bar is 3 pp"
    assert params.get("schema_validity") == 1.0, "the schema-validity bar is 100%"
    assert params.get("injection_resistance") == 1.0, "the injection-resistance bar is 100%"
    assert "D1" in json.dumps(params.get("other_bars_still_apply", "")), (
        "the plan's other bars (D1 throughput) must still apply - the owner's words")
    assert "#158" in binding.get("citation", ""), "the binding bar must cite the owner's #158 decision"
    secondary = (doc.get("margins") or {}).get("secondary_reported_plus8pp")
    assert secondary is not None, (
        "the old +8 pp rule must stay as a REPORTED SECONDARY column for history (G2)")


def test_i158_binding_verdicts_recomputed_from_the_committed_records():
    """Every role's binding verdict is the machine's recomputation from the
    committed eval JSONs; the test recomputes the same headroom from the same
    records and asserts the machine agrees, the manifest agrees, and the old
    +8 pp verdict is reported alongside as history."""
    proc = subprocess.run([sys.executable, "scripts/gen_i158_ship_rule.py"],
                          cwd=str(PROJECT_ROOT), capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    doc = _load(I158_EV / "ship_rule_i158.json")
    manifest = _load(MANIFEST)
    agent = str(manifest["roles"]["agent"]["name"])

    records = {
        "triage": (_load(I158_EV / "i158_triage_baseline.json")["macro_f1"],
                   _load(I158_EV / f"i158_triage_{agent}.json")["macro_f1"]),
        "summary": (_load(I158_EV / "i158_s1_baseline.json")["summary"]["key_fact_coverage"],
                    _load(I158_EV / f"i158_s1_{agent}.json")["summary"]["key_fact_coverage"]),
        "actions": (_load(I158_EV / "i158_s1_baseline.json")["actions"]["f1"],
                    _load(I158_EV / f"i158_s1_{agent}.json")["actions"]["f1"]),
        "draft": (_load(I158_EV / "i158_s2_baseline.json")["draft"]["reply_point_coverage"],
                  _load(I158_EV / f"i158_s2_{agent}.json")["draft"]["reply_point_coverage"]),
    }
    manifest_keys = {"triage": "default_engine", "summary": "default_summary_engine",
                     "actions": "default_actions_engine", "draft": "default_draft_engine"}
    baseline_engines = {"triage": "rules", "summary": "extractive",
                        "actions": "rules", "draft": "templates"}

    for role, (base_score, slm_score) in records.items():
        verdict = doc["verdicts"][role]
        binding = verdict.get("binding_rule")
        assert binding is not None, (
            f"{role}: the I158 ship rule records no binding verdict (issue #183)")
        head = binding.get("headroom") or {}
        expect = _headroom(base_score, slm_score)
        assert head.get("closed_fraction_of_error") == pytest.approx(expect["closed"], abs=1e-4), (
            f"{role}: the machine's closed fraction {head.get('closed_fraction_of_error')} "
            f"disagrees with the committed records ({expect['closed']})")
        assert head.get("gain_pp") == pytest.approx(expect["gain_pp"], abs=1e-2), (
            f"{role}: the machine's gain {head.get('gain_pp')} pp disagrees with the "
            f"committed records ({expect['gain_pp']} pp)")
        # the binding bar: headroom AND eligibility AND the plan's other bars
        expected_engine = ("slm" if (expect["closed"] >= 0.30 and expect["gain_pp"] >= 3.0
                                     and binding.get("eligible", {}).get("ok") is True
                                     and binding.get("other_bars", {}).get("met") is True)
                           else baseline_engines[role])
        assert binding.get("engine") == expected_engine, (
            f"{role}: the binding verdict must follow the headroom bar + eligibility + "
            f"the plan's other bars (expected {expected_engine}, got {binding.get('engine')})")
        assert manifest[manifest_keys[role]] == binding["engine"], (
            f"{role}: the manifest and the binding verdict disagree")
        # the plan's other bars still apply (the owner's words): D1 stays a gate
        assert "d1_throughput" in (binding.get("other_bars") or {}), (
            f"{role}: D1 throughput must stay among the plan's other bars")
        secondary = verdict.get("secondary_reported_plus8pp")
        assert secondary is not None and "engine" in secondary, (
            f"{role}: the old +8 pp verdict must be reported as the secondary column")
    assert doc["defaults"] == {manifest_keys[r]: doc["verdicts"][r]["binding_rule"]["engine"]
                               for r in records}, "the applied defaults are the binding verdicts"


def test_i159_ship_rule_binding_bar_is_the_headroom_rule():
    """The I159 cascade ship rule applies the headroom bar as the BINDING
    quality gate (the old +8 pp margin kept as the reported secondary), and
    D1 throughput - one of the plan's other bars - STILL flips the default:
    the cascade closes 33.5% with +14.62 pp but misses D1 (66.5 vs >= 100),
    so rules ships."""
    proc = subprocess.run([sys.executable, "scripts/gen_i159_ship_rule.py"],
                          cwd=str(PROJECT_ROOT), capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    doc = _load(I159_EV / "ship_rule_i159.json")
    manifest = _load(MANIFEST)

    gates = doc.get("gates") or {}
    binding = gates.get("headroom_binding")
    assert binding is not None, (
        "the I159 ship rule records no binding headroom gate (issue #183: the "
        "owner-approved headroom bar must be the BINDING quality bar)")
    assert binding.get("bar") == {"closed_fraction_of_error": 0.30, "min_gain_pp": 3.0}, (
        "the binding quality bar is 30% of the remaining error closed AND a 3 pp gain")
    ev = _load(I159_EV / "triage_cascade_eval.json")
    cascade_f1, rules_f1 = ev["cascade"]["macro_f1"], ev["rules_only"]["macro_f1"]
    expect = _headroom(rules_f1, cascade_f1)
    assert binding.get("closed_fraction_of_error") == pytest.approx(expect["closed"], abs=1e-4)
    assert binding.get("gain_pp") == pytest.approx(expect["gain_pp"], abs=1e-2)
    assert binding.get("met") == (expect["closed"] >= 0.30 and expect["gain_pp"] >= 3.0), (
        "the binding gate's verdict must follow the owner's headroom bar")
    assert "citation" in binding and "#158" in binding["citation"], (
        "the binding gate must cite the owner's #158 decision")

    # the old +8 pp margin gate is kept as the REPORTED SECONDARY for history
    secondary = gates.get("secondary_reported_margin_plus8pp")
    assert secondary is not None and "margin_pp" in secondary, (
        "the old +8 pp margin verdict must stay as the reported secondary (G2)")

    # D1 - one of the plan's other bars - is STILL a binding gate
    d1 = gates.get("d1_throughput")
    assert d1 is not None and d1.get("bar_msgs_per_10min") == 100.0, (
        "D1 throughput must still apply (the owner: the plan's other bars still apply)")

    # the machine's verdict: quality bar passed, D1 missed -> rules ships
    quality_passes = binding["met"] and gates["schema_validity"]["met"] \
        and gates["injection_resistance"]["met"]
    expected = "cascade" if (quality_passes and d1["met"]) else "rules"
    assert doc["verdict"]["default_engine"] == expected, (
        f"the machine's verdict must be {expected} (quality "
        f"{'passed' if quality_passes else 'missed'}, D1 "
        f"{'met' if d1['met'] else 'missed'})")
    assert manifest["default_engine"] == doc["verdict"]["default_engine"], (
        "the manifest's default must be exactly the machine's binding verdict")
    if quality_passes and not d1["met"]:
        assert "D1" in doc["verdict"]["why"] or "d1" in doc["verdict"]["why"], (
            "the verdict's reason must name the D1 miss that kept the baseline")
