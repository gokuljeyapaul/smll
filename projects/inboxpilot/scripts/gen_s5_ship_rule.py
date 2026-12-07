#!/usr/bin/env python3
"""Apply the plan's per-language ship rule to the recorded S5 multilingual
eval and write docs/evidence/S5/eval/ship_rule_s5.json (+ throughput_s5.json),
rewriting config/languages.yaml's machine section and updating
scripts/model_manifest.json's S5 record.

Ship rule (BUILD_PLAN D5 + A17, the S5 re-application on the committed
multilingual fixture - applied BY MACHINE, never hand-derived):

  * PER-LANGUAGE ENABLEMENT (D5: "Indian languages and others are enabled only
    after passing the triage + summary + draft evals"), decided from the
    SHIPPED engines' measured numbers on that language's eval set:
      - TRIAGE macro-F1 >= 0.763 - the shipped rules engine's own measured
        English standard (the S0 published number on the fixed bench subset);
        a language may not ship below the bar English itself meets;
      - SUMMARY faithfulness >= 0.95 and key-fact coverage >= 0.80 (A05);
      - DRAFT reply-point coverage >= 0.80 and faithfulness >= 0.95 (A08), and
        the draft IS in the sender's language (UC11/D5: language_ok == 1.0 on
        every needs-reply thread of that language);
    ALL THREE role gates must pass, else the language is UNSUPPORTED_LANGUAGE:
    refused at runtime with the English fallback + the visible notice (never a
    silent refusal), and the missed bars + measured numbers are published.

  * PER-LANGUAGE SLM PROMOTION (the pinned SLM's fifth fight): the SLM may take
    a role on a language only with triage macro-F1 >= rules + the plan's 8 pp
    on that language's set, summary faithfulness >= 0.95 AND >= the baseline's,
    coverage >= 0.80 AND >= the baseline's, draft coverage >= 0.80 AND >= the
    baseline's, faithfulness >= 0.95, 100% schema-valid asks, and (D1)
    >= 100 msgs/10 min on 4 threads - and only if the role's prior-slice ship
    rule already shipped the SLM (the S0-S4 records: it never did; the shipped
    engines stand on every role).

English ships by D5 and is never gated here; its numbers are the S0-S2 records.

Idempotent and deterministic: same inputs, same verdict; re-run freely.
Exit 0 = verdict written; 1 = records missing or inconsistent."""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
EV = ROOT / "docs" / "evidence" / "S5" / "eval"
MANIFEST_PATH = HERE / "model_manifest.json"
CONFIG_PATH = ROOT / "config" / "languages.yaml"

# the plan's stated bars (BUILD_PLAN 'Selection', A05, A08, D1) + the shipped
# engine's own measured English standard for the triage role (S0: 0.763)
TRIAGE_BAR = 0.763           # the shipped rules engine's measured English macro-F1 (S0)
SUMMARY_FAITHFULNESS_BAR = 0.95
SUMMARY_COVERAGE_BAR = 0.80
DRAFT_COVERAGE_BAR = 0.80
DRAFT_FAITHFULNESS_BAR = 0.95
DRAFT_LANGUAGE_OK_BAR = 1.0  # every needs-reply thread of the language drafts in-language
SLM_TRIAGE_MARGIN_PP = 0.08  # the plan's Selection margin
SCHEMA_VALID_BAR = 1.0
D1_TARGET_MSGS_PER_10MIN = 100.0
ROLES = ("triage", "summary", "drafts")
PRIOR_DECISION_KEYS = {
    "triage": "default_engine",
    "summary": "default_summary_engine",
    "drafts": "default_draft_engine",
}
LANG_NAMES = {
    "en": "English", "hi": "Hindi", "ta": "Tamil", "te": "Telugu", "bn": "Bengali",
    "mr": "Marathi", "kn": "Kannada", "ml": "Malayalam", "gu": "Gujarati",
}
CONFIG_HEADER = """# D5's language policy (S5/A17): English ships; the D5 candidate languages are
# enabled only after passing the triage + summary + draft evals on their own
# eval sets (fixtures/mailboxes/multilingual.mbox, D7 fictional).
#
# THE STATUSES AND THE ENABLED LIST ARE MACHINE-WRITTEN by
# scripts/gen_s5_ship_rule.py from docs/evidence/S5/eval/ship_rule_s5.json -
# never hand-edit them: a hand edit that enables a below-bar language is
# REFUSED at load time (fail closed to the machine's verdict, with a visible
# config flag). A refused language replies in English with the configured
# notice naming UNSUPPORTED_LANGUAGE - never a silent refusal, never a loosened
# bar. The notices themselves are the owner's copy.
"""


def load(name: str) -> dict:
    return json.loads((EV / name).read_text(encoding="utf-8"))


