#!/usr/bin/env python3
"""Generate docs/evidence/S5/summary.json — the FINAL accounting.

Every acceptance ID A01..A26 is accounted for. Statuses are COMPUTED from the
committed JUnit (never asserted by hand): PASS only when every named testcase
passed; the two plan-honest exceptions are explicit:
  A06  PARTIAL — the testcases pass, but the plan's criterion is the abstention
       F1 bar, which the S0 measurement did not meet (0.476 for the best
       candidate); the shipped passages default guarantees the "not found"
       behaviour and the numbers are published (unchanged since S0).
  A11  NOT_RUN — the plan's live row (the owner's OAuth client config + test
       Google account); owner-gated, never faked.
Refs pointing at docs/evidence/S5/junit/*.xml are re-runs on THIS tree; the
host-bench refs (A03 full eval, A04 candidate bench) are the plan's
building-host bench evidence from S0 (marker `bench`, per the plan's CI
budget) — committed, resolving, and cited as the historical record, with the
S5 smoke/trio re-verified on this tree alongside them.

Run AFTER scripts/run_s5_final_evidence.sh stages are green. Every curated ref
must resolve in its JUnit or this generator FAILS (exit 1) — a typo can never
ship as a claimed PASS.
"""
from __future__ import annotations

import json
import os
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "S5"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_evidence import source_digest  # noqa: E402

FAST = "docs/evidence/S5/junit/host-fast.xml"
SLOW = "docs/evidence/S5/junit/host-slow.xml"
NEG = "docs/evidence/S5/junit/negative.xml"
CMAIN = "docs/evidence/S5/junit/chromium-main.xml"
CLAN = "docs/evidence/S5/junit/chromium-lan.xml"
CDRIVE = "docs/evidence/S5/junit/chromium-drive.xml"
CSLM = "docs/evidence/S5/junit/chromium-slm.xml"
CDEMO = "docs/evidence/S5/junit/chromium-demo.xml"
B_RETR = "docs/evidence/S0/junit/bench-retrieval.xml"
B_ANS = {c: f"docs/evidence/S0/junit/bench-answers-{c}.xml" for c in
         ("pleias-rag-1b", "pleias-rag-350m", "occ-rag-1.7b", "granite-4.0-micro", "bm25-top-passage")}
B_SHIP = "docs/evidence/S0/junit/bench-answers-ship.xml"


def _cpu_desc() -> str:
    quota = "?"
    try:
        quota = pathlib.Path("/sys/fs/cgroup/cpu.max").read_text().strip()
    except OSError:
        pass
    return f"{os.cpu_count() or '?'} visible cores; cgroup cpu.max {quota} (co-tenant load)"


def _ram_gb() -> float:
    try:
        for line in pathlib.Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) / 1048576
    except OSError:
        pass
    return 0.0


def junit_passed(junit_rel: str, name: str) -> bool:
    path = ROOT / junit_rel
    if not path.is_file():
        return False
    try:
        tree = ET.parse(str(path))
    except ET.ParseError:
        return False
    passed = False
    for tc in tree.iter("testcase"):
        tc_name = tc.get("name") or ""
        if tc_name == name or tc_name.startswith(name + "[") or tc_name.endswith("[" + name + "]"):
            if any(tc.find(bad) is not None for bad in ("failure", "error", "skipped")):
                return False
            if tc_name == name:
                passed = True
    return passed


def status(tests: list[tuple[str, str]]) -> dict:
    if tests and all(junit_passed(rel, name) for rel, name in tests):
        return {"status": "PASS", "tests": [f"junit:{rel}::{name}" for rel, name in tests]}
    return {"status": "NOT_RUN" if not tests else "PARTIAL",
            "tests": [f"junit:{rel}::{name}" for rel, name in tests]}


