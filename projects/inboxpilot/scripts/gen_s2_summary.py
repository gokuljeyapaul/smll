#!/usr/bin/env python3
"""Generate docs/evidence/S2/summary.json - every acceptance status is COMPUTED
from the committed JUnit files and eval JSONs (never asserted by hand):
  * a status is PASS only when its named testcases passed in the committed JUnit;
  * A08 additionally reads the measured S2 eval JSONs and the ship-rule verdict;
  * the source_digest is computed from the tree via scripts/verify_evidence.py.
Run AFTER scripts/run_s2_final_evidence.sh is all-green AND the ledger flip
(docs/status.md + milestone-status.json current_slice=S2) - the flip happens
first by convention; verify_evidence binds the digest to the current slice."""
from __future__ import annotations

import json
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "S2"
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
    for tc in tree.iter("testcase"):
        tc_name = tc.get("name") or ""
        if tc_name == name or tc_name.endswith("[" + name + "]"):
            if all(tc.find(b) is None for b in ("failure", "error", "skipped")):
                return True
    return False


def ref(junit_file: str, *names: str) -> dict:
    tests = [f"junit:docs/evidence/S2/junit/{junit_file}::{n}" for n in names]
    status = "PASS" if all(junit_passed(f"docs/evidence/S2/junit/{junit_file}", n) for n in names) \
        else "NOT_RUN"
    return {"status": status, "tests": tests}


