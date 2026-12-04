#!/usr/bin/env python3
"""Generate docs/evidence/R3-demo/summary.json — the round-3 demo re-record +
retirement slice.

A38 is accounted for (the round-3 re-record on the personality UI + the R2
record's retirement). Statuses are COMPUTED from the committed JUnit (never
asserted by hand): PASS only when every named testcase passed in its JUnit.
The re-pointed A19 gate (the committed-video budget/manifest check, re-pointed
by the owner's keep-the-latest rule, first from the S5 record in #112 and now
from the round-2 record in #119) and the re-pointed A35 keep-the-latest suite
are included as A38 references — both stay green on this tree against the
record that replaced the one they pinned.

Run AFTER scripts/run_r3_demo_final_evidence.sh stages are green (and after
the milestone/ledger flip per the convention). Every ref must resolve in its
JUnit or this generator FAILS (exit 1) — a typo can never ship as a claimed
PASS.
"""
from __future__ import annotations

import json
import os
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "R3-demo"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_evidence import source_digest  # noqa: E402

FAST = "docs/evidence/R3-demo/junit/host-fast.xml"
CUI = "docs/evidence/R3-demo/junit/chromium-demo.xml"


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

# A38 — the round-3 demo re-record on the personality UI (one continuous real
# run, in-run assertions incl. the personality's own copy, <= 15 MB 720p,
# disclosed factors, structural verification) + the R2 record's retirement
# (keep-the-latest) with every reference updated honestly.
acceptance["A38"] = status([
    (CUI, "test_a38_r3_real_end_to_end_demo_recorded"),
    (FAST, "test_a38_r3_demo_records_the_round3_personality_ui"),
    (FAST, "test_a38_driver_junit_records_the_passing_run"),
    (FAST, "test_a35_r2_demo_committed_under_budget_with_manifest"),
    (FAST, "test_a35_demo_records_the_conversational_polished_ui"),
    (FAST, "test_retirement_one_demo_video_in_the_repo_latest_only"),
    (FAST, "test_retirement_recorded_honestly_in_the_manifest"),
    (FAST, "test_standing_references_point_at_the_current_demo"),
    (FAST, "test_committed_structural_verification_receipts"),
    (FAST, "test_a19_demo_video_committed_under_budget_with_manifest"),
])

demo_manifest = json.loads((ROOT / "docs" / "demo" / "video_manifest.json")
                           .read_text(encoding="utf-8"))
factors = {s["label"]: s["compression_factor"] for s in demo_manifest.get("segments", [])
           if (s.get("compression_factor") or 1) > 1}
sup = demo_manifest.get("supersedes", {})
gif = demo_manifest.get("gif_comparison", {})
pcopy = demo_manifest.get("capture", {}).get("personality_copy_asserted", [])
notes_a38 = (
    f"The round-3 re-record: {demo_manifest.get('file')} — {demo_manifest.get('size_bytes')} "
    f"bytes (budget {demo_manifest.get('size_budget_bytes')}), "
    f"{demo_manifest.get('duration_s')}s at {demo_manifest.get('resolution')}, "
    f"{demo_manifest.get('encode')}; sha256 {str(demo_manifest.get('sha256'))[:16]}… "
    f"(full hash + per-stage durations in docs/demo/video_manifest.json). ONE continuous "
    f"real run of the round-3 personality UI — the calm librarian (S9: the answer + one "
    f"highlighted quote first, the closed disclosures, every visible string from "
    f"static/copy.json) — with in-run assertions at every stage, including the "
    f"personality's own copy ({len(pcopy)} strings asserted in-run, each cross-checked "
    f"against static/copy.json by the A38 gate; junit: chromium-demo.xml). "
    f"Time-compression only on the inherently slow terminal indexing stages, factors "
    f"computed from the real durations and disclosed on screen: {factors}; every browser "
    f"stage natural pace. mp4-vs-GIF measured: {demo_manifest.get('size_bytes')} vs "
    f"{gif.get('size_bytes')} bytes — the {gif.get('smaller')} committed (the plan's "
    f"artifact is the mp4). Structural verification (frame math, luminance, caption-band, "
    f"null decode, manifest agreement) all checks green with the NOT-human-watched caveat "
    f"stated (video-structural-verify.log + boundary-frames/). RETIREMENT: the round-2 "
    f"record {sup.get('file')} ({sup.get('size_bytes')} bytes, sha256 "
    f"{str(sup.get('sha256'))[:16]}…) git rm'd by the owner's keep-the-latest rule "
    f"(issue #119; the supersedes record in the manifest + the O07→O09 ledger rows); the "
    f"A19 gate and the A35 keep-the-latest suite re-pointed to the current artifact "
    f"(nothing loosened — both re-verify green in host-fast.xml). The historical R2-demo "
    f"evidence stays as written."
)
if acceptance["A38"]["status"] == "PASS":
    acceptance["A38"]["notes"] = notes_a38


