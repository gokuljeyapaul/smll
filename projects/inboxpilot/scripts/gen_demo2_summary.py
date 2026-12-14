#!/usr/bin/env python3
"""Generate docs/evidence/Demo2/summary.json — the demo re-record + the
same-path retirement slice (the owner's Telegram instruction, 2026-12-14:
"Please rerun demos on the projects changed and update the demo video too
please"; no issue — the instruction + the S8/O04 context are the reference).

A21 is restated on the Demo2 record: the CURRENT app's demo video (the
cascade default triage, the two-step approval, the self-hosted Nunito Sans)
committed at the SAME path as the retired S8-era record (the owner's
keep-the-latest rule, the postclip DV2 precedent), with every re-pointed
gate green at the same strength. Statuses are COMPUTED from the committed
JUnit (never asserted by hand): PASS only when every named testcase passed
in its JUnit. The re-pointed A21 conformance gates are included as
references — they stay green on this tree against the record that replaced
the one they pinned (nothing loosened).

Run AFTER scripts/run_demo2_final_evidence.sh stages are green (and after
the milestone/ledger flip per the convention). Every ref must resolve in
its JUnit or this generator FAILS (exit 1) — a typo can never ship as a
claimed PASS.
"""
from __future__ import annotations

import json
import os
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "Demo2"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_evidence import source_digest  # noqa: E402

HOST = "docs/evidence/Demo2/junit/host.xml"
WEBDEMO = "docs/evidence/Demo2/junit/web-demo.xml"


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
        # a bare name matches its bare testcase AND every parametrized
        # instance (name[...] must ALL pass - the stronger, honest reading)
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
agent = manifest["roles"].get("agent", {})

acceptance: dict[str, dict] = {}

# A21 — restated on the Demo2 record: the current app's demo video committed
# at the same path (the cascade default triage, the two-step approval, the
# bundled font; one continuous real run, in-run assertions, <= 15 MB 720p,
# factors from real durations disclosed on screen, structural verification)
# + the S8-era record's retirement (keep-the-latest) with every gate
# re-pointed and every reference updated honestly.
acceptance["A21"] = status([
    (WEBDEMO, "test_a21_demo2_real_end_to_end_demo_recorded"),
    (HOST, "test_a21_demo_video_committed_under_budget_with_manifest"),
    (HOST, "test_a21_demo_video_structural_verification_committed"),
])

demo_manifest = json.loads((ROOT / "docs" / "demo" / "video_manifest.json")
                           .read_text(encoding="utf-8"))
factors = {s["label"]: s["compression_factor"] for s in demo_manifest.get("segments", [])
           if (s.get("compression_factor") or 1) > 1}
sup = (demo_manifest.get("retirement") or {}).get("supersedes", {})
gif = demo_manifest.get("gif_comparison", {})
pcopy = demo_manifest.get("capture", {}).get("personality_copy_asserted", [])
host_load = demo_manifest.get("capture", {}).get("host_load", {})
notes_a21 = (
    f"The Demo2 re-record on the CURRENT shipped app: {demo_manifest.get('file')} — "
    f"{demo_manifest.get('size_bytes')} bytes (budget {demo_manifest.get('size_budget_bytes')}), "
    f"{demo_manifest.get('duration_s')}s at {demo_manifest.get('resolution')}, "
    f"{demo_manifest.get('encode')}; sha256 {str(demo_manifest.get('sha256'))[:16]}… "
    f"(full hash + per-stage durations in docs/demo/video_manifest.json). ONE continuous "
    f"real run of the CURRENT app — the CASCADE default triage (I184: the rules decide "
    f"the confident threads, the pinned local model labels the residue; the summary line "
    f"says engine=cascade and the residue lines carry the label-first reason), the "
    f"TWO-STEP approval (I149: the approve renders the confirmation with the exact effect "
    f"and this exact draft's fingerprint, the fake-server log still empty — the execute "
    f"runs exactly one APPEND; the second approval refused), the self-hosted Nunito Sans "
    f"OFL font (I156) — with in-run assertions at every stage, including the personality's "
    f"own copy ({len(pcopy)} strings asserted in-run; junit: web-demo.xml). "
    f"Time-compression only on the inherently slow stages, factors computed from the "
    f"REAL measured durations and disclosed on screen: {factors or 'none — natural pace everywhere'}"
    f"; every browser stage natural pace. mp4-vs-GIF measured: "
    f"{demo_manifest.get('size_bytes')} vs {gif.get('size_bytes')} bytes — the "
    f"{gif.get('smaller')} committed (the plan's artifact is the mp4). Structural "
    f"verification (frame math, luminance, caption-band, null decode, manifest agreement, "
    f"the retirement record) all checks green with the NOT-human-watched caveat stated "
    f"(video-structural-verify.log + boundary-frames/). RETIREMENT: the S8-era record "
    f"({sup.get('file')}, {sup.get('size_bytes')} bytes, {sup.get('duration_s')}s, sha256 "
    f"{str(sup.get('sha256'))[:16]}…) OVERWRITTEN at the same path by the owner's "
    f"keep-the-latest rule (the postclip DV2 precedent; the owner's Telegram instruction "
    f"2026-12-14) — the supersedes record in the manifest names the retired record's real "
    f"sha256/size/duration; the A21 conformance gates re-pointed to the current record's "
    f"receipts (docs/evidence/Demo2/) at the same strength, nothing loosened; the historical "
    f"S8 evidence stays as written in docs/evidence/S8/. Host load recorded per stage "
    f"(the manifest's host_load, from the driver's loadavg.json)."
)
if acceptance["A21"]["status"] == "PASS":
    acceptance["A21"]["notes"] = notes_a21