def load(p: pathlib.Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _passed_ref(refstr: str) -> bool:
    rel, name = refstr.removeprefix("junit:").split("::", 1)
    return junit_passed(rel, name)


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
    eval_dir = EV / "eval"
    manifest = load(ROOT / "scripts" / "model_manifest.json")
    agent = manifest["roles"]["agent"]["name"]
    acceptance: dict[str, dict] = {}

    # ---- A08: the draft eval (coverage >= 0.80, faithfulness >= 0.95) ----
    a08 = ref("host.xml",
              "test_gold_carries_s2_draft_labels",
              "test_draft_reply_points_are_spans_of_the_last_message",
              "test_s2_labels_consume_no_rng_two_runs_byte_identical",
              "test_regen_matches_committed_gold_and_semantic_mbox",
              "test_templates_baseline_covers_gold_reply_points_and_is_faithful",
              "test_draft_engine_drafts_only_needs_reply_threads",
              "test_draft_engine_default_follows_the_manifest",
              "test_disabled_sender_language_drafts_english_with_a_notice",
              "test_s2_real_model_drafts_schema_valid_on_ci_subset")
    a08["tests"] += [
        "junit:docs/evidence/S2/junit/negative.xml::test_draft_invalid_output_falls_back_to_templates_flagged",
        "junit:docs/evidence/S2/junit/negative.xml::test_draft_missing_model_fails_closed_to_templates",
        "junit:docs/evidence/S2/junit/negative.xml::test_draft_schema_rejects_send_shaped_fields",
        "junit:docs/evidence/S2/junit/bench-s2-baseline.xml::test_s2_eval[baseline]",
        f"junit:docs/evidence/S2/junit/bench-s2-{agent}.xml::test_s2_eval[{agent}]",
        "junit:docs/evidence/S2/junit/bench-s2-ship.xml::test_a08_s2_ship_rule",
        "junit:docs/evidence/S2/junit/bench-s2-ship.xml::test_s2_throughput_consistency",
    ]
    a08["status"] = "PASS" if all(_passed_ref(r) for r in a08["tests"]) else "NOT_RUN"
    if (eval_dir / "ship_rule_s2.json").is_file():
        ship = load(eval_dir / "ship_rule_s2.json")
        base = load(eval_dir / "s2_baseline.json")
        slm = load(eval_dir / f"s2_{agent}.json")
        engine = ship["default_draft_engine"]
        rec = base if engine != "slm" else slm
        a08["notes"] = (
            f"shipped draft engine: {engine} (the S2 ship rule, applied by machine); measured "
            f"on the shipped triage path's needs-reply threads of the full eval600 fixture: "
            f"reply-point coverage {rec['draft']['reply_point_coverage']} "
            f"({rec['draft']['points_covered']}/{rec['draft']['points_total']} points), "
            f"faithfulness {rec['draft']['faithfulness']} "
            f"({rec['draft']['supported_sentences']}/{rec['draft']['total_sentences']} "
            f"sentences); the pinned SLM ({agent}) measured coverage "
            f"{slm['draft']['reply_point_coverage']} / faithfulness "
            f"{slm['draft']['faithfulness']} - {ship['decisions']['drafts']}. The owner's "
            f"blind pairwise preference vs the baseline templates is collected in O02 "
            f"(docs/evidence/S2/owner/ - never agent-ticked).")
    else:
        a08["notes"] = "S2 ship rule not yet recorded"
    acceptance["A08"] = a08

    # ---- A09: the no-send audit ----
    a09 = ref("host.xml",
              "test_audit_source_tree_is_send_free",
              "test_audit_catches_seeded_send_calls",
              "test_oauth_scopes_are_exactly_the_plan_d3_set",
              "test_gmail_config_scope_violation_is_caught",
              "test_the_cli_has_no_send_command_and_says_so")
    a09["tests"] += [
        "junit:docs/evidence/S2/junit/negative.xml::test_draft_schema_rejects_send_shaped_fields",
        "junit:docs/evidence/S2/junit/e2e.xml::test_serve_runs_the_approval_ui",
    ]
    a09["status"] = "PASS" if all(_passed_ref(r) for r in a09["tests"]) else "NOT_RUN"
    a09["notes"] = ("the audit (src/inboxpilot/audit.py) scans the product tree for SMTP "
                    "clients, send-shaped calls and SMTP port literals: zero findings; the "
                    "requested OAuth scopes are exactly D3's (config/gmail.yaml, the Gmail "
                    "path disabled while IMAP ships); every SEEDED send violation is caught "
                    "(smtplib import, sendmail/send_message, gmail messages().send(), "
                    "drafts().send(), generic .send(, port 587); a clean file stays clean); "
                    "the draft schema refuses send-hijacking fields; the CLI exposes no send "
                    "verb and the UI no send affordance")
    acceptance["A09"] = a09

    # ---- A10: the approval UI (web) ----
    a10 = {"status": "NOT_RUN", "tests": []}
    for jf, names in (
            ("host.xml", ["test_nothing_touches_the_mailbox_until_approved",
                          "test_dry_run_shows_the_exact_operation_and_connects_to_nothing",
                          "test_approval_gates_execution_and_it_executes_exactly_once",
                          "test_batch_approval_after_review",
                          "test_tampered_proposal_is_refused",
                          "test_label_and_archive_proposals_preview_and_fail_closed",
                          "test_proposals_are_idempotent_per_thread",
                          "test_executor_audits_every_outcome"]),
            ("e2e.xml", ["test_approvals_list_and_dry_run_show_exact_operations",
                         "test_approve_saves_to_drafts_on_the_fake_server",
                         "test_serve_runs_the_approval_ui"]),
            # the browser (web-platform) A10 refs: verify_evidence.py requires the
            # web-platform PASS references to name a 'web' path
            ("web.xml", ["test_a10_approve_draft_flow_touches_nothing_until_approved",
                         "test_a10_label_proposal_shows_exact_preview_and_gates"])):
        a10["tests"] += [f"junit:docs/evidence/S2/junit/{jf}::{n}" for n in names]
    a10["status"] = "PASS" if all(_passed_ref(r) for r in a10["tests"]) else "NOT_RUN"
    if a10["status"] == "PASS":
        a10["notes"] = ("Playwright (Chromium, phone 390x844) against the LOCAL fake IMAP "
                        "test server: the draft and a label proposal show their exact IMAP "
                        "preview; the fake server's command log proves NOTHING touched the "
                        "mailbox before approval; the approved draft executes exactly ONCE "
                        "(one APPEND, the second approval refused) and is found in the "
                        "Drafts folder via the real IMAP client; approving a label proposal "
                        "records the approval and touches nothing (its execution lands with "
                        "the S3/S4 mailbox executor, visible in the UI, never silent); there "
                        "is no send button anywhere")
    acceptance["A10"] = a10

    # ---- A11: APPEND to Drafts with threading headers ----
    a11 = ref("host.xml",
              "test_append_draft_lands_in_the_drafts_folder",
              "test_appended_draft_has_correct_threading_headers",
              "test_exchange_matches_the_committed_sanitized_contract",
              "test_imap_settings_from_env_fail_closed_without_config")
    a11["status"] = "PASS" if all(_passed_ref(r) for r in a11["tests"]) else "NOT_RUN"
    a11["notes"] = ("pytest integration against the LOCAL pure-Python IMAP test server "
                    "(tests/fake_imap.py, driven by the recorded sanitized contract in "
                    "fixtures/imap_contracts/): the approved draft is saved to the Drafts "
                    "folder via IMAP APPEND with the \\Draft flag and correct threading "
                    "headers (In-Reply-To = the parent Message-ID, References = the parent "
                    "chain + parent, Re: subject, its own Message-ID), read back through "
                    "the REAL stdlib imaplib client (SELECT/SEARCH/FETCH), and the client "
                    "exchange matches the committed sanitized contract exactly; no real "
                    "credentials anywhere (the synthetic contract pair only). The Gmail "
                    "drafts.create path stays unwired (D3 optional; IMAP is the default "
                    "path) and no OAuth scopes are requested")
    acceptance["A11"] = a11

    summary = {
        "slice": "S2",
        "source_digest": source_digest(ROOT),
        "tested_on": tested_on_block(),
        "models": {},
        "acceptance": acceptance,
        "commands": {
            "red": {"command": ".venv/bin/python -m pytest tests -m 'fast or slow' (via scripts/run_s2_red.sh)",
                    "exit_code": 1, "evidence": "docs/evidence/S2/red.log"},
            "green": {"command": "scripts/run_s2_final_evidence.sh (lint, fast, slow, negative, bench, demo, e2e)",
                      "exit_code": 0, "evidence": "docs/evidence/S2/green.log"},
            "e2e": {"command": "inboxpilot import fixtures/mailboxes/demo.mbox && inboxpilot triage && "
                               "inboxpilot draft && inboxpilot approvals && inboxpilot approve --all --dry-run "
                               "(+ the A11 integration suite and the A10 Playwright flow)",
                    "exit_code": 0, "evidence": "docs/evidence/S2/e2e.log"},
            "negative": {"command": "pytest tests/negative + seeded CLI refusals",
                         "exit_code": 0, "evidence": "docs/evidence/S2/negative.log"},
            "bench": {"command": "INBOXPILOT_RUN_BENCH=1 pytest tests/bench (templates + pinned SLM over the "
                                 "full fixture's needs-reply threads, sequential, 4 threads)",
                      "exit_code": 0, "evidence": "docs/evidence/S2/eval/"},
        },
        "limitations": [],
    }
    agent_entry = manifest["roles"]["agent"]
    summary["models"]["agent"] = {k: agent_entry.get(k) for k in
                                  ("repo", "revision", "file", "sha256", "license", "params", "quant")}
    summary["models"]["default_engines"] = {
        "triage": manifest.get("default_engine"),
        "summary": manifest.get("default_summary_engine"),
        "actions": manifest.get("default_actions_engine"),
        "drafts": manifest.get("default_draft_engine"),
    }
    lim_path = EV / "limitations.json"
    if lim_path.is_file():
        summary["limitations"] = load(lim_path).get("limitations", [])
    out = EV / "summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"gen_s2_summary: wrote {out}")
    for aid, entry in acceptance.items():
        print(f"  {aid}: {entry['status']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