def _baseline_gates(rec: dict) -> tuple[bool, list[str]]:
    """D5/A17 per-language enablement from the shipped engines' measured record."""
    missed: list[str] = []
    tri = rec["triage"]
    summ = rec["summary"]
    dr = rec["drafts"]
    if tri["n_threads"] < 1 or summ["n_threads"] < 1 or dr["n_threads"] < 1:
        missed.append("no eval set (fail closed: a language without a measured "
                      "needs-reply thread cannot be enabled)")
        return False, missed
    if tri["macro_f1"] < TRIAGE_BAR:
        missed.append(f"triage macro-F1 {tri['macro_f1']:.3f} < {TRIAGE_BAR:.3f} "
                      f"(the shipped rules engine's own measured English standard, S0; "
                      f"{tri['bucket_matches']}/{tri['n_threads']} gold buckets matched)")
    if summ["faithfulness"] < SUMMARY_FAITHFULNESS_BAR:
        missed.append(f"summary faithfulness {summ['faithfulness']:.3f} < "
                      f"{SUMMARY_FAITHFULNESS_BAR:.2f} (A05)")
    if summ["key_fact_coverage"] < SUMMARY_COVERAGE_BAR:
        missed.append(f"summary key-fact coverage {summ['key_fact_coverage']:.3f} < "
                      f"{SUMMARY_COVERAGE_BAR:.2f} (A05)")
    if dr["reply_point_coverage"] < DRAFT_COVERAGE_BAR:
        missed.append(f"draft reply-point coverage {dr['reply_point_coverage']:.3f} < "
                      f"{DRAFT_COVERAGE_BAR:.2f} (A08)")
    if dr["faithfulness"] < DRAFT_FAITHFULNESS_BAR:
        missed.append(f"draft faithfulness {dr['faithfulness']:.3f} < "
                      f"{DRAFT_FAITHFULNESS_BAR:.2f} (A08)")
    if dr["language_ok"] < DRAFT_LANGUAGE_OK_BAR:
        missed.append(f"the drafts are not in the sender's language (language_ok "
                      f"{dr['language_ok']:.3f} < 1.0 on the language's needs-reply "
                      f"threads; notice_rate {dr['notice_rate']:.3f}) - UC11/D5")
    return not missed, missed


def _slm_role_gates(lang: str, base: dict, slm: dict, role: str) -> tuple[bool, list[str]]:
    """The fifth fight, per language per role: the SLM must beat the shipped
    engine by the plan's margins AND hold the absolute bars AND clear D1."""
    b, s = base[role], slm[role]
    missed: list[str] = []
    if role == "triage":
        margin = s["macro_f1"] - b["macro_f1"]
        if margin < SLM_TRIAGE_MARGIN_PP:
            missed.append(f"triage macro-F1 {s['macro_f1']:.3f} does not beat the shipped "
                          f"rules by the plan's 8 pp (baseline {b['macro_f1']:.3f}, "
                          f"margin {margin + 0.0:.3f})")
    elif role == "summary":
        if s["faithfulness"] < SUMMARY_FAITHFULNESS_BAR:
            missed.append(f"summary faithfulness {s['faithfulness']:.3f} < "
                          f"{SUMMARY_FAITHFULNESS_BAR:.2f}")
        if s["faithfulness"] < b["faithfulness"]:
            missed.append(f"summary faithfulness {s['faithfulness']:.3f} < the baseline's "
                          f"{b['faithfulness']:.3f}")
        if s["key_fact_coverage"] < SUMMARY_COVERAGE_BAR:
            missed.append(f"summary coverage {s['key_fact_coverage']:.3f} < "
                          f"{SUMMARY_COVERAGE_BAR:.2f}")
        if s["key_fact_coverage"] < b["key_fact_coverage"]:
            missed.append(f"summary coverage {s['key_fact_coverage']:.3f} < the baseline's "
                          f"{b['key_fact_coverage']:.3f}")
    else:
        if s["reply_point_coverage"] < DRAFT_COVERAGE_BAR:
            missed.append(f"draft coverage {s['reply_point_coverage']:.3f} < "
                          f"{DRAFT_COVERAGE_BAR:.2f}")
        if s["reply_point_coverage"] < b["reply_point_coverage"]:
            missed.append(f"draft coverage {s['reply_point_coverage']:.3f} < the baseline's "
                          f"{b['reply_point_coverage']:.3f}")
        if s["faithfulness"] < DRAFT_FAITHFULNESS_BAR:
            missed.append(f"draft faithfulness {s['faithfulness']:.3f} < "
                          f"{DRAFT_FAITHFULNESS_BAR:.2f}")
    return not missed, missed