def _cpu_desc() -> str:
    try:
        quota = pathlib.Path("/sys/fs/cgroup/cpu.max").read_text().strip()
    except OSError:
        quota = "?"
    return f"{os.cpu_count() or '?'} visible cores; cgroup {quota} (co-tenant load)"


summary = {
    "slice": "Demo2",
    "issue": None,
    "owner_instruction": "Telegram, 2026-12-14: \"Please rerun demos on the projects "
                          "changed and update the demo video too please\" — the demo "
                          "re-record + the keep-the-latest retirement of the S8-era "
                          "record at the same path (the postclip DV2 precedent)",
    "source_digest": source_digest(ROOT),
    "tested_on": {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": _cpu_desc(),
        "ram_gb": round(_ram_gb(), 1),
        "runner": "Hermes building host (Linux container)",
        "host_load_recorded": bool(host_load),
    },
    "models": {
        "agent": {"repo": agent.get("repo", ""), "revision": agent.get("revision", ""),
                  "file": agent.get("file", ""), "sha256": agent.get("sha256", ""),
                  "license": agent.get("license", "")},
    },
    "acceptance": acceptance,
    "commands": {
        "green": {"command": "bash scripts/run_demo2_final_evidence.sh",
                  "exit_code": 0,
                  "evidence": "docs/evidence/Demo2/green.log"},
        "demo_video_driver": {"command": "INBOXPILOT_RUN_BENCH=1 INBOXPILOT_DEMO_VIDEO_DIR="
                                         ".cache/demo-video/demo2 .venv/bin/python -m pytest "
                                         "tests/e2e/web/test_demo_video_demo2.py",
                              "exit_code": 0,
                              "evidence": "docs/evidence/Demo2/chromium-demo.log + junit/web-demo.xml"},
        "demo_video_builder": {"command": ".venv/bin/python scripts/make_demo_video_demo2.py",
                               "exit_code": 0,
                               "evidence": "docs/evidence/Demo2/video-build.log"},
        "structural_verify": {"command": ".venv/bin/python scripts/verify_demo2_video.py",
                              "exit_code": 0,
                              "evidence": "docs/evidence/Demo2/video-structural-verify.log"},
    },
    "limitations": [
        "The video was NOT watched by a human end to end: the committed verification is "
        "structural (null decode, geometry, frame math, luminance, caption-band presence, "
        "manifest agreement, the retirement record) plus the driver's in-run assertions "
        "and the committed boundary-frame PNGs — the owner's O04 confirmation is the "
        "authoritative visual review, never agent-ticked.",
        "The record runs on the committed fixtures (demo.mbox + multilingual.mbox) and "
        "the local fake IMAP test server with its sanitized contract corpus (G3: the "
        "synthetic pair) — never a real mailbox; A12's live row stays NOT_RUN owner-gated.",
        "The cascade triage stage's real duration depends on the host's CPU and co-tenant "
        "load (a 4-CPU cgroup with variable load; the driver recorded the per-stage "
        "loadavg in the manifest's host_load): the on-screen compression factor is "
        "computed from THIS run's real duration and disclosed — a quieter or busier host "
        "changes the factor, never the honesty of the disclosure.",
        "The recording is a building-host bench stage (INBOXPILOT_RUN_BENCH=1): CI re-runs "
        "the app suites and the committed fast gates but never re-records the demo.",
        "Every stage's frames come from THIS run's real capture; time-compressed stages "
        "carry the computed factor on screen and in the manifest; the browser stages are "
        "natural pace as recorded — nothing was sped up silently, re-enacted, or "
        "composited from other runs.",
        "What a green suite does not prove: visual quality beyond the committed boundary "
        "frames and the owner's own viewing, behaviour on hardware or browsers not "
        "tested (Chromium only), or accuracy on mail outside the fixtures.",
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
print(f"gen_demo2_summary: A21 -> {out}")
for aid in sorted(acceptance):
    print(f"  {aid}: {acceptance[aid]['status']}")
if bad:
    print(f"NOT ALL PASS: {bad}")
    sys.exit(1)
print("ALL ACCEPTANCE PASS (computed from the committed JUnit)")
print(f"source_digest: {summary['source_digest']}")