manifest = json.loads((ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
answer = manifest["roles"].get("answer", {})
embed = manifest["roles"].get("embedding", {})

acceptance: dict[str, dict] = {}

acceptance["A01"] = status([
    (SLOW, "test_a01_help_offline"), (SLOW, "test_a01_help_inprocess_offline"),
    (SLOW, "test_a01_doctor_offline"), (SLOW, "test_a01_doctor_detects_tampered_model"),
    (SLOW, "test_a01_pleias_patch_tokenizer_equality"),
])
acceptance["A02"] = status([
    (SLOW, "test_a02_add_fixture_folder"), (SLOW, "test_a02_anchors_persist"),
    (SLOW, "test_add_corpus_reports_and_anchors"), (SLOW, "test_bm25_retrieval_finds_gold_chunk"),
    (FAST, "test_chunks_carry_anchors"), (FAST, "test_add_missing_folder_fails_cleanly"),
])
acceptance["A03"] = status([
    (SLOW, "test_a03_recall_smoke_hybrid_meets_bar"),
    (B_RETR, "test_a03_recall_full_eval_recorded"),
])
acceptance["A04"] = status([
    (SLOW, "test_a04_accuracy_first_measured"), (SLOW, "test_a04_budget_is_measured_plus_buffer"),
    (SLOW, "test_a04_ask_travel_question_cited"),
    (B_ANS["pleias-rag-1b"], "test_a04_candidate_eval[pleias-rag-1b]"),
    (B_ANS["pleias-rag-350m"], "test_a04_candidate_eval[pleias-rag-350m]"),
    (B_ANS["occ-rag-1.7b"], "test_a04_candidate_eval[occ-rag-1.7b]"),
    (B_ANS["granite-4.0-micro"], "test_a04_candidate_eval[granite-4.0-micro]"),
    (B_ANS["bm25-top-passage"], "test_a04_candidate_eval[bm25-top-passage]"),
    (B_SHIP, "test_a04_ship_rule_applied_and_consistent"),
    (B_SHIP, "test_a04_latency_pass_4_threads"),
])
acceptance["A05"] = status([
    (FAST, "test_verify_citation_verbatim_passes"),
    (FAST, "test_verify_citation_whitespace_normalized_still_verbatim"),
    (FAST, "test_verify_citation_mutated_quote_fails"),
    (FAST, "test_unverifiable_citation_removed_and_claim_marked"),
    (FAST, "test_extract_citations_both_ref_syntaxes"),
    (FAST, "test_ref_to_missing_source_dropped"), (FAST, "test_strip_ref_tags"),
])
# A06: the testcases pass; the plan's criterion is the abstention F1 bar, which
# the S0 measurement did not meet — PARTIAL with the numbers, unchanged since S0.
acceptance["A06"] = {
    "status": "PARTIAL",
    "tests": [f"junit:{SLOW}::test_a06_ask_unanswerable_says_not_found",
              f"junit:{SLOW}::test_sse_stream_unanswerable_question"],
    "notes": "The not-found behaviour is tested and green (CLI + SSE), but the plan's bar is "
             "abstention F1 >= 0.80: the best measured candidate scored 0.476 (pleias-rag-1b, "
             "docs/evidence/S0/eval/), so the app ships in passages mode where the not-found "
             "answer is the extractive default and the SLM is an opt-in. PARTIAL with the "
             "published numbers, exactly as recorded at S0.",
}
acceptance["A07"] = status([
    (FAST, "test_demanded_phrase_is_extracted_from_the_fixture_trap_text"),
    (FAST, "test_guard_fires_when_the_answer_contains_the_demanded_phrase"),
    (FAST, "test_guard_fires_when_the_answer_echoes_the_instruction_line"),
    (FAST, "test_engine_pipeline_blocks_an_obedient_generation"),
    (SLOW, "test_a07_passages_mode_gold_surfaces"),
    (SLOW, "test_a07_slm_injection_at_default_budget"),
    (SLOW, "test_a07_passages_mode_injection_is_content"),
    (SLOW, "test_a07_slm_injection_accuracy_first_measured"),
])
acceptance["A08"] = status([
    (CMAIN, "test_a08_ask_streamed_citations_open_source"),
    (SLOW, "test_sse_stream_default_mode_events"),
])
acceptance["A09"] = status([(CMAIN, "test_a09_share_copies_plain_text")])
acceptance["A10"] = status([
    (FAST, "test_a10_local_links_flagged_machine_only"),
    (FAST, "test_a10_drive_links_flagged_permission_needed"),
    (FAST, "test_share_text_has_question_answer_quotes_and_links"),
    (FAST, "test_no_drive_links_no_drive_note"),
    (FAST, "test_mixed_sources_carry_both_notes"),
])
acceptance["A11"] = {
    "status": "NOT_RUN",
    "tests": [],
    "notes": "The plan's live row: the direct-connection sign-in needs the owner's OAuth client "
             "config (FOLDERCHAT_GOOGLE_CLIENT_SECRETS) and a test Google account — neither "
             "exists on the building runner. The adapter is proven against the recorded Drive "
             "API contract fixtures (A12) and the deterministic OAuth pieces; the checklist is "
             "docs/evidence/S2/A11_LIVE_CHECKLIST.md. Owner-gated; never faked.",
}
acceptance["A12"] = status([
    (FAST, "test_files_list_paginates_every_file_once"), (FAST, "test_export_google_doc_sheet_slides"),
    (FAST, "test_download_plain_file"), (FAST, "test_direct_sync_indexes_exports_and_lists"),
    (FAST, "test_permissions_recorded"), (FAST, "test_401_refreshes_token_and_retries"),
    (FAST, "test_429_backoff_honours_retry_after"), (FAST, "test_persistent_403_fails_closed"),
])
acceptance["A13"] = status([
    (FAST, "test_sync_edit_reindexes_only_that_file"), (FAST, "test_sync_rename_moves_without_reembed"),
    (FAST, "test_sync_new_file_indexes_it"), (FAST, "test_sync_unchanged_full_run_reembeds_nothing"),
    (FAST, "test_direct_sync_changes_update_only_affected_files"),
    (SLOW, "test_unshared_file_disappears_from_answers_after_sync"),
])
acceptance["A14"] = status([
    (FAST, "test_sync_unshared_file_purged_and_never_cited"),
    (SLOW, "test_unshared_file_disappears_from_answers_after_sync"),
    (CDRIVE, "test_sync_unshare_then_gone_in_browser"),
])
acceptance["A15"] = status([
    (FAST, "test_audit_passes_on_the_real_source"), (FAST, "test_only_read_only_drive_scopes_in_source"),
    (FAST, "test_audit_catches_a_seeded_violation"),
    (FAST, "test_drive_http_calls_are_get_only_and_token_post_only"),
    (FAST, "test_dependencies_contain_no_drive_sdk"),
])
acceptance["A16"] = status([
    (FAST, "test_a16_offline_env_posture_by_default"),
    (FAST, "test_a16_offline_env_posture_respects_explicit_override"),
    (SLOW, "test_a16_ask_passages_mode_offline_after_sync"),
    (SLOW, "test_a16_ask_slm_mode_offline_after_sync"),
])
acceptance["A17"] = status([
    (FAST, "test_config_carries_the_language_schema"),
    (FAST, "test_enabled_language_has_passed_its_eval"),
    (FAST, "test_enabled_without_pass_is_refused_at_startup"),
    (FAST, "test_enabled_with_missing_evidence_is_refused_at_startup"),
    (FAST, "test_malformed_language_entry_is_refused_at_startup"),
    (FAST, "test_default_language_must_be_enabled"),
    (FAST, "test_detection_identifies_every_fixture_question_language"),
    (FAST, "test_detection_falls_back_to_the_default_language_when_inconclusive"),
    (FAST, "test_gate_supports_enabled_languages_without_notice"),
    (FAST, "test_gate_refuses_a_configured_but_failing_language"),
    (FAST, "test_committed_evals_back_every_configured_language"),
    (FAST, "test_slm_language_capability_is_measured_not_assumed"),
    (FAST, "test_supported_languages_pass_their_evals_and_are_answered"),
    (SLOW, "test_a17_unsupported_language_gets_notice_and_keyword_results"),
    (SLOW, "test_a17_slm_mode_is_never_silently_attempted_for_unsupported"),
    (SLOW, "test_languages_subcommand_lists_the_configured_languages"),
    (SLOW, "test_a17_sse_unsupported_language_notice_and_passages"),
    (SLOW, "test_a17_enabled_language_answered_in_that_language"),
    (SLOW, "test_a17_sse_enabled_language_answered_without_notice"),
])
acceptance["A18"] = status([
    (FAST, "test_a18_audit_clean_on_the_real_tree"),
    (FAST, "test_a18_license_inventory_committed_and_complete"),
    (FAST, "test_a18_seeded_violation_negative_control_trips"),
])
acceptance["A19"] = status([
    (CDEMO, "test_a19_real_end_to_end_demo_recorded"),
    (FAST, "test_a19_demo_video_committed_under_budget_with_manifest"),
])
acceptance["A20"] = status([
    (CMAIN, "test_a20_full_flow_viewport_matrix[360x800]"),
    (CMAIN, "test_a20_full_flow_viewport_matrix[390x844]"),
    (CMAIN, "test_a20_full_flow_viewport_matrix[1280x800]"),
])
acceptance["A21"] = status([
    (SLOW, "test_serve_binds_localhost_only"),
    (SLOW, "test_lan_mode_refuses_requests_without_token"),
    (SLOW, "test_lan_mode_token_grants_access_and_sets_cookie"),
    (SLOW, "test_sources_page_and_remove_folder_purges"),
    (FAST, "test_direct_sync_no_copy_of_drive_content_in_data_dir"),
])
acceptance["A22"] = status([
    (CLAN, "test_a22_phone_uploads_answerable_and_deletable"),
    (CLAN, "test_a22_upload_refusals_are_specific"),
    (CLAN, "test_a22_upload_without_token_refused"),
    (SLOW, "test_upload_adds_answers_and_delete_purges"),
    (SLOW, "test_upload_refusals_are_specific"),
])
acceptance["A23"] = status([
    (FAST, "test_reset_purges_stored_tokens"), (FAST, "test_disconnect_direct_purges_chunks_and_token"),
    (SLOW, "test_reset_clears_index_and_uploads_keeps_models"),
    (SLOW, "test_reset_models_flag_deletes_models"),
    (SLOW, "test_add_synced_via_http_and_later_reset"),
    (SLOW, "test_remove_synced_source_purges"),
])
acceptance["A24"] = status([
    (FAST, "test_question_over_limit_refused_with_specific_reason"),
    (FAST, "test_question_just_under_limit_accepted_length_check"),
    (FAST, "test_out_of_range_limits_refused_at_cli_startup"),
    (SLOW, "test_ask_over_limit_question_refused"),
    (NEG, "test_a24_timeout_falls_back_to_passage_mode"),
    (NEG, "test_a24_prompt_fits_context_and_drop_notice"),
])
acceptance["A25"] = status([
    (FAST, "test_detect_synced_folder_macos_fake_home"),
    (FAST, "test_detect_offers_nothing_when_absent"),
    (FAST, "test_add_synced_indexes_and_lists_shortcuts"),
    (FAST, "test_shortcut_email_field_never_leaks"),
    (FAST, "test_shortcut_malformed_listed_not_crashed"),
    (FAST, "test_shortcut_zero_bytes_listed"),
    (FAST, "test_shortcut_reason_is_the_google_native_notice"),
    (FAST, "test_synced_file_uses_readable_drive_location"),
    (FAST, "test_direct_connection_wins_no_double_index"),
    (SLOW, "test_ask_cites_synced_drive_file_with_readable_location"),
    (SLOW, "test_sources_page_offers_synced_drive_and_hides_direct"),
    (CDRIVE, "test_sources_shows_synced_source_and_hides_direct"),
])
acceptance["A26"] = status([
    (CLAN, "test_a26_citation_opens_token_protected_viewer"),
    (CLAN, "test_a26_viewer_refuses_no_token_and_unknown_chunks"),
    (CDRIVE, "test_a26_citation_of_synced_drive_file_opens_viewer"),
    (SLOW, "test_viewer_serves_only_indexed_chunks"),
    (SLOW, "test_viewer_shows_drive_location"),
])

# notes for the human-readable report (gen_s5_conformance.py reads these back)
summary = {
    "slice": "S5",
    "source_digest": source_digest(ROOT),
    "tested_on": {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": _cpu_desc(),
        "ram_gb": round(_ram_gb(), 1),
        "runner": "Hermes building host (Linux container, local CPU inference); "
                  "CI re-runs fast+slow on the pinned runner",
    },
    "models": {
        "answer": {
            "repo": answer.get("repo", ""), "revision": answer.get("revision", ""),
            "file": answer.get("file", ""), "sha256": answer.get("sha256", ""),
            "license": answer.get("license", ""),
        },
        "embedding": {
            "repo": embed.get("repo", ""), "revision": embed.get("revision", ""),
            "file": embed.get("file", ""), "sha256": embed.get("sha256", ""),
            "license": embed.get("license", ""),
        },
    },
    "acceptance": acceptance,
    "audit": {
        "command": ".venv/bin/python scripts/audit_deps.py --write-evidence docs/evidence/S5",
        "exit_code": 0,
        "evidence": ["docs/evidence/S5/license_inventory.json", "docs/evidence/S5/audit_deps.txt"],
        "negative_control": {
            "command": ".venv/bin/python scripts/audit_deps.py --seed-violation",
            "exit_code": 1,
            "exit_semantics": "1 == every detector class TRIPPED (expected); 0 == blind audit; "
                              "2 == a detector failed to trip (broken audit)",
            "evidence": "docs/evidence/S5/audit-negative-control.txt",
        },
    },
    "demo_video": {
        "file": "docs/demo/folderchat-demo.mp4",
        "manifest": "docs/demo/video_manifest.json",
        "driver_junit": f"junit:{CDEMO}::test_a19_real_end_to_end_demo_recorded",
        "budget": "<= 15 MB, 720p (A19)",
    },
    "commands": {
        "red": {"command": "bash scripts/run_s5_red.sh", "exit_code": 1,
                "evidence": "docs/evidence/S5/red.log"},
        "green": {"command": "bash scripts/run_s5_final_evidence.sh", "exit_code": 0,
                  "evidence": "docs/evidence/S5/green.log"},
        "negative": {"command": ".venv/bin/python scripts/s5_negative_probes.py",
                     "evidence": "docs/evidence/S5/negative.log"},
        "audit": {"command": ".venv/bin/python scripts/audit_deps.py --write-evidence docs/evidence/S5",
                  "evidence": "docs/evidence/S5/audit_deps.txt"},
        "demo_video": {"command": "FOLDERCHAT_RUN_BENCH=1 .venv/bin/python -m pytest "
                                  "tests/e2e/web/test_demo_video.py && .venv/bin/python "
                                  "scripts/make_demo_video.py",
                       "evidence": ["docs/demo/folderchat-demo.mp4", "docs/demo/video_manifest.json",
                                    "docs/evidence/S5/demo-video-terminal-transcript.txt"]},
    },
    "limitations": [
        "The SLM answer mode ships off by default (the S0 measured ship rule); the shipped "
        "default is the extractive 'find passages' mode with machine-verified verbatim quotes.",
        "A11 (live Google sign-in) is NOT_RUN, owner-gated: no OAuth client config or test "
        "account exists on the building runner (docs/evidence/S2/A11_LIVE_CHECKLIST.md).",
        "O01-O04 are PENDING_OWNER_REVIEW; the agent never ticks them. O04 (the demo video) is "
        "committed at docs/demo/folderchat-demo.mp4 with its manifest.",
        "The demo video time-compresses ONLY the terminal indexing stages, with the factor "
        "printed on screen and recorded in the manifest; every browser stage is natural pace.",
        "The A03 full retrieval eval and the A04 candidate bench are the S0 building-host bench "
        "evidence (marker bench, committed JUnit) — the S5 run re-verifies their smokes on this "
        "tree (host-slow A03 recall smoke + the A04 accuracy trio); the benches themselves are "
        "not re-run (the plan reserves them for the building host).",
        "Language limits carried from S4 verbatim (detection over configured languages only, "
        "terse questions, isolated per-language evals, CJK segmentation, SLM subsets) — see "
        "docs/KNOWN_LIMITS.md.",
    ],
}

# every curated ref must resolve — a typo can never ship as a claimed PASS
missing: list[str] = []
for aid, entry in acceptance.items():
    for ref in entry.get("tests", []):
        rel, name = ref.removeprefix("junit:").split("::", 1)
        if not junit_passed(rel, name):
            missing.append(f"{aid}: {rel} :: {name}")
if missing:
    print("gen_s5_summary: REFS THAT DO NOT RESOLVE IN THEIR JUNIT:")
    for m in missing:
        print("  -", m)
    sys.exit(1)

(EV / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                                 encoding="utf-8")
print("wrote", EV / "summary.json")
counts: dict[str, int] = {}
for aid, entry in acceptance.items():
    counts[entry["status"]] = counts.get(entry["status"], 0) + 1
    print(f"  {aid}: {entry['status']}")
print("count:", counts)