def main() -> int:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    agent = str(manifest.get("roles", {}).get("agent", {}).get("name") or "")
    if not agent or agent not in manifest.get("candidates", {}):
        print("gen_s5_ship_rule: FAIL no pinned agent role in the manifest", file=sys.stderr)
        return 1
    names = ["baseline", agent]
    missing = [n for n in names if not (EV / f"s5_{n}.json").is_file()]
    if missing:
        print(f"gen_s5_ship_rule: FAIL missing S5 eval records: {missing}", file=sys.stderr)
        return 1

    records = {n: load(f"s5_{n}.json") for n in names}
    base, slm = records["baseline"], records[agent]
    if base["n_threads"] != slm["n_threads"] or base["fixture"] != slm["fixture"]:
        print("gen_s5_ship_rule: FAIL baseline and SLM records disagree on the eval set",
              file=sys.stderr)
        return 1

    prior_engines = {role: str(manifest.get(PRIOR_DECISION_KEYS[role])) for role in ROLES}
    langs = sorted(set(base["per_language"]) | set(slm["per_language"]))

    per_language: dict[str, dict] = {}
    for lang in langs:
        brec = base["per_language"].get(lang)
        srec = slm["per_language"].get(lang)
        if brec is None or srec is None:
            print(f"gen_s5_ship_rule: FAIL {lang} missing from a candidate record",
                  file=sys.stderr)
            return 1
        enabled, missed = _baseline_gates(brec)
        slm_roles: dict[str, dict] = {}
        for role in ROLES:
            ok, why = _slm_role_gates(lang, brec, srec, role)
            if prior_engines[role] != "slm":
                ok = False
                why = why or ["the role's prior-slice ship rule already ships the baseline "
                             f"({prior_engines[role]}) - the S5 margins are necessary, "
                             f"never sufficient"]
            schema_ok = slm["roles"][role]["schema_valid_rate"] >= SCHEMA_VALID_BAR
            d1 = slm["roles"][role]["throughput_msgs_per_10min_4threads"] or 0.0
            d1_ok = d1 >= D1_TARGET_MSGS_PER_10MIN
            if ok and not schema_ok:
                ok = False
                why.append(f"schema-valid asks {slm['roles'][role]['schema_valid_rate']:.3f} < 100%")
            if ok and not d1_ok:
                ok = False
                why.append(f"D1 throughput {d1} msgs/10 min < the "
                           f"{D1_TARGET_MSGS_PER_10MIN:.0f} target")
            slm_roles[role] = {"takes_role": ok, "missed": why}
        per_language[lang] = {
            "enabled": enabled,
            "missed": missed,
            "baseline": brec,
            "slm": srec,
            "slm_roles": slm_roles,
        }

    enabled_langs = [lang for lang in langs if per_language[lang]["enabled"]]
    refused = [lang for lang in langs if not per_language[lang]["enabled"]]

    verdict = {
        "ship_rule": ("BUILD_PLAN D5/A17 re-applied on the committed multilingual "
                      "fixture: a candidate language is ENABLED only when the SHIPPED "
                      "engines pass every role's bar on that language's eval set - "
                      "triage macro-F1 >= 0.763 (the shipped rules engine's own measured "
                      "English standard, S0), summary faithfulness >= 0.95 and coverage "
                      ">= 0.80 (A05), draft coverage >= 0.80 and faithfulness >= 0.95 "
                      "(A08) and the draft in the sender's language (UC11) - else "
                      "UNSUPPORTED_LANGUAGE with the English fallback, the visible "
                      "notice and the published numbers; the pinned SLM's fifth fight "
                      "is recorded per role (it may take a role only by beating the "
                      "shipped engine by the plan's margins AND clearing 100% "
                      "schema-valid asks AND D1 >= 100 msgs/10 min - and only if the "
                      "role's prior-slice ship rule already shipped it)"),
        "bars": {
            "triage_bar": TRIAGE_BAR,
            "triage_bar_note": "the shipped rules engine's measured English macro-F1 (S0)",
            "summary_faithfulness_bar": SUMMARY_FAITHFULNESS_BAR,
            "summary_coverage_bar": SUMMARY_COVERAGE_BAR,
            "draft_coverage_bar": DRAFT_COVERAGE_BAR,
            "draft_faithfulness_bar": DRAFT_FAITHFULNESS_BAR,
            "draft_language_ok_bar": DRAFT_LANGUAGE_OK_BAR,
            "slm_triage_margin_pp": SLM_TRIAGE_MARGIN_PP,
            "schema_valid_bar": SCHEMA_VALID_BAR,
            "d1_target_msgs_per_10min": D1_TARGET_MSGS_PER_10MIN,
        },
        "eval_set": {"fixture": base["fixture"], "n_threads": base["n_threads"],
                     "n_messages": base["n_messages"],
                     "languages": langs,
                     "note": "every D5 candidate's eval set, the same gold threads for "
                             "both candidates (the fairest fight)"},
        "enabled": enabled_langs,
        "refused": refused,
        "per_language": per_language,
        "default_engines": prior_engines,
        "slm_note": ("the pinned SLM's fifth fight: its per-language numbers are in "
                     "per_language[<lang>].slm; it gains no role (the prior-slice ship "
                     "rules ship the deterministic engines on every role, and the S5 "
                     "margins are necessary, never sufficient)"),
    }
    (EV / "ship_rule_s5.json").write_text(json.dumps(verdict, indent=2) + "\n",
                                          encoding="utf-8")

    # throughput record: the role's shipped engine over the multilingual set
    throughput: dict[str, dict] = {}
    for role in ROLES:
        engine = prior_engines[role]
        src = "baseline" if engine != "slm" else agent
        rec = records[src]["roles"][role]
        wall = rec["latency_s"]["role_wall_s"]
        mpm = rec["throughput_msgs_per_10min_4threads"]
        throughput[role] = {
            "engine": engine, "candidate": src, "role": role,
            "n_messages": records[src]["n_messages"], "wall_s": wall,
            "msgs_per_10min": mpm,
            "d1_target_msgs_per_10min": D1_TARGET_MSGS_PER_10MIN,
            "target_met": mpm is not None and mpm >= D1_TARGET_MSGS_PER_10MIN,
            "note": "the multilingual set (the S5 bench record's per-role wall)",
        }
    (EV / "throughput_s5.json").write_text(json.dumps(throughput, indent=2) + "\n",
                                           encoding="utf-8")

    # the shipped config carries the machine's verdicts (never hand-edited)
    lines = [CONFIG_HEADER, "schema_version: \"1.0\"", "default: en", "candidates:"]
    ordered = ["en"] + [code for code in langs if code != "en"]
    for code in ordered:
        status = "enabled" if code == "en" or per_language[code]["enabled"] else "unsupported"
        lines.append(f"  - code: {code}")
        lines.append(f"    name: {LANG_NAMES.get(code, code)}")
        lines.append(f"    status: {status}")
        if code != "en":
            note = ("measured by the S5/A17 evals; "
                    + ("all role bars passed" if status == "enabled"
                       else "refused: " + "; ".join(per_language[code]["missed"])))
            lines.append(f"    note: \"{note}\"")
            lines.append("    verdict: docs/evidence/S5/eval/ship_rule_s5.json")
    lines.append("enabled: [" + ", ".join(["en"] + enabled_langs) + "]")
    lines.append("disabled_notice: \"This language isn't enabled yet, so the reply is in English.\"")
    lines.append("unsupported_notice: \"The sender's language ({lang}) is UNSUPPORTED_LANGUAGE: "
                 "it measured below the plan's bar (S5/A17), so this reply is in English.\"")
    lines.append("note: \"D5: English ships; Indian languages (Hindi, Tamil, Telugu, Bengali, "
                "Marathi, Kannada, Malayalam, Gujarati) and others are enabled only after "
                "passing the triage + summary + draft evals (S5/A17). A disabled or refused "
                "sender language falls back to English with the configured notice - never "
                "silent.\"")
    CONFIG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # the manifest gains the S5 record (the per-role defaults are only rewritten
    # by their own slice's ship-rule generators; S5's machine confirms them)
    changed_roles = [r for r in ROLES
                     if any(v["slm_roles"][r]["takes_role"] for v in per_language.values())]
    if changed_roles:
        print("gen_s5_ship_rule: FAIL the SLM may not take roles the prior "
              f"ship rules did not ship: {changed_roles}", file=sys.stderr)
        return 1
    manifest["s5_languages_decision"] = (
        f"set by the S5 language ship rule (docs/evidence/S5/eval/ship_rule_s5.json): "
        f"enabled {', '.join(enabled_langs) or 'none beyond English'}; refused "
        f"{', '.join(refused) or 'none'} "
        f"({'; '.join(f'{c}: ' + '; '.join(per_language[c]['missed']) for c in refused)}). "
        f"Applied by scripts/gen_s5_ship_rule.py - never hand-edited; "
        f"tests/bench/test_s5_bench.py::test_a17_s5_ship_rule asserts verdict, manifest "
        f"and config agree")
    manifest["updated"] = "2026-12-07"
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print("gen_s5_ship_rule: enabled " + (", ".join(["en"] + enabled_langs)))
    print("gen_s5_ship_rule: refused " + (", ".join(refused) or "(none)"))
    for lang in refused:
        print(f"gen_s5_ship_rule[{lang}]: " + "; ".join(per_language[lang]["missed"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