def _cpu_desc() -> str:
    try:
        quota = pathlib.Path("/sys/fs/cgroup/cpu.max").read_text().strip()
    except OSError:
        quota = "?"
    return f"{os.cpu_count() or '?'} visible cores; cgroup {quota} (co-tenant load)"


summary = {
    "slice": "R3-demo",
    "issue": 119,
    "source_digest": source_digest(ROOT),
    "tested_on": {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": _cpu_desc(),
        "ram_gb": round(_ram_gb(), 1),
        "runner": "Hermes building host (Linux container)",
    },
    "models": {
        "answer": {"repo": answer.get("repo", ""), "revision": answer.get("revision", ""),
                   "file": answer.get("file", ""), "sha256": answer.get("sha256", ""),
                   "license": answer.get("license", "")},
        "embedding": {"repo": embed.get("repo", ""), "revision": embed.get("revision", ""),
                      "file": embed.get("file", ""), "sha256": embed.get("sha256", ""),
                      "license": embed.get("license", "")},
    },
    "acceptance": acceptance,
    "commands": {
        "red": {"command": "bash scripts/run_r3_demo_red.sh",
                "exit_code": 0,
                "evidence": "docs/evidence/R3-demo/red.log"},
        "green": {"command": "bash scripts/run_r3_demo_final_evidence.sh",
                  "exit_code": 0,
                  "evidence": "docs/evidence/R3-demo/green.log"},
        "negative": {"command": ".venv/bin/python scripts/r3_demo_negative_probes.py",
                     "exit_code": 0,
                     "evidence": "docs/evidence/R3-demo/negative.log"},
        "demo_video": {"command": ".venv/bin/python scripts/make_demo_video_r3.py",
                       "exit_code": 0,
                       "evidence": "docs/evidence/R3-demo/video-build.log"},
        "structural_verify": {"command": ".venv/bin/python scripts/verify_r3_demo_video.py",
                              "exit_code": 0,
                              "evidence": "docs/evidence/R3-demo/video-structural-verify.log"},
    },
    "limitations": [
        "The video was NOT watched by a human end to end: the committed verification is "
        "structural (null decode, geometry, frame math, luminance, caption-band presence, "
        "manifest agreement) plus the driver's in-run assertions and the committed "
        "boundary-frame PNGs — the owner's O09 confirmation is the authoritative visual "
        "review, never agent-ticked.",
        "The record shows the calm-librarian personality as validated by ui-validate "
        "(S9, 0 violations across 76 cells); whether it reads like the personality on "
        "video is the owner's O09 call (O08's gallery confirmation carries the stills).",
        "The demo records the fixture corpus and the synthetic Drive for desktop mirror "
        "(the documented-format fixture), not a real Drive folder — A25 proves the synced-"
        "folder behaviour on fixtures and O03 covers the real mirror as an owner-visual item.",
        "The recording is a building-host bench stage (FOLDERCHAT_RUN_BENCH=1): CI re-runs "
        "the app suites and the committed fast gates but never re-records the demo.",
        "The terminal indexing stages are time-compressed with the factor disclosed on "
        "screen and recorded in the manifest; every browser stage is natural pace as "
        "recorded — nothing was sped up, re-enacted, or composited from other runs.",
        "What a green suite does not prove: visual quality beyond the committed boundary "
        "frames and the owner's own viewing, behaviour on hardware or browsers not tested "
        "(Chromium only), or accuracy on documents outside the fixtures.",
    ],
}

bad = [(aid, entry["status"]) for aid, entry in acceptance.items() if entry["status"] != "PASS"]
for aid, entry in acceptance.items():
    for ref in entry["tests"]:
        rel = ref.split("::")[0].removeprefix("junit:")
        name = ref.split("::")[1]
        if not junit_passed(rel, name):
            print(f"BAD REF (not passing in its JUnit): {aid}: {ref}")
            sys.exit(1)

out = EV / "summary.json"
out.write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"gen_r3_demo_summary: A38 -> {out}")
for aid in sorted(acceptance):
    print(f"  {aid}: {acceptance[aid]['status']}")
if bad:
    print(f"NOT ALL PASS: {bad}")
    sys.exit(1)
print("ALL ACCEPTANCE PASS (computed from the committed JUnit)")
print(f"source_digest: {summary['source_digest']}")
