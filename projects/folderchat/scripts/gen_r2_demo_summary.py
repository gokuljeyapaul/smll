#!/usr/bin/env python3
"""Generate docs/evidence/R2-demo/summary.json — the demo re-record + retirement slice.

A35 is accounted for (the round-2 re-record + the S5 record's retirement).
Statuses are COMPUTED from the committed JUnit (never asserted by hand): PASS
only when every named testcase passed in its JUnit. The re-pointed A19 gate
(the committed-video budget/manifest check, re-pointed by the owner's
keep-the-latest rule) is included as an A35 reference — A19 stays green on
this tree against the record that replaced the one it pinned at S5.

Run AFTER scripts/run_r2_demo_final_evidence.sh stages are green (and after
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
EV = ROOT / "docs" / "evidence" / "R2-demo"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_evidence import source_digest  # noqa: E402

FAST = "docs/evidence/R2-demo/junit/host-fast.xml"
CUI = "docs/evidence/R2-demo/junit/chromium-demo.xml"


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

# A35 — the round-2 demo re-record (one continuous real run, in-run assertions,
# <= 15 MB 720p, disclosed factors, structural verification) + the S5 record's
# retirement (keep-the-latest) with every reference updated honestly.
acceptance["A35"] = status([
    (CUI, "test_a35_r2_real_end_to_end_demo_recorded"),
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
notes_a35 = (
    f"The round-2 re-record: {demo_manifest.get('file')} — {demo_manifest.get('size_bytes')} "
    f"bytes (budget {demo_manifest.get('size_budget_bytes')}), "
    f"{demo_manifest.get('duration_s')}s at {demo_manifest.get('resolution')}, "
    f"{demo_manifest.get('encode')}; sha256 {str(demo_manifest.get('sha256'))[:16]}… "
    f"(full hash + per-stage durations in docs/demo/video_manifest.json). ONE continuous "
    f"real run of the conversational, polished UI (#110 thread + #111 design pass) with "
    f"in-run assertions at every stage (junit: chromium-demo.xml). Time-compression only "
    f"on the inherently slow terminal indexing stages, factors computed from the real "
    f"durations and disclosed on screen: {factors}; every browser stage natural pace. "
    f"mp4-vs-GIF measured: {demo_manifest.get('size_bytes')} vs {gif.get('size_bytes')} "
    f"bytes — the {gif.get('smaller')} committed (the plan's artifact is the mp4). "
    f"Structural verification (frame math, luminance, caption-band, null decode, manifest "
    f"agreement) all checks green with the NOT-human-watched caveat stated "
    f"(video-structural-verify.log + boundary-frames/). RETIREMENT: the S5 record "
    f"{sup.get('file')} ({sup.get('size_bytes')} bytes, sha256 {str(sup.get('sha256'))[:16]}…) "
    f"git rm'd by the owner's keep-the-latest rule (issue #112; the supersedes record in "
    f"the manifest + the O04→O07 ledger rows); the A19 gate re-pointed to the current "
    f"artifact (nothing loosened — it re-verifies green in host-fast.xml); A19 restated "
    f"on the round-2 tree. The historical S5 evidence stays as written."
)
if acceptance["A35"]["status"] == "PASS":
    acceptance["A35"]["notes"] = notes_a35


def _cpu_desc() -> str:
    try:
        quota = pathlib.Path("/sys/fs/cgroup/cpu.max").read_text().strip()
    except OSError:
        quota = "?"
    return f"{os.cpu_count() or '?'} visible cores; cgroup {quota} (co-tenant load)"


summary = {
    "slice": "R2-demo",
    "issue": 112,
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
        "red": {"command": "bash scripts/run_r2_demo_red.sh",
                "exit_code": 0,
                "evidence": "docs/evidence/R2-demo/red.log"},
        "green": {"command": "bash scripts/run_r2_demo_final_evidence.sh",
                  "exit_code": 0,
                  "evidence": "docs/evidence/R2-demo/green.log"},
        "negative": {"command": ".venv/bin/python scripts/r2_demo_negative_probes.py",
                     "exit_code": 0,
                     "evidence": "docs/evidence/R2-demo/negative.log"},
        "demo_video": {"command": ".venv/bin/python scripts/make_demo_video_r2.py",
                       "exit_code": 0,
                       "evidence": "docs/evidence/R2-demo/video-build.log"},
        "structural_verify": {"command": ".venv/bin/python scripts/verify_r2_demo_video.py",
                              "exit_code": 0,
                              "evidence": "docs/evidence/R2-demo/video-structural-verify.log"},
    },
    "limitations": [
        "The video was NOT watched by a human end to end: the committed verification is "
        "structural (null decode, geometry, frame math, luminance, caption-band presence, "
        "manifest agreement) plus the driver's in-run assertions and the committed "
        "boundary-frame PNGs — the owner's O07 confirmation is the authoritative visual "
        "review, never agent-ticked.",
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
print(f"gen_r2_demo_summary: A35 -> {out}")
for aid in sorted(acceptance):
    print(f"  {aid}: {acceptance[aid]['status']}")
if bad:
    print(f"NOT ALL PASS: {bad}")
print(f"source_digest: {summary['source_digest']}")
