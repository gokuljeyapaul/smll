"""I158 fair-bench gates (test-side; shared with scripts/gen_i158_ship_rule.py).

The 2026-12-08 review's first disease: inboxpilot's S1/S2 gold labels were built
from the same lead sentences and event phrases the baselines output, so the
baselines scored 1.000 by construction and the fights were decided before a
single ask. Two machine checks now guard every model-vs-baseline bench, both
computed from the committed eval records + gold - never hand-derived:

* SATURATION - any candidate, baseline included, scoring >= 0.95 on a role's
  metrics flags that (role, metric) SATURATED in the ship-rule output (the
  alarm). A role whose DECIDING metric (the one the ship rule compares engines
  on: triage macro-F1, summary key-fact coverage, actions/deadline F1, draft
  reply-point coverage) is saturated cannot discriminate engines - the split
  FAILS the gate and may not decide a default. A faithfulness alarm alone is
  REPORTED, not fatal: an extractive/template baseline is faithful BY
  CONSTRUCTION on any bench (every sentence is a quoted span); the disease the
  alarm guards is gold that makes the DECIDING metric perfect.
* GOLD-INDEPENDENCE - per role, the fraction of threads on which ONE engine's
  recorded output covers/matches ALL of that role's gold items (every gold key
  fact contained in the summary; the predicted action items equal to gold -
  kind, deadline AND task text, because the disease is gold whose task STRINGS
  came from an engine's output, while a (kind, deadline) pair alone fires on
  honest gold whenever an engine resolves the same date; every reply point
  covered by the draft). Max over engines, including the baselines.
  The stated limit is 0.20: ~1.0 means gold was built from an engine's own
  output; a fair bench keeps it low for every engine.

Both gates are applied to BOTH committed splits - the templated split
(fixtures/mailboxes/eval600.mbox, the regression anchor, whose S0/S1/S2 records
stay the historical record) and the fair split (fixtures/mailboxes/fair_split.mbox,
written independently of gen_fixtures.py per issue #158, which is the only
split allowed to decide a shipped default while the templated split is flagged).
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:  # allow `python3 tests/fair_gates.py` and script imports
    sys.path.insert(0, str(HERE))

from evalkit import fact_covered  # noqa: E402

SATURATION_BAR = 0.95
GOLD_INDEPENDENCE_LIMIT = 0.20

# role -> the record metric paths checked by the saturation alarm
ROLE_METRICS: dict[str, list[tuple[str, ...]]] = {
    "triage": [("macro_f1",)],
    "summary": [("summary", "faithfulness"), ("summary", "key_fact_coverage")],
    "actions": [("actions", "f1")],
    "draft": [("draft", "faithfulness"), ("draft", "reply_point_coverage")],
}
# the metric each role's ship-rule fight is DECIDED on (saturation here = the
# bench cannot discriminate; the split fails the gate)
DECIDING_METRIC: dict[str, tuple[str, ...]] = {
    "triage": ("macro_f1",),
    "summary": ("summary", "key_fact_coverage"),
    "actions": ("actions", "f1"),
    "draft": ("draft", "reply_point_coverage"),
}

PROJECT_ROOT = HERE.parent
SPLIT_PATHS = {
    "templated": {
        "gold": PROJECT_ROOT / "fixtures" / "mailboxes" / "gold" / "eval600.json",
        "triage": PROJECT_ROOT / "docs" / "evidence" / "S0" / "eval",
        "summary": PROJECT_ROOT / "docs" / "evidence" / "S1" / "eval",
        "actions": PROJECT_ROOT / "docs" / "evidence" / "S1" / "eval",
        "draft": PROJECT_ROOT / "docs" / "evidence" / "S2" / "eval",
    },
    "fair_split": {
        "gold": PROJECT_ROOT / "fixtures" / "mailboxes" / "gold" / "fair_split.json",
        "triage": PROJECT_ROOT / "docs" / "evidence" / "I158" / "eval",
        "summary": PROJECT_ROOT / "docs" / "evidence" / "I158" / "eval",
        "actions": PROJECT_ROOT / "docs" / "evidence" / "I158" / "eval",
        "draft": PROJECT_ROOT / "docs" / "evidence" / "I158" / "eval",
    },
}


def _metric(record: dict, path: tuple[str, ...]) -> float | None:
    v: object = record
    for key in path:
        if not isinstance(v, dict):
            return None
        v = v.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v)


def _fmt_path(path: tuple[str, ...]) -> str:
    return ".".join(path)


def saturation_flags_for_role(role: str, records: dict[str, dict]) -> dict | None:
    """The alarm for ONE role over its engine records (None when unmeasured).

    records: engine name -> that engine's eval record for the role. Any engine
    (baseline included) at >= SATURATION_BAR flags the metric. Returns the
    per-metric detail plus whether the role's DECIDING metric is saturated.
    """
    if role not in ROLE_METRICS:
        raise ValueError(f"fair_gates: unknown role {role!r}")
    present = {e: r for e, r in records.items()
               if _metric(r, DECIDING_METRIC[role]) is not None}
    if not present:
        return None  # the role is not measured by this record set
    metrics: dict[str, dict] = {}
    for path in ROLE_METRICS[role]:
        values = {e: _metric(r, path) for e, r in present.items()}
        values = {e: v for e, v in values.items() if v is not None}
        if not values:
            continue
        best = max(values.values())
        engines = sorted(e for e, v in values.items() if v >= SATURATION_BAR)
        metrics[_fmt_path(path)] = {
            "values": values,
            "max": best,
            "bar": SATURATION_BAR,
            "saturated": best >= SATURATION_BAR,
            "saturated_engines": engines,
        }
    deciding = metrics.get(_fmt_path(DECIDING_METRIC[role]), {})
    return {
        "metrics": metrics,
        "deciding_metric": _fmt_path(DECIDING_METRIC[role]),
        "deciding_saturated": bool(deciding.get("saturated")),
        "any_saturated": any(m["saturated"] for m in metrics.values()),
    }


def _by_root_rows(record: dict) -> dict[str, dict]:
    return {r["root_id"]: r for r in record.get("raw", [])}


def gold_independence_summary(gold_threads: list[dict], records: dict[str, dict]) -> dict:
    """Per engine: the fraction of threads whose gold key facts are ALL covered
    by that engine's recorded summary text (evalkit.fact_covered, the same
    metric the S1 coverage score uses)."""
    engines: dict[str, float] = {}
    for engine, record in records.items():
        rows = _by_root_rows(record)
        gold_by_root = {t["root_message_id"]: t for t in gold_threads}
        total = matched = 0
        for root_id, g in gold_by_root.items():
            facts = g.get("summary_key_facts") or []
            row = rows.get(root_id)
            text = (row or {}).get("summary", {}).get("summary") or ""
            total += 1
            if facts and all(fact_covered(f, text) for f in facts):
                matched += 1
        engines[engine] = round(matched / total, 4) if total else 0.0
    return {
        "per_engine": engines,
        "max_fraction": max(engines.values()) if engines else 0.0,
        "limit": GOLD_INDEPENDENCE_LIMIT,
        "passes": bool(engines) and max(engines.values()) <= GOLD_INDEPENDENCE_LIMIT,
    }


def _action_item(action: dict) -> tuple[str, str | None, str]:
    """One action as a comparable ITEM: (kind, resolved deadline, the task text
    as a normalized token bag). The gold-independence disease is gold whose
    task STRINGS came from an engine's own output - the by-construction receipt
    (the templated split) matches on the full item. Comparing (kind, deadline)
    alone (evalkit's A06 comparison set) fires on honest gold whenever any
    engine resolves the same date and kind: measured on the fair split, the
    rules baseline's (kind, deadline) set equals hand-authored gold on 24/60
    threads while ZERO of its task strings equal gold's - a false positive
    that says nothing about gold provenance."""
    task = " ".join(sorted(re.findall(r"[a-z0-9%]+", str(action.get("task") or "").lower())))
    kind = action.get("kind")
    deadline = action.get("deadline")
    return (str(kind) if isinstance(kind, str) else "", deadline if isinstance(deadline, str) else None, task)


def _action_items(actions: list[dict]) -> set[tuple[str, str | None, str]]:
    return {_action_item(a) for a in (actions or [])}


def gold_independence_actions(gold_threads: list[dict], records: dict[str, dict]) -> dict:
    """Per engine: the fraction of gold-action threads whose predicted action
    ITEMS equal gold exactly (kind + resolved deadline + task text; no extras,
    none missing)."""
    engines: dict[str, float] = {}
    for engine, record in records.items():
        rows = _by_root_rows(record)
        gold_by_root = {t["root_message_id"]: t for t in gold_threads if t.get("actions")}
        total = matched = 0
        for root_id, g in gold_by_root.items():
            row = rows.get(root_id)
            predicted = (row or {}).get("actions", {}).get("actions") or []
            total += 1
            if _action_items(predicted) == _action_items(g["actions"]):
                matched += 1
        engines[engine] = round(matched / total, 4) if total else 0.0
    return {
        "per_engine": engines,
        "max_fraction": max(engines.values()) if engines else 0.0,
        "limit": GOLD_INDEPENDENCE_LIMIT,
        "passes": bool(engines) and max(engines.values()) <= GOLD_INDEPENDENCE_LIMIT,
    }


def gold_independence_draft(gold_threads: list[dict], records: dict[str, dict]) -> dict:
    """Per engine: the fraction of needs-reply threads whose gold reply points
    are ALL covered by that engine's recorded draft text."""
    engines: dict[str, float] = {}
    for engine, record in records.items():
        rows = _by_root_rows(record)
        gold_by_root = {t["root_message_id"]: t for t in gold_threads
                        if t.get("draft_reply_points")}
        total = matched = 0
        for root_id, g in gold_by_root.items():
            row = rows.get(root_id)
            text = (row or {}).get("draft") or ""
            total += 1
            if all(fact_covered(p, text) for p in g["draft_reply_points"]):
                matched += 1
        engines[engine] = round(matched / total, 4) if total else 0.0
    return {
        "per_engine": engines,
        "max_fraction": max(engines.values()) if engines else 0.0,
        "limit": GOLD_INDEPENDENCE_LIMIT,
        "passes": bool(engines) and max(engines.values()) <= GOLD_INDEPENDENCE_LIMIT,
    }


def gold_independence_flags(gold_threads: list[dict],
                            role_records: dict[str, dict[str, dict]]) -> dict:
    """role -> the independence verdict. role_records: role -> {engine: record}."""
    out: dict[str, dict] = {}
    if "summary" in role_records and role_records["summary"]:
        out["summary"] = gold_independence_summary(gold_threads, role_records["summary"])
    if "actions" in role_records and role_records["actions"]:
        out["actions"] = gold_independence_actions(gold_threads, role_records["actions"])
    if "draft" in role_records and role_records["draft"]:
        out["draft"] = gold_independence_draft(gold_threads, role_records["draft"])
    return out


def load_split(split: str) -> dict:
    """The committed records + gold for a split, keyed the way the gates read them.

    Returns {"gold_threads": [...], "role_records": {role: {engine: record}}}.
    The templated split reads the historical S0/S1/S2 records (engine bytes
    unchanged; those slices' published numbers); the fair split reads the I158
    records. Roles whose records are absent are simply not loaded.
    """
    if split not in SPLIT_PATHS:
        raise SystemExit(f"fair_gates: unknown split {split!r} (known: {sorted(SPLIT_PATHS)})")
    paths = SPLIT_PATHS[split]
    gold = json.loads(paths["gold"].read_text(encoding="utf-8"))
    role_records: dict[str, dict[str, dict]] = {}

    if split == "templated":
        role_files = {
            "triage": [("baseline", "triage_rules_full.json"),
                       ("slm", "triage_qwen3-4b-instruct.json")],
            "summary": [("baseline", "s1_baseline.json"),
                         ("slm", "s1_qwen3-4b-instruct.json")],
            "actions": [("baseline", "s1_baseline.json"),
                        ("slm", "s1_qwen3-4b-instruct.json")],
            "draft": [("baseline", "s2_baseline.json"),
                      ("slm", "s2_qwen3-4b-instruct.json")],
        }
    else:
        role_files = {
            "triage": [("baseline", "i158_triage_baseline.json"),
                       ("slm", "i158_triage_qwen3-4b-instruct.json")],
            "summary": [("baseline", "i158_s1_baseline.json"),
                        ("slm", "i158_s1_qwen3-4b-instruct.json")],
            "actions": [("baseline", "i158_s1_baseline.json"),
                        ("slm", "i158_s1_qwen3-4b-instruct.json")],
            "draft": [("baseline", "i158_s2_baseline.json"),
                      ("slm", "i158_s2_qwen3-4b-instruct.json")],
        }

    for role, names in role_files.items():
        found: dict[str, dict] = {}
        for engine, fname in names:
            p = paths[role] / fname
            if p.is_file():
                found[engine] = json.loads(p.read_text(encoding="utf-8"))
        if found:
            role_records[role] = found
    return {"gold_threads": gold["threads"], "role_records": role_records}


def check_split(split: str) -> dict:
    """The full gate verdict for one split: saturation alarms per (role, metric)
    + gold-independence per role + whether the split may decide defaults."""
    loaded = load_split(split)
    role_records = loaded["role_records"]
    saturation: dict[str, dict] = {}
    for role, records in role_records.items():
        flags = saturation_flags_for_role(role, records)
        if flags is not None:
            saturation[role] = flags
    independence = gold_independence_flags(loaded["gold_threads"], role_records)
    deciding_ok = bool(saturation) and all(not v["deciding_saturated"] for v in saturation.values())
    independence_ok = bool(independence) and all(v["passes"] for v in independence.values())
    return {
        "split": split,
        "roles_measured": sorted(role_records),
        "saturation": saturation,
        "gold_independence": independence,
        "deciding_metrics_clean": deciding_ok,
        "gold_independence_clean": independence_ok,
        "gates_pass": deciding_ok and independence_ok,
        "may_decide_defaults": deciding_ok and independence_ok,
    }


def _print_verdict(verdict: dict) -> None:
    print(f"fair_gates: split={verdict['split']} roles={verdict['roles_measured']}")
    for role, sat in sorted(verdict["saturation"].items()):
        for name, m in sorted(sat["metrics"].items()):
            flag = "SATURATED" if m["saturated"] else "ok"
            print(f"  saturation[{role}.{name}]: max={m['max']:.4f} "
                  f"bar={m['bar']} -> {flag} (engines: {m['saturated_engines']})")
        print(f"  deciding metric {role}.{sat['deciding_metric']}: "
              f"{'SATURATED - the bench cannot discriminate' if sat['deciding_saturated'] else 'clean'}")
    for role, gi in sorted(verdict["gold_independence"].items()):
        print(f"  gold_independence[{role}]: max={gi['max_fraction']:.4f} "
              f"limit={gi['limit']} -> {'FAIL' if not gi['passes'] else 'ok'} "
              f"(per engine: {gi['per_engine']})")
    print(f"fair_gates[{verdict['split']}]: gates_pass={verdict['gates_pass']} "
          f"(deciding_metrics_clean={verdict['deciding_metrics_clean']}, "
          f"gold_independence_clean={verdict['gold_independence_clean']})")


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", required=True, choices=sorted(SPLIT_PATHS),
                        help="which committed split to check")
    args = parser.parse_args(argv)
    verdict = check_split(args.split)
    _print_verdict(verdict)
    return 0 if verdict["gates_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
