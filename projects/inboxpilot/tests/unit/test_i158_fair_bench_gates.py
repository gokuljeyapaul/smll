"""I158 fair-bench gates (issue #158): the saturation alarm + the gold-independence
test, as machine-checked unit gates on the committed records and fixtures.

RED (the committed red.log): the gates applied to TODAY'S deciding records - the
templated split's S1/S2 gold + the engines' recorded outputs - FAIL: the
baseline's summary coverage, actions F1 and draft reply-point coverage are
1.000 BY CONSTRUCTION (saturation alarm fires on every deciding metric) and the
gold-independence fractions are ~1.0 (the baselines match gold because gold was
built from their own output). The fair split's fixture, records and ship-rule
verdict do not exist yet, so the deciding-split gates fail on the missing
committed artifacts.

GREEN: the fair split (fixtures/mailboxes/fair_split.mbox + its independently
labelled gold, written per docs/eval/labelling_guide.md) passes both gates on
every measured role, and the committed I158 ship-rule verdict records it as the
deciding split; the templated split's alarms keep firing in that verdict (the
published disease record, machine-detected - never hand-waved away).
"""
from __future__ import annotations

import json

import pytest

from conftest import PROJECT_ROOT
from fair_gates import (
    GOLD_INDEPENDENCE_LIMIT,
    SATURATION_BAR,
    check_split,
    gold_independence_actions,
    gold_independence_draft,
    gold_independence_summary,
    load_split,
    saturation_flags_for_role,
)

pytestmark = pytest.mark.fast

I158_EV = PROJECT_ROOT / "docs" / "evidence" / "I158" / "eval"
FAIR_GOLD = PROJECT_ROOT / "fixtures" / "mailboxes" / "gold" / "fair_split.json"


def _templated() -> dict:
    return load_split("templated")


def _fair() -> dict:
    return load_split("fair_split")


# ---- the detector, proven against the committed disease record ----

def test_saturation_alarm_fires_on_the_templated_split():
    """Today's S1/S2 gold: the baselines score 1.000 on every deciding metric
    (gold built from their own output) - the alarm MUST flag every one."""
    t = _templated()
    for role in ("summary", "actions", "draft"):
        flags = saturation_flags_for_role(role, t["role_records"][role])
        assert flags is not None, f"{role}: the templated split must carry {role} records"
        deciding = flags["metrics"][flags["deciding_metric"]]
        assert deciding["saturated"], (
            f"{role}: the deciding metric {flags['deciding_metric']} max={deciding['max']} "
            f"must trip the {SATURATION_BAR} saturation bar on the by-construction gold")
        assert "baseline" in deciding["saturated_engines"]


def test_templated_triage_is_not_saturated_and_the_alarm_stays_silent():
    """The honest counter-example: S0 triage (rules macro-F1 0.7669, best SLM
    0.8333) is NOT saturated - the alarm must stay silent for it, so the alarm
    is a disease detector, not a blanket tripwire."""
    t = _templated()
    flags = saturation_flags_for_role("triage", t["role_records"]["triage"])
    assert flags is not None
    assert not flags["deciding_saturated"], flags
    assert all(not m["saturated"] for m in flags["metrics"].values()), flags


def test_gold_independence_fires_on_the_templated_split():
    """Gold built from the baselines' own output: one engine's recorded output
    covers/matches ALL of a thread's gold items for nearly every thread - far
    above the stated limit."""
    t = _templated()
    gold = t["gold_threads"]
    for role, fn in (("summary", gold_independence_summary),
                     ("actions", gold_independence_actions),
                     ("draft", gold_independence_draft)):
        verdict = fn(gold, t["role_records"][role])
        assert verdict["max_fraction"] > GOLD_INDEPENDENCE_LIMIT, (
            f"{role}: gold-independence max {verdict['max_fraction']} must exceed the "
            f"{GOLD_INDEPENDENCE_LIMIT} limit on the by-construction gold "
            f"(per engine: {verdict['per_engine']})")


def test_check_split_templated_fails_both_gates():
    verdict = check_split("templated")
    assert verdict["roles_measured"] == ["actions", "draft", "summary", "triage"]
    assert not verdict["deciding_metrics_clean"]
    assert not verdict["gold_independence_clean"]
    assert not verdict["gates_pass"]
    assert not verdict["may_decide_defaults"]


# ---- the deciding split: the fair split must exist and pass both gates ----

def test_fair_split_fixture_and_verdict_are_committed():
    """The independent split (fixtures + gold), its measured records and the
    machine-written ship-rule verdict that names the deciding split."""
    assert FAIR_GOLD.is_file(), (
        "the fair-split fixture + gold are not committed "
        "(fixtures/mailboxes/fair_split.mbox + gold/fair_split.json)")
    verdict_path = I158_EV / "ship_rule_i158.json"
    assert verdict_path.is_file(), (
        "the I158 ship-rule verdict is not committed (docs/evidence/I158/eval/ship_rule_i158.json) "
        "- the machine must record which split decides and its gate results")
    verdict = json.loads(verdict_path.read_text(encoding="utf-8"))
    assert verdict["deciding_split"] == "fair_split", verdict.get("deciding_split")
    assert verdict["gates"]["fair_split"]["gates_pass"], verdict["gates"]["fair_split"]


def test_fair_split_passes_both_gates_on_every_measured_role():
    """GREEN acceptance: the new split is measured for every role and NO engine,
    baseline included, saturates a deciding metric or matches the gold beyond
    the stated fraction."""
    verdict = check_split("fair_split")
    assert verdict["roles_measured"] == ["actions", "draft", "summary", "triage"], (
        "every role must be measured on the fair split")
    assert verdict["deciding_metrics_clean"], verdict["saturation"]
    assert verdict["gold_independence_clean"], verdict["gold_independence"]
    assert verdict["gates_pass"], verdict
    for role, flags in verdict["saturation"].items():
        deciding = flags["metrics"][flags["deciding_metric"]]
        assert deciding["max"] < SATURATION_BAR, (role, deciding)
    for role, gi in verdict["gold_independence"].items():
        assert gi["max_fraction"] <= GOLD_INDEPENDENCE_LIMIT, (role, gi)


def test_ship_rule_verdict_records_the_templated_alarms():
    """The alarm is not retrospective whitewashing: the committed verdict still
    flags the templated split's deciding metrics as SATURATED (the published
    disease record) while the fair split decides."""
    verdict = json.loads((I158_EV / "ship_rule_i158.json").read_text(encoding="utf-8"))
    templated = verdict["gates"]["templated"]
    assert not templated["gates_pass"], templated
    for role in ("summary", "actions", "draft"):
        assert templated["saturation"][role]["deciding_saturated"], (
            f"{role}: the templated split's deciding metric must stay flagged SATURATED")
