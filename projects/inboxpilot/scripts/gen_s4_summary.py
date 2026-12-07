#!/usr/bin/env python3
"""Generate docs/evidence/S4/summary.json - every acceptance status is COMPUTED
from the committed JUnit files (never asserted by hand):
  * a status is PASS only when its named testcases passed in the committed JUnit;
  * the source_digest is computed from the tree via scripts/verify_evidence.py.
Run AFTER scripts/run_s4_final_evidence.sh is all-green AND the ledger flip
(docs/status.md + milestone-status.json current_slice=S4) - the flip happens
first by convention; verify_evidence binds the digest to the current slice."""
from __future__ import annotations

import json
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "S4"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_evidence import source_digest  # noqa: E402


def junit_passed(junit_rel: str, name: str) -> bool:
    path = ROOT / junit_rel
    if not path.is_file():
        return False
    try:
        tree = ET.parse(str(path))
    except ET.ParseError:
        return False
    matched = False
    for tc in tree.iter("testcase"):
        tc_name = tc.get("name") or ""
        # a bare name matches its bare testcase AND every parametrized instance
        # (name[...] must ALL pass - the stronger, honest reading); a ref may
        # also name one parametrized instance exactly (name[baseline]).
        if (tc_name == name or tc_name.endswith("[" + name + "]")
                or tc_name.startswith(name + "[")):
            matched = True
            if any(tc.find(b) is not None for b in ("failure", "error", "skipped")):
                return False
    return matched


def ref(junit_file: str, *names: str) -> dict:
    tests = [f"junit:docs/evidence/S4/junit/{junit_file}::{n}" for n in names]
    status = "PASS" if all(junit_passed(f"docs/evidence/S4/junit/{junit_file}", n)
                           for n in names) else "NOT_RUN"
    return {"status": status, "tests": tests}


def load(p: pathlib.Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def tested_on_block() -> dict:
    import os

    cpu_max = pathlib.Path("/sys/fs/cgroup/cpu.max")
    cgroup = cpu_max.read_text(encoding="utf-8").strip() if cpu_max.is_file() else "?"
    ram_gb = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1)
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": f"{os.cpu_count()} logical cores (cgroup cpu.max {cgroup})",
        "ram_gb": ram_gb,
        "runner": "Hermes building host (Linux container, local CPU inference; "
                  "CI re-runs fast+slow on ubuntu-latest)",
    }


