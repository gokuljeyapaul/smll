"""S8 conformance gate (A20, A21 + the final accounting).

The S8 behaviour under test is the FINAL ACCOUNTING itself: the conformance
report accounting for every acceptance ID A01-A23, the dependency/license/
telemetry/model-pin audit with its seeded negative control, the committed
license inventory, docs/KNOWN_LIMITS.md at its final honest boundary, and
the committed demo video under its <= 15 MB / 720p budget with its manifest
and structural verification. Each testcase fails while its deliverable is
missing — that failure is the RED evidence — and passes only against the
committed artifacts.

Exit semantics asserted exactly (never "the command failed"):
  scripts/audit_deps.py               real tree:    exit 0 = CLEAN
  scripts/audit_deps.py --seed-violation  control:  exit 1 = every detector
                                       class TRIPPED (the expected outcome);
                                       exit 2 = a detector failed to trip
                                       (a broken audit — a real failure).
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
REPORT = PROJECT_ROOT / "docs" / "evidence" / "S8" / "conformance_report.md"
KNOWN_LIMITS = PROJECT_ROOT / "docs" / "KNOWN_LIMITS.md"
# The demo-video gates verify the CURRENT committed record (the owner's
# keep-the-latest rule, the postclip DV2 same-path precedent). Demo2 (the
# owner's Telegram instruction, 2026-12-14: "Please rerun demos on the
# projects changed and update the demo video too please") OVERWRITES
# docs/demo/inboxpilot-demo.mp4 at the same path — the S8-era record
# (sha256 5b014e64..., 1,001,655 bytes, 51.4 s) predates the review's
# changes (the one-click approval, the OS web font, the rules-only triage
# default) and is retired by the re-record; the retirement is recorded in
# the manifest's supersedes entry. The gates below are re-pointed to the
# CURRENT record's receipts (docs/evidence/Demo2/) — the criterion strength
# is unchanged, nothing else is loosened; the historical S8 receipts stay
# as written in docs/evidence/S8/ (they describe the tree they were
# produced on).
DEMO_MP4 = PROJECT_ROOT / "docs" / "demo" / "inboxpilot-demo.mp4"
DEMO_MANIFEST = PROJECT_ROOT / "docs" / "demo" / "video_manifest.json"
STRUCTURAL_LOG = PROJECT_ROOT / "docs" / "evidence" / "Demo2" / "video-structural-verify.log"
BOUNDARY_FRAMES = PROJECT_ROOT / "docs" / "evidence" / "Demo2" / "boundary-frames"
INVENTORY = PROJECT_ROOT / "docs" / "evidence" / "S8" / "license_inventory.json"
AUDIT = PROJECT_ROOT / "scripts" / "audit_deps.py"
STATUSES = {"PASS", "PARTIAL", "NOT_RUN", "BLOCKED"}
PLAN_IDS = [f"A{i:02d}" for i in range(1, 24)]


def _run_audit(*args: str) -> subprocess.CompletedProcess:
    if not AUDIT.is_file():
        pytest.fail("the A20 audit gate is not delivered: scripts/audit_deps.py is missing")
    return subprocess.run([sys.executable, str(AUDIT), *args], cwd=str(PROJECT_ROOT),
                           capture_output=True, text=True, timeout=900)


def test_a20_audit_clean_on_the_real_tree():
    proc = _run_audit()
    assert proc.returncode == 0, (
        f"the dependency/license/telemetry/model-pin audit must be CLEAN on the real tree; "
        f"exit={proc.returncode}\n{proc.stdout[-2000:]}\n{proc.stderr[-500:]}")
    assert "audit_deps: CLEAN" in proc.stdout, proc.stdout[-500:]
    assert "VIOLATIONS" not in proc.stdout


def test_a20_license_inventory_committed_and_complete():
    if not INVENTORY.is_file():
        pytest.fail("docs/evidence/S8/license_inventory.json is not committed — the A20 "
                    "license inventory is a deliverable")
    doc = json.loads(INVENTORY.read_text(encoding="utf-8"))
    packages = doc.get("packages", [])
    assert len(packages) >= 50, f"the inventory must cover the real installed tree, got {len(packages)}"
    unknown = [p["name"] for p in packages if p.get("license") == "UNKNOWN"]
    assert not unknown, f"packages with unresolvable licenses in the committed inventory: {unknown}"
    deps = [p for p in packages if p.get("source") != "project"]
    assert all(p.get("license") for p in deps), "every dependency must carry a license in the inventory"
    models = doc.get("models", [])
    assert models, "the inventory must include the pinned models"
    for m in models:
        assert m.get("license"), f"model {m.get('role')} has no license in the inventory"
        assert m.get("revision"), f"model {m.get('role')} has no revision pin"
    vendored = doc.get("vendored_web_assets", {})
    assert vendored.get("assets"), "the vendored web assets must be inventoried"


def test_a20_seeded_violation_negative_control_trips():
    """The seeded control: exit 1 == every detector class tripped (expected);
    exit 2 == a detector failed to trip (broken audit); exit 0 in seeded mode
    would mean the audit is blind."""
    proc = _run_audit("--seed-violation")
    assert proc.returncode == 1, (
        f"the seeded negative control must exit 1 (TRIPPED); got {proc.returncode} — "
        f"exit 0 = blind audit, exit 2 = a detector failed to trip\n{proc.stdout[-2000:]}")
    assert "every detector class tripped" in proc.stdout, proc.stdout[-800:]
    assert "VIOLATIONS FOUND" in proc.stdout, proc.stdout[-800:]
    for cls in ("D1:", "D2:", "D3a:", "D3b:", "D4:"):
        assert cls in proc.stdout, f"the control output must list a {cls} violation"


def _report_rows() -> dict[str, str]:
    text = REPORT.read_text(encoding="utf-8")
    rows: dict[str, str] = {}
    for m in re.finditer(r"(?m)^\|\s*(A\d{2})\s*\|", text):
        aid = m.group(1)
        line = text[m.start():text.index("\n", m.start())]
        cells = [c.strip() for c in line.split("|")]
        # cells: ['', aid, criterion, status, evidence, '']
        status = cells[3] if len(cells) > 3 else ""
        m_status = re.match(r"\*\*(\w+)\*\*", status)
        if m_status:
            status = m_status.group(1)
        rows[aid] = status
    return rows


def test_s8_conformance_report_accounts_for_every_acceptance_id():
    if not REPORT.is_file():
        pytest.fail("docs/evidence/S8/conformance_report.md is not committed — the S8 "
                    "observable result (a conformance report for every ID A01-A23) is not delivered")
    rows = _report_rows()
    missing = [aid for aid in PLAN_IDS if aid not in rows]
    assert not missing, f"the conformance report must account for every plan ID; missing: {missing}"
    bad = {aid: s for aid, s in rows.items() if s not in STATUSES}
    assert not bad, f"invalid statuses in the conformance report: {bad}"
    text = REPORT.read_text(encoding="utf-8")
    counts = {s: list(rows.values()).count(s) for s in STATUSES if s in rows.values()}
    m = re.search(r"Count:\s*\d+/\d+ accounted — (\d+) PASS,\s*(\d+) PARTIAL[^0-9]*"
                  r"(?:.*?(\d+) NOT_RUN)?", text)
    assert m, "the report must carry the count line ('Count: 23/23 accounted — …')"
    assert int(m.group(1)) == counts.get("PASS", 0), \
        f"the count line claims {m.group(1)} PASS but the table has {counts.get('PASS', 0)}"
    assert int(m.group(2)) == counts.get("PARTIAL", 0), \
        f"the count line claims {m.group(2)} PARTIAL but the table has {counts.get('PARTIAL', 0)}"
    if m.group(3):
        assert int(m.group(3)) == counts.get("NOT_RUN", 0)
    # every PASS row must cite evidence on the final tree
    for m2 in re.finditer(r"(?m)^\|\s*(A\d{2})\s*\|.*\|\s*\*\*PASS\*\*\s*\|([^|]*)\|", text):
        assert m2.group(2).strip(), f"{m2.group(1)} is PASS with an empty evidence cell"
    # A12 stays NOT_RUN owner-gated — never quietly flipped to PASS
    assert rows.get("A12") == "NOT_RUN", \
        "A12 is the plan's live row: NOT_RUN owner-gated until the owner runs the live checklist"
    # the honesty line every green suite owes its reader
    assert "does not prove" in text.lower(), \
        "the report must state what a green suite does not prove"
    # the report is the human-readable view of summary.json: per-ID statuses
    # must agree with the machine-checked summary when both are committed
    summary_path = REPORT.parent / "summary.json"
    if summary_path.is_file():
        acc = json.loads(summary_path.read_text(encoding="utf-8")).get("acceptance", {})
        for aid, entry in acc.items():
            assert rows.get(aid) == entry["status"], \
                f"{aid}: report says {rows.get(aid)!r}, summary.json says {entry['status']!r}"


def test_s8_known_limits_record_the_honest_boundary():
    if not KNOWN_LIMITS.is_file():
        pytest.fail("docs/KNOWN_LIMITS.md is not committed — the final honest boundary "
                    "is an S8 deliverable")
    text = KNOWN_LIMITS.read_text(encoding="utf-8")
    low = text.lower()
    required = {
        "A12 live row honestly NOT_RUN": "not_run" in low and "a12" in low,
        "the SLM's five lost fights (no role shipped)": "five" in low and "fight" in low,
        "the six below-bar languages refused": "six" in low and "unsupported_language" in low,
        "the headless keyring refusal": "keyring" in low and "headless" in low,
        "the seeded-store audit-matrix limitation": "seeded" in low and "matrix" in low,
        "the injection guard is a phrase protocol, not semantic": "phrase" in low,
        "the demo video's compression disclosure policy": "compress" in low,
        "the demo video not human-watched (structural verification)": "not human-watched" in low
        or "not watched by a human" in low,
        "what a green suite does not prove": "does not prove" in low,
    }
    missing = [name for name, ok in required.items() if not ok]
    assert not missing, f"KNOWN_LIMITS.md must record: {missing}"


def test_a21_demo_video_committed_under_budget_with_manifest():
    if not DEMO_MP4.is_file():
        pytest.fail("docs/demo/inboxpilot-demo.mp4 is not committed — the A21 demo "
                    "video is a deliverable (<= 15 MB, 720p; the plan's O04 path)")
    if not DEMO_MANIFEST.is_file():
        pytest.fail("docs/demo/video_manifest.json is not committed — A21's verification "
                    "is the video manifest")
    size = DEMO_MP4.stat().st_size
    assert size <= 15 * 1024 * 1024, \
        f"the demo video must be <= 15 MB (plan A21); it is {size} bytes"
    sha = hashlib.sha256(DEMO_MP4.read_bytes()).hexdigest()
    doc = json.loads(DEMO_MANIFEST.read_text(encoding="utf-8"))
    assert doc.get("file") == "docs/demo/inboxpilot-demo.mp4", doc.get("file")
    assert doc.get("sha256") == sha, "the manifest's sha256 must match the committed video bytes"
    assert doc.get("size_bytes") == size, "the manifest's size must match the committed video"
    assert doc.get("duration_s", 0) >= 30, "the demo must be a real end-to-end run, not a stub"
    res = doc.get("resolution") or ""
    assert "720" in str(res), f"the video must be 720p (A21); manifest says {res}"
    segments = doc.get("segments", [])
    assert len(segments) >= 5, "the manifest must list the demo's segments"
    for seg in segments:
        if seg.get("real_duration_s", 0) > seg.get("shown_duration_s", 0) * 1.5:
            assert seg.get("compression_factor"), \
                f"segment {seg.get('label')} is time-compressed but its factor is not disclosed"
    assert "playwright" in json.dumps(doc).lower(), \
        "the manifest must disclose how the video was captured"
    # the demo records the finished personality UI: the in-run assertions must
    # be listed, and the recorded run's junit must be named — Demo2 re-points
    # this to the CURRENT record's driver (the keep-the-latest re-record's
    # junit; the retired S8-era record's junit stays in docs/evidence/S8/):
    # a named exact ref, stronger than the old truthy-name check
    capture = doc.get("capture", {})
    assert capture.get("driver_junit") == (
        "docs/evidence/Demo2/junit/web-demo.xml::test_a21_demo2_real_end_to_end_demo_recorded"), \
        f"the manifest must name the CURRENT record's passing driver junit: {capture.get('driver_junit')!r}"
    assert capture.get("driver_assertions"), \
        "the manifest must state the in-run assertions (the video records a PASSING run)"
    ffprobe = shutil.which("ffprobe")
    if ffprobe:  # cross-check the committed file where a probe exists
        proc = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0",
                               "-show_entries", "stream=height,width:format=duration",
                               "-of", "json", str(DEMO_MP4)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr
        probe = json.loads(proc.stdout)
        height = probe["streams"][0]["height"]
        assert height <= 720, f"the committed video is {height}px high — must be 720p"
        probed = float(probe["format"]["duration"])
        assert abs(probed - doc["duration_s"]) <= 2.0, \
            f"manifest duration {doc['duration_s']}s vs probed {probed}s"
    else:  # pragma: no cover - the host evidence run has ffprobe; record for CI
        print("NOTE: ffprobe absent on this runner — dimension/duration cross-check NOT_RUN here; "
              "the host video-build evidence (docs/evidence/S8/video-build.log) carries the probe")


def test_a21_demo_video_structural_verification_committed():
    """The not-eyes verification receipts: the structural log (frame math,
    luminance, caption-band presence, null decode, manifest agreement) with
    its NOT-human-watched caveat stated, plus the committed boundary frames.

    Demo2 (the keep-the-latest re-record): re-pointed to the CURRENT
    record's receipts (docs/evidence/Demo2/) — the same checks at the same
    strength as the retired S8-era record's gate, nothing loosened — plus
    the retirement itself: the manifest's supersedes entry must identify
    the retired S8-era record by its real committed sha256/size/duration
    and cite the owner's keep-the-latest rule."""
    if not STRUCTURAL_LOG.is_file():
        pytest.fail("docs/evidence/Demo2/video-structural-verify.log is not committed — the "
                    "demo video's structural verification is an A21 receipt")
    text = STRUCTURAL_LOG.read_text(encoding="utf-8")
    m = re.search(r"verify_demo2_video:\s*(\d+)/(\d+) checks passed", text)
    assert m, "the structural log must carry its check count"
    assert m.group(1) == m.group(2), \
        f"the structural verification must pass every check, got {m.group(1)}/{m.group(2)}"
    assert "NOT watched by a human" in text or "not human-watched" in text.lower(), \
        "the structural log must state the not-human-watched caveat honestly"
    frames = sorted(BOUNDARY_FRAMES.glob("boundary-*.png")) if BOUNDARY_FRAMES.is_dir() else []
    assert len(frames) >= 5, \
        f"the committed boundary-frame PNGs are evidence; found {len(frames)} in {BOUNDARY_FRAMES}"
    # the retirement is part of the record's honesty: the supersedes entry
    # identifies the retired S8-era record by its real committed facts
    doc = json.loads(DEMO_MANIFEST.read_text(encoding="utf-8"))
    sup = (doc.get("retirement") or {}).get("supersedes")
    assert isinstance(sup, dict) and sup.get("sha256") == \
        "5b014e64e0af052b6e6f0554aabf694c25b59262829075552e5f6053980a2e15", \
        "the manifest's supersedes entry must record the retired S8-era record's real sha256"
    assert sup.get("size_bytes") == 1001655 and sup.get("duration_s") == 51.4, \
        "the retired record's committed size/duration must be recorded honestly"
    reason = str(sup.get("retired_by", "")).lower()
    assert "keep-the-latest" in reason and "2026-12-14" in reason, \
        "the retirement must cite the owner's keep-the-latest rule and the 2026-12-14 instruction"
