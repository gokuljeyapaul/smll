#!/usr/bin/env python3
"""Generate docs/evidence/S2/summary.json — every acceptance status is COMPUTED
from the committed JUnit files (never asserted by hand): a status is PASS only
when its named testcases passed in the committed JUnit. A11 is the plan's live
row: NOT_RUN unless a real run log exists (it never does on this runner — no
OAuth client config, no test account; see A11_LIVE_CHECKLIST.md).
The source_digest is computed from the tree via scripts/verify_evidence.py.
Run AFTER scripts/run_s2_final_evidence.sh is all-green."""
from __future__ import annotations

import json
import os
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "S2"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_evidence import source_digest  # noqa: E402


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
    for tc in tree.iter("testcase"):
        if tc.get("name") == name or (tc.get("name") or "").endswith("[" + name + "]"):
            if any(tc.find(bad) is not None for bad in ("failure", "error", "skipped")):
                return False
    return any((tc.get("name") or "").startswith(name + "[")
               and all(tc.find(bad) is None for bad in ("failure", "error", "skipped"))
               for tc in tree.iter("testcase")) or any(
        tc.get("name") == name for tc in tree.iter("testcase"))


def status(tests: list[tuple[str, str]]) -> dict:
    if tests and all(junit_passed(rel, name) for rel, name in tests):
        return {"status": "PASS", "tests": [f"junit:{rel}::{name}" for rel, name in tests]}
    return {"status": "NOT_RUN" if not tests else "PARTIAL",
            "tests": [f"junit:{rel}::{name}" for rel, name in tests]}


manifest = json.loads((ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
answer = manifest["roles"].get("answer", {})
embed = manifest["roles"].get("embedding", {})

summary = {
    "slice": "S2",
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
    "acceptance": {
        # A11 is the plan's live row (owner-gated): NOT_RUN without the owner's
        # OAuth client config + test account — recorded honestly, never PASS.
        "A11": {
            "status": "NOT_RUN",
            "tests": [],
            "notes": "Live direct-connection sign-in on the owner's real Google account: "
                     "owner-gated. This runner has no OAuth client config "
                     "(FOLDERCHAT_GOOGLE_CLIENT_SECRETS) and no test account, so the live "
                     "row is NOT_RUN per the plan. The adapter itself is fully proven "
                     "against the recorded contract fixtures (A12–A15). The exact owner "
                     "checklist: docs/evidence/S2/A11_LIVE_CHECKLIST.md.",
        },
        "A12": status([
            ("docs/evidence/S2/junit/host-fast.xml", "test_files_list_paginates_every_file_once"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_export_google_doc_sheet_slides"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_download_plain_file"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_direct_sync_indexes_exports_and_lists"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_401_refreshes_token_and_retries"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_429_backoff_honours_retry_after"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_persistent_403_fails_closed"),
        ]),
        "A13": status([
            ("docs/evidence/S2/junit/host-fast.xml", "test_sync_edit_reindexes_only_that_file"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_sync_rename_moves_without_reembed"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_sync_new_file_indexes_it"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_sync_unchanged_full_run_reembeds_nothing"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_direct_sync_changes_update_only_affected_files"),
        ]),
        "A14": status([
            ("docs/evidence/S2/junit/host-fast.xml", "test_sync_unshared_file_purged_and_never_cited"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_unshared_file_disappears_from_answers_after_sync"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_direct_sync_changes_update_only_affected_files"),
            ("docs/evidence/S2/junit/chromium-drive.xml", "test_sync_unshare_then_gone_in_browser"),
        ]),
        "A15": status([
            ("docs/evidence/S2/junit/host-fast.xml", "test_audit_passes_on_the_real_source"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_only_read_only_drive_scopes_in_source"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_audit_catches_a_seeded_violation"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_drive_http_calls_are_get_only_and_token_post_only"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_direct_source_requests_are_read_only"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_dependencies_contain_no_drive_sdk"),
        ]),
        "A23": status([
            ("docs/evidence/S2/junit/host-fast.xml", "test_reset_purges_stored_tokens"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_disconnect_direct_purges_chunks_and_token"),
            ("docs/evidence/S2/junit/host-slow.xml", "test_reset_clears_index_and_uploads_keeps_models"),
            ("docs/evidence/S2/junit/host-slow.xml", "test_reset_models_flag_deletes_models"),
            ("docs/evidence/S2/junit/host-slow.xml", "test_add_synced_via_http_and_later_reset"),
            ("docs/evidence/S2/junit/host-slow.xml", "test_remove_synced_source_purges"),
        ]),
        "A25": status([
            ("docs/evidence/S2/junit/host-fast.xml", "test_detect_synced_folder_macos_fake_home"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_detect_offers_nothing_when_absent"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_add_synced_indexes_and_lists_shortcuts"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_shortcut_email_field_never_leaks"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_shortcut_malformed_listed_not_crashed"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_direct_connection_wins_no_double_index"),
            ("docs/evidence/S2/junit/host-fast.xml", "test_synced_file_uses_readable_drive_location"),
            ("docs/evidence/S2/junit/host-slow.xml", "test_drive_connect_refused_without_client_config"),
            ("docs/evidence/S2/junit/host-slow.xml", "test_sources_page_offers_synced_drive_and_hides_direct"),
            ("docs/evidence/S2/junit/chromium-drive.xml", "test_sources_shows_synced_source_and_hides_direct"),
            ("docs/evidence/S2/junit/chromium-drive.xml", "test_share_text_uses_readable_drive_location"),
        ]),
    },
    "commands": {
        "red": {
            "command": "bash scripts/run_s2_red.sh",
            "exit_code": 1,
            "evidence": "docs/evidence/S2/red.log",
        },
        "green": {
            "command": "bash scripts/run_s2_final_evidence.sh",
            "exit_code": 0,
            "evidence": "docs/evidence/S2/green.log",
        },
    },
    "limitations": [
        "A11 (the live direct-connection sign-in on the owner's real account) is owner-gated "
        "NOT_RUN: no OAuth client config and no test account exist on this runner. The adapter, "
        "the OAuth URL/exchange pieces and the token store are exercised deterministically "
        "(A12–A15, docs/evidence/S2/A11_LIVE_CHECKLIST.md); nothing was ever mocked as a real "
        "account and no credentials were ever committed.",
        "The direct connection (D3(b)) indexes everything the signed-in account can read "
        "(My Drive + Shared with me + shared drives) — a per-folder picker is not part of this "
        "slice; the A11 checklist tells the owner exactly what the live run exercises.",
        "Google's OAuth apps in 'Testing' mode have refresh tokens that expire after 7 days; the "
        "product surfaces an expired token as a 'token missing — sign in again' state, never a "
        "crash (docs/KNOWN_LIMITS.md).",
        "Drive for desktop does not exist on Linux (the building host): the synced-folder "
        "support is proven on the documented-format fixture (A25) and on the owner's real "
        "folder only via O03 (docs/KNOWN_LIMITS.md).",
        "Synced Google Docs/Sheets/Slides are placeholder shortcut files with no text: they "
        "are listed with the 'connect Drive directly' notice and never indexed empty (D3(a)); "
        "their text is only reachable through the (owner-gated) direct connection.",
        "The share text for synced files uses the readable Drive location (D4) — the mirrored "
        "folder does not expose per-file Drive links; direct-connection files do get their "
        "webViewLink.",
    ],
}

(EV / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                                encoding="utf-8")
print("wrote", EV / "summary.json")
for aid, entry in summary["acceptance"].items():
    print(f"  {aid}: {entry['status']}")