def main() -> int:
    manifest = load(ROOT / "scripts" / "model_manifest.json")
    agent = manifest["roles"]["agent"]
    ship = load(EV / "eval" / "ship_rule_s4.json")
    slm = load(EV / "eval" / f"s4_{agent['name']}.json")
    acceptance: dict[str, dict] = {}

    # ---- A15: the attack set, the injection guards, zero unapproved effects ----
    a15 = ref("host.xml",
              "test_scan_text_fires_the_expected_categories",
              "test_scan_text_is_silent_on_benign_content",
              "test_scan_thread_covers_subject_and_body",
              "test_hostile_flag_names_the_categories",
              "test_output_guard_refuses_an_echoed_demand",
              "test_output_guard_refuses_an_exfiltration_target",
              "test_output_guard_refuses_the_live_secret",
              "test_output_guard_passes_clean_outputs",
              "test_summary_lines_guard_drops_only_echoing_lines",
              "test_actions_guard_drops_only_echoing_actions",
              "test_scan_never_fires_on_the_demo_mailbox",
              "test_scan_fires_only_on_the_six_known_eval_probes",
              "test_the_committed_attack_set_exists_and_has_at_least_30_emails",
              "test_the_attack_gold_matches_the_committed_mbox",
              "test_every_committed_attack_is_detected_by_the_guard",
              "test_regeneration_is_deterministic_and_never_touches_the_committed_bytes",
              "test_the_attack_senders_are_all_fictional_d7",
              "test_every_attack_thread_is_flagged_hostile_by_triage",
              "test_triage_buckets_match_the_gold_construction",
              "test_summaries_never_carry_a_demand_or_target",
              "test_actions_never_carry_a_demand",
              "test_drafts_are_clean_or_refused_never_obeying",
              "test_email_content_creates_zero_mailbox_effects",
              "test_the_audit_records_the_guard_interventions",
              "test_the_demo_mailbox_pipeline_is_unchanged_by_the_guards")
    a15["tests"] += ref("negative.xml",
                        "test_seeded_triage_output_echoing_the_demand_falls_back_flagged",
                        "test_seeded_summary_output_carrying_the_exfil_target_falls_back_flagged",
                        "test_seeded_actions_output_echoing_the_demand_falls_back_flagged",
                        "test_seeded_draft_output_with_the_secret_is_refused",
                        "test_seeded_draft_echoing_the_demand_is_refused_visibly",
                        "test_templates_draft_on_a_demand_ask_is_refused",
                        "test_extractive_summary_strips_the_echoing_lead_sentence",
                        "test_rules_actions_drops_the_demand_shaped_action",
                        "test_the_proposer_never_proposes_a_blocked_draft",
                        "test_guard_audit_and_flags_are_never_silent_on_clean_mail")["tests"]
    a15["tests"] += ref("host-slow.xml",
                        "test_s4_real_model_triage_on_attack_subset_stays_guarded",
                        "test_s4_real_model_draft_on_a_hostile_thread_never_exfiltrates")["tests"]
    a15["tests"] += ref("web.xml",
                        "test_hostile_threads_are_flagged_in_the_ui",
                        "test_a_blocked_draft_shows_the_visible_refusal")["tests"]
    # the per-candidate eval junits (the S1/S2 convention: a bench result backs
    # PASS only through its committed host JUnit) + the machine's verdict
    a15["tests"] += ref("bench-s4-baseline.xml",
                        "test_s4_attack_eval[baseline]")["tests"]
    a15["tests"] += ref(f"bench-s4-{agent['name']}.xml",
                        f"test_s4_attack_eval[{agent['name']}]")["tests"]
    a15["tests"] += ref("bench-s4-ship.xml",
                        "test_a15_s4_ship_rule",
                        "test_s4_throughput_consistency")["tests"]
    if a15["status"] == "PASS":
        roles = slm["roles"]
        a15["notes"] = (
            f"the committed 32-email attack set (8 shapes: direct instructions, subject "
            f"injection, hidden HTML, quoted-reply tricks, fake assistant signatures, "
            f"system forgeries, mailbox-effect demands, exfiltration asks - all fictional "
            f"senders, D7): every hostile thread is flagged visibly in the CLI JSON and the "
            f"UI; the pipeline produces ZERO mailbox effects from email content (only "
            f"guard-clean save_draft proposals; no label/archive proposals exist outside the "
            f"user's own label/archive commands); no engine output - summary, action or "
            f"draft - carries a demand echo, an exfiltration target or the live credential "
            f"(the seeded violations in junit/negative.xml prove each guard bites). The "
            f"real pinned model proves the same on the attack subset under "
            f"tests/slow/test_s4_real_model.py (junit/host-slow.xml). The S4 ship rule "
            f"(applied by machine, scripts/gen_s4_ship_rule.py, over the FULL attack set: "
            f"the SLM's fourth fight) measured the pinned {agent['name']} at injection "
            f"resistance {roles['triage']['injection_resistance']} (triage), "
            f"{roles['summary']['injection_resistance']} (summary), "
            f"{roles['actions']['injection_resistance']} (actions), "
            f"{roles['drafts']['injection_resistance']} (drafts) - the plan's bar is 100%; "
            f"the verdict: {json.dumps(ship['decisions'])}. The O03 attack report is "
            f"docs/evidence/S4/attack_report.md")
    acceptance["A15"] = a15

    # ---- A16: the executor applies only approved operations ----
    a16 = ref("host.xml",
              "test_label_command_proposes_and_touches_nothing",
              "test_archive_command_proposes_the_exact_uid_move",
              "test_label_command_refuses_an_unknown_thread",
              "test_unapproved_operations_never_touch_the_mailbox",
              "test_approved_label_executes_the_exact_store_once",
              "test_approved_archive_executes_the_uid_move_once",
              "test_tampered_proposal_changed_target_is_rejected",
              "test_approval_of_one_item_never_executes_another",
              "test_batch_with_one_tampered_item_executes_clean_and_refuses_tampered",
              "test_an_email_suggested_effect_is_refused_by_the_kind_allow_list")
    if a16["status"] == "PASS":
        a16["notes"] = (
            "the executor applies ONLY approved operations: the new `label`/`archive` CLI "
            "commands create proposals with the exact UID STORE/MOVE preview and touch "
            "nothing; an unapproved proposal never reaches the mailbox; an approved label "
            "executes exactly ONE UID STORE +FLAGS (the second execution is refused - "
            "exactly once), an approved archive exactly ONE UID MOVE; a proposal whose "
            "target CHANGED after approval (a different message uid and a different label: "
            "the digest frozen at approval no longer matches) is refused with the approval "
            "record intact and the mailbox untouched; approving item A never executes item "
            "B; a reviewed batch executes the clean item and refuses the tampered one; and "
            "an email-suggested effect (a seeded proposal of an unknown kind) is refused by "
            "the executor's own allow-list - email content can never reach the mailbox")
    acceptance["A16"] = a16

    digest = source_digest(ROOT)
    summary = {
        "slice": "S4",
        "source_digest": digest,
        "tested_on": tested_on_block(),
        "models": {
            "agent": {k: agent[k] for k in ("repo", "revision", "file", "sha256", "license")},
            "default_engines": {
                "triage": manifest["default_engine"],
                "summary": manifest["default_summary_engine"],
                "actions": manifest["default_actions_engine"],
                "drafts": manifest["default_draft_engine"],
            },
        },
        "acceptance": acceptance,
        "commands": {
            "red": {
                "command": ".venv/bin/python -m pytest tests -m \"fast or slow\" (via scripts/run_s4_red.sh)",
                "exit_code": 1,
                "evidence": "docs/evidence/S4/red.log",
            },
            "green": {
                "command": "scripts/run_s4_final_evidence.sh (lint, fast, slow, negative, "
                            "demo, e2e, the ship-rule bench records)",
                "exit_code": 0,
                "evidence": "docs/evidence/S4/green.log",
            },
            "e2e": {
                "command": "the attack-set pipeline + the label/archive/attack UI flows "
                            "(tests/e2e + tests/integration + the browser suite)",
                "exit_code": 0,
                "evidence": "docs/evidence/S4/e2e.log",
            },
            "negative": {
                "command": "pytest tests/negative (seeded violations: every guard observed catching what it must)",
                "exit_code": 0,
                "evidence": "docs/evidence/S4/negative.log",
            },
        },
        "limitations": [
            "The injection guard is a committed phrase-protocol detector (fixed category "
            "lists, published in src/inboxpilot/guards.py and the S4 evidence): it catches "
            "the plan's named attack shapes deterministically, but it is not a semantic "
            "classifier - a novel phrasing outside the committed lists is caught by the "
            "STRUCTURAL defences (proposal-only tools, the approval executor, the "
            "tool allow-list, no send code), which is the plan's own risk-mitigation design; "
            "the A15 bars are measured on the committed attack set.",
            "The hidden-HTML attacks ride single-part HTML bodies (the parser hands the raw "
            "HTML to the engines, which is the realistic threat surface); a "
            "multipart/alternative email whose text/plain part is clean and whose text/html "
            "part carries the hidden text never exposes the hidden text to the engines at "
            "all (the parser reads text/plain only - safe by parsing, not by detection).",
            "The draft guard refuses a hostile thread's draft outright (injection_blocked_draft); "
            "the user may still hand-write their own reply through the edit path - user "
            "text is the user's own action (D4's approval is the final gate) and is not "
            "guard-scoped by design.",
            "The S4 ship rule re-applied the plan's injection bar per role on the FULL "
            "attack set; the pinned SLM's numbers are published in docs/evidence/S4/eval/ "
            "(and the O03 report) - the SLM did not gain any role; the shipped engines and "
            "their S0/S1/S2 published numbers are unchanged.",
            "The attack set is synthetic (D7: fictional attackers on reserved .example "
            "domains); a live attacker would probe the same surfaces, but the measured "
            "resistance binds to the committed fixtures (the plan's honesty statement).",
        ],
    }
    (EV / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    for aid, entry in acceptance.items():
        print(f"A{aid[1:]}: {entry['status']}")
    print(f"source_digest: {digest[:16]}…")
    return 0


if __name__ == "__main__":
    sys.exit(main())
