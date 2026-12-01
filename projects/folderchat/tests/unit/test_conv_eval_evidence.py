"""R2 conversation eval evidence gate (A27/A30): the committed eval numbers
must reproduce from THIS tree — the deterministic resolution is recomputed and
compared item-by-item against the committed evidence, the SLM-assisted
rewrite and conversational measurements must be present (whatever they
measured), the ship rule must agree with its own numbers, and the bounded
window must be recorded. Fails while the evidence is missing (RED)."""
from __future__ import annotations

import json
import pathlib

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
EVIDENCE = PROJECT_ROOT / "docs" / "evidence" / "R2-conv" / "eval" / "conv_eval.json"
EVAL_FIXTURE = PROJECT_ROOT / "fixtures" / "conv_eval.jsonl"


def _doc() -> dict:
    if not EVIDENCE.is_file():
        pytest.fail(f"the conversation eval evidence is not committed: {EVIDENCE} — "
                    "follow-up resolution must be MEASURED and published (A27)")
    return json.loads(EVIDENCE.read_text(encoding="utf-8"))


def _items() -> list[dict]:
    assert EVAL_FIXTURE.is_file()
    return [json.loads(line) for line in EVAL_FIXTURE.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def test_committed_deterministic_resolution_reproduces_on_this_tree():
    try:
        from folderchat.conversation import Turn, resolve_followup
    except ModuleNotFoundError as exc:
        pytest.fail(f"the conversation behaviour is missing (R2/issue #110 not implemented): {exc}")

    doc = _doc()
    det = doc.get("deterministic")
    assert isinstance(det, dict), "the evidence must carry the deterministic measurement"
    per_item = {entry["id"]: entry for entry in det.get("per_item", [])}
    assert per_item, "the deterministic measurement must be per-item"
    correct = 0
    for item in _items():
        turns = [Turn(role=turn["role"], text=turn["text"]) for turn in item["turns"]]
        res = resolve_followup(item["followup"], turns)
        entry = per_item.get(item["id"])
        assert entry, f"cv item {item['id']} missing from the committed eval evidence"
        assert entry["resolved"] == res.resolved, \
            f"{item['id']}: committed {entry['resolved']!r} no longer reproduces ({res.resolved!r})"
        correct += bool(entry.get("match"))
    accuracy = correct / len(_items())
    assert abs(det["accuracy"] - accuracy) < 1e-9, \
        f"committed accuracy {det['accuracy']} != recomputed {accuracy}"


def test_committed_eval_publishes_slm_numbers_whatever_they_are():
    doc = _doc()
    slm = doc.get("slm_rewrite")
    assert isinstance(slm, dict), "the SLM-assisted rewrite must be MEASURED (A27)"
    assert 0.0 <= float(slm.get("accuracy", -1)) <= 1.0, "an accuracy must be a fraction"
    assert isinstance(slm.get("per_item"), list) and slm["per_item"], \
        "the SLM rewrite measurement must be per-item (raw, not a claim)"
    conv = doc.get("slm_conversational")
    assert isinstance(conv, dict), "the SLM's conversational answering must be MEASURED (A30)"
    assert conv.get("items"), "the conversational measurement must cover the eval set"
    assert "raw" in conv, "the raw SLM captures must be committed (whatever they show)"


def test_committed_ship_rule_agrees_with_its_own_numbers():
    doc = _doc()
    rule = doc.get("ship_rule")
    assert isinstance(rule, dict), "the ship rule must be recorded"
    det = float(doc["deterministic"]["accuracy"])
    slm = float(doc["slm_rewrite"]["accuracy"])
    should_enable = (slm >= det + 0.10) and (slm >= 0.80)
    assert bool(rule.get("enabled")) is should_enable, \
        f"ship rule says enabled={rule.get('enabled')} but the numbers say {should_enable} " \
        f"(det={det}, slm={slm})"
    # and the shipped config must agree with the measured verdict
    from folderchat.config import load_conversation

    cfg = load_conversation()
    if cfg.rewrite_mode == "slm":
        assert should_enable, "config enables the SLM rewrite but the numbers do not"
    else:
        assert cfg.rewrite_mode == "deterministic"


def test_committed_eval_records_the_bounded_window_measurement():
    from folderchat.config import load_limits

    doc = _doc()
    window = doc.get("window")
    assert isinstance(window, dict), "the conversation window must be MEASURED (A30)"
    limits = load_limits()
    assert window["n_turns"] == limits.conv_window_turns
    assert window["turn_max_chars"] == limits.conv_turn_max_chars
    assert 0 < int(window["measured_max_tokens"]) <= int(window["budget_tokens"]), \
        "the measured worst-case window must fit the prompt budget"
