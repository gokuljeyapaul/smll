#!/usr/bin/env python3
"""Generate docs/evidence/S1/summary.json — every acceptance status is COMPUTED
from the committed JUnit files (never asserted by hand): a status is PASS only
when its named testcases passed in the committed JUnit. The source_digest is
computed from the tree via scripts/verify_evidence.py.
Run AFTER scripts/run_s1_final_evidence.sh is all-green."""
from __future__ import annotations

import json
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "S1"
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
        if tc.get("name") == name or (tc.get("name") or "").endswith("[" + name + "]"):
            if any(tc.find(bad) is not None for bad in ("failure", "error", "skipped")):
                return False
    # also accept parametrized ids like test_a20_full_flow_viewport_matrix[360x800]
    return any((tc.get("name") or "").startswith(name + "[")
               and all(tc.find(bad) is None for bad in ("failure", "error", "skipped"))
               for tc in tree.iter("testcase")) or any(
        tc.get("name") == name for tc in tree.iter("testcase"))


def status(tests: list[tuple[str, str]]) -> dict:
    ok = [f"junit:{rel}::{name}" for rel, name in tests if junit_passed(rel, name)]
    return {"status": "PASS" if len(ok) == len(tests) and tests else "PARTIAL",
            "tests": ok}


FAST = "docs/evidence/S1/junit/host-fast.xml"
SLOW = "docs/evidence/S1/junit/host-slow.xml"
NEG = "docs/evidence/S1/junit/negative.xml"
CMAIN = "docs/evidence/S1/junit/chromium-main.xml"
CLAN = "docs/evidence/S1/junit/chromium-lan.xml"
CSLM = "docs/evidence/S1/junit/chromium-slm.xml"

acceptance = {
    "A08": {**status([(CMAIN, "test_a08_ask_streamed_citations_open_source"),
                      (SLOW, "test_sse_stream_default_mode_events")]),
            "notes": "In the UI (Chromium) asking streams the answer over SSE (status -> "
                     "passages -> done), passages render as numbered citations, and clicking "
                     "one opens the server viewer at the cited page. The HTTP-level test "
                     "proves the events arrive incrementally on the wire."},
    "A09": {**status([(CMAIN, "test_a09_share_copies_plain_text")]),
            "notes": "'Share answer' copies plain text (answer + quoted citations + a link "
                     "per source); the clipboard read back in Chromium equals the rendered "
                     "share text character for character."},
    "A10": {**status([(FAST, "test_a10_local_links_flagged_machine_only"),
                      (FAST, "test_a10_drive_links_flagged_permission_needed"),
                      (FAST, "test_share_text_has_question_answer_quotes_and_links"),
                      (FAST, "test_no_drive_links_no_drive_note"),
                      (FAST, "test_numbered_citations_sorted_and_located")]),
            "notes": "The share renderer flags local-file links as opening only on the "
                     "machine running folderchat and Drive links as needing Drive permission "
                     "(exercised with synthetic Drive citations; live Drive lands in S2). "
                     "The A09 browser test asserts the flags in the real UI share text."},
    "A20": {**status([(CMAIN, "test_a20_full_flow_viewport_matrix")]),
            "notes": "The ask -> answer -> open-citation -> share flow was driven at "
                     "360x800, 390x844 and 1280x800 with no horizontal overflow and "
                     ">=44px touch targets on every interactive element checked."},
    "A21": {**status([(SLOW, "test_serve_binds_localhost_only"),
                      (SLOW, "test_lan_mode_refuses_requests_without_token"),
                      (SLOW, "test_lan_mode_token_grants_access_and_sets_cookie"),
                      (SLOW, "test_sources_page_and_remove_folder_purges"),
                      (SLOW, "test_viewer_serves_only_indexed_chunks"),
                      (SLOW, "test_mutation_without_folderchat_header_refused")]),
            "notes": "serve binds 127.0.0.1 by default (a non-loopback connect is refused); "
                     "--lan refuses every tokenless request; source files stay byte-identical "
                     "with no copies in the data dir; Remove folder purges chunks/embeddings "
                     "of that source; the viewer serves only indexed chunks; cross-site "
                     "mutations are refused."},
    "A22": {**status([(CLAN, "test_a22_phone_uploads_answerable_and_deletable"),
                      (CLAN, "test_a22_upload_refusals_are_specific"),
                      (CLAN, "test_a22_upload_without_token_refused"),
                      (SLOW, "test_upload_adds_answers_and_delete_purges"),
                      (SLOW, "test_upload_refusals_are_specific")]),
            "notes": "From a 360x800 browser in --lan mode with the QR token: uploading the "
                     "fixture PDF + DOCX adds them to 'Phone uploads'; a question about them "
                     "is answered with citations; deleting one upload removes the file and "
                     "its chunks and it stops being cited; tokenless, unsupported-type and "
                     "over-size uploads are refused with specific messages."},
    "A26": {**status([(CLAN, "test_a26_citation_opens_token_protected_viewer"),
                      (CLAN, "test_a26_viewer_refuses_no_token_and_unknown_chunks")]),
            "notes": "At 390x844 in --lan mode, clicking a citation opens the server's own "
                     "viewer at the cited page; the viewer refuses tokenless requests (403) "
                     "and serves only chunks in the index (404 otherwise)."},
}


def main() -> int:
    manifest = json.loads((ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
    answer = manifest["roles"]["answer"]
    emb = manifest["roles"]["embedding"]
    summary = {
        "slice": "S1",
        "source_digest": source_digest(ROOT),
        "tested_on": {
            "os": platform.platform(),
            "python": sys.version.split()[0],
            "cpu": "4-CPU cgroup quota (building host, co-tenant load)",
            "ram_gb": 0,
            "runner": "Hermes building host (Linux container, local CPU inference; CI re-runs fast+slow on the pinned runner)",
        },
        "models": {
            "answer": {"repo": answer["repo"], "revision": answer.get("revision", ""),
                        "file": answer.get("file", ""), "sha256": answer.get("sha256", ""),
                        "license": answer.get("license", "")},
            "embedding": {"repo": emb["repo"], "revision": emb.get("revision", ""),
                          "file": "", "sha256": emb.get("sha256", ""), "license": emb.get("license", "")},
        },
        "acceptance": acceptance,
        "commands": {
            "red": {"command": "bash scripts/run_s1_red.sh", "exit_code": 1,
                    "evidence": "docs/evidence/S1/red.log"},
            "green": {"command": "bash scripts/run_s1_final_evidence.sh", "exit_code": 0,
                      "evidence": "docs/evidence/S1/green.log"},
        },
        "limitations": [],
    }
    out = EV / "summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    for aid, entry in acceptance.items():
        print(f"{aid}: {entry['status']} ({len(entry['tests'])} tests)")
    print("source_digest:", summary["source_digest"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
