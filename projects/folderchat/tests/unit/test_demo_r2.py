"""A35's keep-the-latest discipline — re-pointed to the round-3 record (issue
#119, plan slice S10).

One demo video in the repo, the LATEST (the owner's keep-the-latest rule,
the postclip VC1 precedent): the round-2 record (docs/demo/folderchat-demo-
r2.mp4, sha256 9fe6f790..., 806649 bytes) is RETIRED once the round-3
re-record is committed at its new path, its manifest entry superseded, and
every standing reference (README, KNOWN_LIMITS, the ledger, the plan)
updated honestly — exactly the retirement the S5 record received in #112.

R3-demo (issue #119): re-pointed from docs/demo/folderchat-demo-r2.mp4 (the
round-2 record) to the CURRENT record docs/demo/folderchat-demo-r3.mp4 by
the owner's keep-the-latest rule — the same scoping the A19 conformance gate
got in #112 (the postclip VC1 precedent): these gates verify the CURRENT
record; the criterion strength is unchanged, nothing else is loosened; the
retirement is recorded in the manifest's supersedes entry + the ledger; the
historical R2-demo receipts stay as written in docs/evidence/R2-demo/ (they
describe the tree they were produced on). The round-3-specific acceptance
(A38: the record shows the calm-librarian personality UI, the personality's
own copy asserted in-run) is carried by tests/unit/test_demo_r3.py.

Each testcase fails while its deliverable is missing — the A38/RED evidence
(docs/evidence/R3-demo/red.log) shows this suite passing on the pre-slice
tree against the round-2 record it then retired — and passes only against
the committed artifacts.
"""
from __future__ import annotations

import glob
import hashlib
import json
import pathlib
import re
import shutil
import subprocess

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
DEMO_DIR = PROJECT_ROOT / "docs" / "demo"
R3_MP4 = DEMO_DIR / "folderchat-demo-r3.mp4"
DEMO_MANIFEST = DEMO_DIR / "video_manifest.json"
RETIRED_MP4 = "docs/demo/folderchat-demo-r2.mp4"  # the round-2 record, retired by #119
RETIRED_SHA = "9fe6f790e87c0d04ee2b8608250de19c2e3247a05d0d52e1c7d92c1086e4a9d0"
RETIRED_SIZE = 806649  # the round-2 record's committed size (video_manifest @ R2-demo)
DRIVER_REF = ("docs/evidence/R3-demo/junit/chromium-demo.xml"
              "::test_a38_r3_real_end_to_end_demo_recorded")


def _manifest() -> dict:
    if not DEMO_MANIFEST.is_file():
        pytest.fail("docs/demo/video_manifest.json is not committed — the demo's "
                    "verification is the video manifest")
    return json.loads(DEMO_MANIFEST.read_text(encoding="utf-8"))


def test_a35_r2_demo_committed_under_budget_with_manifest():
    if not R3_MP4.is_file():
        pytest.fail(f"docs/demo/{R3_MP4.name} is not committed — the current demo "
                     "record is the keep-the-latest deliverable (≤ 15 MB, 720p)")
    size = R3_MP4.stat().st_size
    assert size <= 15 * 1024 * 1024, \
        f"the demo video must be ≤ 15 MB; it is {size} bytes"
    sha = hashlib.sha256(R3_MP4.read_bytes()).hexdigest()
    doc = _manifest()
    assert doc.get("file") == f"docs/demo/{R3_MP4.name}", doc.get("file")
    assert doc.get("sha256") == sha, "the manifest's sha256 must match the committed video bytes"
    assert doc.get("size_bytes") == size, "the manifest's size must match the committed video"
    assert doc.get("duration_s", 0) >= 30, "the demo must be a real end-to-end run, not a stub"
    res = doc.get("resolution") or ""
    assert "720" in str(res), f"the video must be 720p; manifest says {res}"
    segments = doc.get("segments", [])
    assert len(segments) >= 8, "the manifest must list the re-record's segments"
    for seg in segments:
        if seg.get("real_duration_s", 0) > seg.get("shown_duration_s", 0) * 1.5:
            assert seg.get("compression_factor"), \
                f"segment {seg.get('label')} is time-compressed but its factor is not disclosed"
    assert "playwright" in json.dumps(doc).lower(), \
        "the manifest must disclose how the video was captured"
    ffprobe = shutil.which("ffprobe")
    if ffprobe:  # cross-check the committed file where a probe exists
        proc = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0",
                               "-show_entries", "stream=height,width:format=duration",
                               "-of", "json", str(R3_MP4)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr
        probe = json.loads(proc.stdout)
        height = probe["streams"][0]["height"]
        assert height <= 720, f"the committed video is {height}px high — must be 720p"
        probed = float(probe["format"]["duration"])
        assert abs(probed - doc["duration_s"]) <= 2.0, \
            f"manifest duration {doc['duration_s']}s vs probed {probed}s"
    else:  # pragma: no cover - the host evidence run has ffprobe; record for CI
        print("NOTE: ffprobe absent on this runner — dimension/duration cross-check "
              "NOT_RUN here; the host structural verification "
              "(docs/evidence/R3-demo/video-structural-verify.log) carries the probe")


