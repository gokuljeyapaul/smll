#!/usr/bin/env python3
"""Generate docs/evidence/S3/summary.json - every acceptance status is COMPUTED
from the committed JUnit files (never asserted by hand):
  * a status is PASS only when its named testcases passed in the committed JUnit;
  * A12 (the plan's live row) is NOT_RUN owner-gated: the status is written from
    the committed checklist + the deterministic ring of tests around it (its
    notes name the junit refs that prove the deterministic behaviours);
  * the source_digest is computed from the tree via scripts/verify_evidence.py.
Run AFTER scripts/run_s3_final_evidence.sh is all-green AND the ledger flip
(docs/status.md + milestone-status.json current_slice=S3) - the flip happens
first by convention; verify_evidence binds the digest to the current slice."""
from __future__ import annotations

import json
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "S3"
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
    tests = [f"junit:docs/evidence/S3/junit/{junit_file}::{n}" for n in names]
    status = "PASS" if all(junit_passed(f"docs/evidence/S3/junit/{junit_file}", n)
                           for n in names) else "NOT_RUN"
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
    manifest = load(ROOT / "scripts" / "model_manifest.json")
    acceptance: dict[str, dict] = {}

    # ---- A12: the live row (owner-gated, NOT_RUN; the deterministic ring around it) ----
    a12 = ref("host.xml",
              "test_connect_then_sync_then_incremental_sync_cli",
              "test_sync_uses_the_connected_settings_when_env_is_absent",
              "test_sync_cli_refuses_without_a_mailbox",
              "test_connect_refuses_an_unreachable_server_after_bounded_retries",
              "test_connect_refuses_without_a_usable_keyring_by_default",
              "test_sync_cli_reports_uidvalidity_resync_and_moves",
              "test_sync_cli_gmail_source_refuses_visibly_while_disabled",
              "test_the_sync_cli_never_prints_the_password",
              "test_password_roundtrips_through_the_keyring_backend",
              "test_headless_fail_backend_refuses_storing_visibly",
              "test_env_var_fallback_when_keyring_empty",
              "test_connect_stores_settings_but_never_the_password",
              "test_sync_report_and_audit_carry_no_secret")
    a12["status"] = "NOT_RUN"  # the live row: the OWNER runs it with a real test mailbox
    a12["notes"] = (
        "NOT_RUN owner-gated (the plan's live row): the building runner has no owner "
        "test mailbox and never touches a real credential (G3); the committed live "
        "checklist is docs/evidence/S3/A12_LIVE_CHECKLIST.md. The deterministic ring "
        "around the live row is green: `connect` (verified LIST + keyring/env "
        "credential homes, G3-clean) and the full `sync` CLI flow against the local "
        "fake IMAP test server (first sync, an incremental second sync that picks up "
        "exactly the new arrival, triaged as it arrives), the fail-closed refusals "
        "(no mailbox, unreachable server after bounded retries, headless keyring, "
        "disabled gmail source) and the credential-store unit contracts.")
    acceptance["A12"] = a12

    # ---- A13: IMAP + Gmail adapter contract fixtures ----
    a13 = ref("host.xml",
              "test_fake_server_speaks_the_s3_uid_contract",
              "test_sync_reads_use_body_peek_and_never_set_seen",
              "test_sync_paginates_uid_fetch_in_batches",
              "test_sync_exchange_matches_the_committed_sanitized_contract",
              "test_bounded_retries_recover_then_fail_closed",
              "test_sync_without_a_mailbox_fails_closed_visible",
              "test_gmail_messages_list_paginates_every_page_exactly_once",
              "test_gmail_history_gap_flags_a_full_resync_and_nothing_is_reprocessed",
              "test_gmail_token_refresh_recovers_from_an_expired_access_token",
              "test_gmail_429_backoff_honours_retry_after_then_fails_closed",
              "test_gmail_adapter_surface_is_read_only",
              "test_gmail_contract_fixtures_are_committed_and_sanitized",
              "test_sync_source_gmail_refuses_visibly_while_disabled",
              "test_gmail_get_message_parses_the_real_rfc822")
    a13["status"] = "PASS" if all(_passed_ref(r) for r in a13["tests"]) else "NOT_RUN"
    a13["tests"] += ["junit:docs/evidence/S3/junit/negative.xml::test_no_send_audit_still_clean_with_s3_adapters"]
    a13["status"] = "PASS" if (all(_passed_ref(r) for r in a13["tests"])) else "NOT_RUN"
    a13["notes"] = (
        "pytest contracts against the LOCAL fake servers with the recorded sanitized "
        "contract fixtures (fixtures/imap_contracts/ + fixtures/gmail_contracts/, "
        "synthetic only - G3): the IMAP adapter's first-sync exchange matches the "
        "committed sanitized contract exactly (STATUS/EXAMINE/UID SEARCH/paged UID "
        "FETCH BODY.PEEK/LOGOUT, no STORE anywhere on the read path); reads use "
        "BODY.PEEK and never set \\Seen (the control proves a non-PEEK BODY[] read "
        "does); UID FETCH pages in batches with every message fetched exactly once; "
        "a UIDVALIDITY change forces a full resync with zero duplicates; transient "
        "connection drops are retried a BOUNDED number of times with backoff and a "
        "dead server fails closed visibly; the Gmail read adapter passes its contract "
        "fixtures - pageToken pagination, the historyId-gap 410 (full-resync flag), "
        "token refresh on a stale token, 429 backoff honouring Retry-After that fails "
        "closed after bounded retries - and its surface is read-only (no send "
        "anywhere; the Gmail path stays disabled per D3 and sync --source gmail "
        "refuses visibly)")
    acceptance["A13"] = a13

    # ---- A14: incremental sync, exactly once ----
    a14 = ref("host.xml",
              "test_first_sync_imports_every_message_exactly_once",
              "test_second_sync_is_incremental_and_new_arrivals_are_triaged",
              "test_sync_processes_exactly_once_across_restart",
              "test_sync_detects_folder_moves_as_moves_not_new",
              "test_sync_detects_vanished_messages",
              "test_sync_detects_flag_edits_without_reprocessing",
              "test_uidvalidity_change_forces_full_resync_without_duplicates",
              "test_the_corpus_is_committed_and_sanitized")
    a14["tests"] += [
        "junit:docs/evidence/S3/junit/e2e.xml::test_sync_cli_reports_uidvalidity_resync_and_moves",
        "junit:docs/evidence/S3/junit/host.xml::test_approved_label_executes_the_exact_store_once",
        "junit:docs/evidence/S3/junit/host.xml::test_approved_archive_executes_uid_move_once",
    ]
    a14["status"] = "PASS" if all(_passed_ref(r) for r in a14["tests"]) else "NOT_RUN"
    a14["notes"] = (
        "pytest against the local fake IMAP test server (the real imaplib client): "
        "each message is processed exactly once - first sync imports everything, a "
        "second sync picks up exactly the new arrival (triaged in the same run), a "
        "restart re-syncs with zero refetches/reprocessing, a folder move is ONE move "
        "event with the source's honest vanish record (the message exists exactly "
        "once in the store, dedupe by Message-ID), an expunge is a vanished event "
        "(the local record survives, nothing reprocessed), a flag change is an edit "
        "event (content untouched), and a UIDVALIDITY change rebuilds the folder's "
        "UID map with zero duplicates; the approved label/archive EXECUTION (S2's "
        "deferred work) runs the exact UID STORE +FLAGS / UID MOVE exactly once "
        "through the executor")
    acceptance["A14"] = a14

    summary = {
        "slice": "S3",
        "source_digest": source_digest(ROOT),
        "tested_on": tested_on_block(),
        "models": {},
        "acceptance": acceptance,
        "commands": {
            "red": {"command": ".venv/bin/python -m pytest tests -m 'fast or slow' (via scripts/run_s3_red.sh)",
                    "exit_code": 1, "evidence": "docs/evidence/S3/red.log"},
            "green": {"command": "scripts/run_s3_final_evidence.sh (lint, fast, slow, negative, demo, e2e)",
                      "exit_code": 0, "evidence": "docs/evidence/S3/green.log"},
            "e2e": {"command": "inboxpilot connect && inboxpilot sync (x2: the incremental pass) via "
                              "tests/e2e/test_s3_cli.py against the local fake IMAP server, + the "
                              "S0-S2 regression demo + the A10 browser flows",
                    "exit_code": 0, "evidence": "docs/evidence/S3/e2e.log"},
            "negative": {"command": "pytest tests/negative + seeded CLI refusals (observed==expected)",
                         "exit_code": 0, "evidence": "docs/evidence/S3/negative.log"},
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
    print(f"gen_s3_summary: wrote {out}")
    for aid, entry in acceptance.items():
        print(f"  {aid}: {entry['status']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
