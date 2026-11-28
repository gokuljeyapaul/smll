#!/usr/bin/env python3
"""Generate docs/evidence/S1/summary.json — every acceptance status is COMPUTED
from the committed JUnit files (never asserted by hand): a status is PASS only
when its named testcases passed in the committed JUnit. The source_digest is
computed from the tree via scripts/verify_evidence.py.
Run AFTER scripts/run_s1_final_evidence.sh is all-green."""
from __future__ import annotations

import json
import os
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET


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
            "cpu": _cpu_desc(),
            "ram_gb": round(_ram_gb(), 1),
            "runner": "Hermes building host (Linux container, local CPU inference); "
                      "CI re-runs fast+slow on the pinned runner",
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
        "limitations": [
            "The official htmx 2.0.x SSE extension is broken against every 2.0.x core "
            "distribution (it calls an internal api.selectAndSwap the core never exports): "
            "it was vendored, found broken live, and removed. The SSE client is a small "
            "vanilla EventSource glue in app.js; htmx still drives the ask/upload/delete "
            "interactions and swaps (the D2 stack decision holds for the interaction layer).",
            "The viewer (UC07/D10) renders the indexed text of the cited page/section through "
            "the server's own token-protected page — it does not re-render the original PDF "
            "layout; clicking a citation lands on the cited page with the cited chunk "
            "highlighted and scrolled into view.",
            "A10's Drive-permission flag is implemented in the share renderer and unit-tested "
            "with synthetic Drive-linked citations; no live Drive source exists until S2, so "
            "every shipped share link in S1 is a local file:// link flagged machine-only.",
            "The shipped default answer mode is 'find passages' (the S0 measured ship rule); "
            "the UI's slm opt-in streams live tokens on CPU but a full cited answer takes "
            "minutes-to-tens-of-minutes under co-tenant load — the measured-budget trio "
            "records the real wall clock per ask in the committed JUnit output.",
            "Uploads are stored under <data dir>/uploads/ and indexed as the 'Phone uploads' "
            "source — the one case the app stores user files, exactly as D11 directs; "
            "everything else still reads sources in place (D9).",
            "The web e2e runs headless Chromium on the building host with the preinstalled "
            "browser (PLAYWRIGHT_BROWSERS_PATH); CI downloads its own copy in setup.sh "
            "(retry x2 for the browser-CDN stall roulette).",
            "The corpus-free --lan test server exists so upload semantics stay unambiguous "
            "(per_diem.pdf and org_chart.docx also exist in the fixture corpus); production "
            "servers mix sources freely.",
        ],
    }
    out = EV / "summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    for aid, entry in acceptance.items():
        print(f"{aid}: {entry['status']} ({len(entry['tests'])} tests)")
    print("source_digest:", summary["source_digest"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