def test_a35_demo_records_the_conversational_polished_ui():
    """The current record must show the conversational product: the
    multi-turn thread with the visible resolved follow-up, the Drive
    readable location, share — and the video must be a recording of a
    PASSING run (the driver's junit)."""
    doc = _manifest()
    blob = json.dumps(doc, ensure_ascii=False).lower()
    assert doc.get("capture", {}).get("driver_junit") == DRIVER_REF, \
        f"the manifest must name the current record's passing driver junit: {DRIVER_REF}"
    caps = " ".join(str(s.get("caption", "")) for s in doc.get("segments", []))
    followup = any("interpreted as" in str(s.get("caption", "")).lower()
                   for s in doc.get("segments", []))
    assert followup, \
        "a stage must show the context-dependent follow-up with its 'Interpreted as' rewrite"
    assert "drive" in caps.lower(), "a stage must show the Drive question (readable location)"
    assert "share" in caps.lower(), "a stage must show the share flow"
    assert "dark theme" in caps.lower(), "a stage must show the light+dark design (both themes)"
    assert "thread" in blob or "conversation" in blob, \
        "the manifest must disclose that the recording is of the chat-style thread UI"


def test_retirement_one_demo_video_in_the_repo_latest_only():
    """The owner's keep-the-latest rule (the postclip VC1 precedent): exactly
    one committed demo video — the current record; the retired records gone."""
    assert not (DEMO_DIR / "folderchat-demo-r2.mp4").is_file(), \
        "docs/demo/folderchat-demo-r2.mp4 (the round-2 record) must be RETIRED " \
        "(git rm) once the round-3 re-record is committed — the owner's " \
        "keep-the-latest rule"
    assert not (DEMO_DIR / "folderchat-demo.mp4").is_file(), \
        "docs/demo/folderchat-demo.mp4 (the S5 record) must stay retired"
    mp4s = sorted(pathlib.Path(p).name for p in glob.glob(str(DEMO_DIR / "*.mp4")))
    assert mp4s == [R3_MP4.name], \
        f"exactly one committed demo video (the latest); found: {mp4s}"
    gifs = sorted(pathlib.Path(p).name for p in glob.glob(str(DEMO_DIR / "*.gif")))
    assert not gifs, \
        f"the plan's committed artifact is the mp4; stray gifs in docs/demo: {gifs}"


def test_retirement_recorded_honestly_in_the_manifest():
    doc = _manifest()
    sup = doc.get("supersedes")
    assert isinstance(sup, dict), \
        "the manifest must record the retirement it performed (the 'supersedes' entry)"
    assert sup.get("file") == RETIRED_MP4, sup.get("file")
    assert sup.get("sha256") == RETIRED_SHA, \
        "the retired round-2 record must be identified by its real committed sha256"
    assert sup.get("size_bytes") == RETIRED_SIZE, sup.get("size_bytes")
    reason = str(sup.get("retired_by", "")).lower()
    assert "keep-the-latest" in reason and "119" in reason, \
        "the retirement must cite the owner's keep-the-latest rule and issue #119"


def test_committed_structural_verification_receipts():
    """The structural-verification receipts (scripts/verify_r3_demo_video.py
    output): every check passed, the not-human-watched caveat stated honestly,
    and one boundary-frame PNG per title card + segment committed."""
    log = (PROJECT_ROOT / "docs" / "evidence" / "R3-demo"
           / "video-structural-verify.log")
    if not log.is_file():
        pytest.fail("docs/evidence/R3-demo/video-structural-verify.log is not committed — "
                    "the structural verification of the round-3 demo is a deliverable")
    text = log.read_text(encoding="utf-8")
    m = re.search(r"verify_r3_demo_video: (\d+)/(\d+) checks passed", text)
    assert m, "the log must carry the checks-passed summary line"
    assert m.group(1) == m.group(2), \
        f"every structural check must pass: {m.group(1)}/{m.group(2)}"
    assert not re.search(r"(?m)^\s*FAIL:", text), "the log contains failing checks"
    assert "NOT watched by a human" in text, \
        "the log must state the not-human-watched caveat honestly"
    frames_dir = PROJECT_ROOT / "docs" / "evidence" / "R3-demo" / "boundary-frames"
    expected = 1 + len(_manifest().get("segments", []))  # title card + every segment
    pngs = sorted(frames_dir.glob("boundary-*.png"))
    assert len(pngs) == expected, \
        f"one boundary frame per card+segment expected {expected}, found {len(pngs)}"


def test_standing_references_point_at_the_current_demo():
    """Every standing reference updated honestly: README + KNOWN_LIMITS carry
    the current record (and not the retired paths); the ledger carries the
    current path; the plan carries the S10 slice, its A38 row and the O09
    conformance row (with O07 recording the round-2 retirement)."""
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    assert R3_MP4.name in readme, "README's demo section must reference the round-3 record"
    for para in readme.split("\n\n"):
        for retired in ("folderchat-demo.mp4", "folderchat-demo-r2.mp4"):
            if retired in para and R3_MP4.name not in para:
                assert "retir" in para.lower(), \
                    f"README mentions the retired record {retired} outside a " \
                    f"retirement note: {para[:120]!r}"
    limits = (PROJECT_ROOT / "docs" / "KNOWN_LIMITS.md").read_text(encoding="utf-8")
    assert R3_MP4.name in limits, "KNOWN_LIMITS must reference the round-3 record"
    for para in limits.split("\n\n"):
        for retired in ("folderchat-demo.mp4", "folderchat-demo-r2.mp4"):
            if retired in para and R3_MP4.name not in para:
                assert "retir" in para.lower(), \
                    f"KNOWN_LIMITS mentions the retired record {retired} outside a " \
                    f"retirement note: {para[:120]!r}"
    ledger = (PROJECT_ROOT / "docs" / "status.md").read_text(encoding="utf-8")
    assert R3_MP4.name in ledger, "the ledger must reference the round-3 record"
    plan = (PROJECT_ROOT / "docs" / "BUILD_PLAN.md").read_text(encoding="utf-8")
    m = re.search(r"(?m)^### S10\b", plan)
    assert m, "the plan must carry the S10 slice (the round-3 demo re-record + retirement)"
    block = plan[m.start():]
    block = block.split("\n### ")[0]
    assert re.search(r"\*\*Acceptance IDs:\*\*.*A38", block), \
        "the S10 slice must own A38 (the re-record + retirement acceptance)"
    assert re.search(r"(?m)^\| A38 \|", plan), "the acceptance table must have an A38 row"
    o09 = re.search(r"(?m)^\| O09 \|.*" + re.escape(R3_MP4.name) + r".*\|$", plan)
    assert o09, "the Conformance table must have an O09 row carrying the round-3 record"
    o07 = re.search(r"(?m)^\| O07 \|.+$", plan)
    assert o07 and ("retired" in o07.group(0).lower()
                    and "O09" in o07.group(0)), \
        "O07's row must record the round-2 record's retirement and point at O09"
