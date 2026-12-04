"""A38 — the round-3 demo re-record + retirement gate (issue #119, plan slice S10).

One demo video in the repo, the LATEST (the owner's keep-the-latest rule, the
postclip VC1 precedent): the round-2 record (docs/demo/folderchat-demo-r2.mp4,
sha256 9fe6f790..., 806649 bytes) is RETIRED once the round-3 re-record is
committed at its new path, its manifest entry superseded, and every standing
reference (README, KNOWN_LIMITS, the ledger, the plan) updated honestly. The
new record is ONE continuous real run of the round-3 UI — the calm-librarian
personality (S9): the answer and its one highlighted quote first, internals
behind the closed disclosures, every visible string from static/copy.json —
with in-run assertions, <= 15 MB 720p, compression factors computed from real
durations and disclosed on screen.

This suite carries the A38 deltas on top of the standing keep-the-latest
discipline (re-pointed from the round-2 gate, tests/unit/test_demo_r2.py):
the record must show the ROUND-3 product — the personality's own copy
asserted in-run (cross-checked against the committed static/copy.json), the
closed disclosures, the 'Where this file lives' disclosure for the Drive
location — and the driver's JUnit must be the committed record of a PASSING
run.

Each testcase fails while its deliverable is missing — that failure is the
RED evidence (docs/evidence/R3-demo/red.log) — and passes only against the
committed artifacts.
"""
from __future__ import annotations

import json
import pathlib
import xml.etree.ElementTree as ET

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
DEMO_DIR = PROJECT_ROOT / "docs" / "demo"
R3_MP4 = DEMO_DIR / "folderchat-demo-r3.mp4"
DEMO_MANIFEST = DEMO_DIR / "video_manifest.json"
COPY_JSON = PROJECT_ROOT / "src" / "folderchat" / "static" / "copy.json"
DRIVER_JUNIT = PROJECT_ROOT / "docs" / "evidence" / "R3-demo" / "junit" / "chromium-demo.xml"
DRIVER_TEST = "test_a38_r3_real_end_to_end_demo_recorded"
DRIVER_REF = f"docs/evidence/R3-demo/junit/chromium-demo.xml::{DRIVER_TEST}"
TRANSCRIPT = PROJECT_ROOT / "docs" / "evidence" / "R3-demo" / "demo-video-terminal-transcript.txt"

# the personality's own strings the driver asserts in-run (static/copy.json is
# every visible string's single source — the record must show THESE words)
PERSONALITY_COPY_REQUIRED = [
    "Ask your files. Get the quote.",
    "Ask anything about your files",
    "Every answer quotes the exact passage it came from.",
    "Interpreted as",
    "using the conversation so far",
    "How this answer was found",
    "Answer settings",
    "Where this file lives",
    "A file on this machine.",
    "In your Google Drive folder on this machine.",
    "Copied",
    "folderchat runs entirely on this machine. Your files stay on it.",
]


def _manifest() -> dict:
    if not DEMO_MANIFEST.is_file():
        pytest.fail("docs/demo/video_manifest.json is not committed — A38's "
                    "verification is the video manifest")
    return json.loads(DEMO_MANIFEST.read_text(encoding="utf-8"))


def test_a38_r3_demo_records_the_round3_personality_ui():
    """The re-record must show the round-3 product: the calm-librarian UI
    (S9) — the personality's own copy asserted in-run (each listed string
    verbatim in the committed static/copy.json), the closed disclosures, the
    'Where this file lives' disclosure carrying the Drive location."""
    doc = _manifest()
    product = str(doc.get("records", {}).get("product", ""))
    assert "round-3" in product.lower() or "round 3" in product.lower(), \
        f"the manifest must record WHICH product the video shows: {product!r}"
    assert "personality" in product.lower(), \
        "the record is the round-3 personality UI (S9) — the manifest must say so"
    assert doc.get("capture", {}).get("driver_junit") == DRIVER_REF, \
        f"the manifest must name the round-3 re-record driver's junit: {DRIVER_REF}"
    asserted = doc.get("capture", {}).get("personality_copy_asserted")
    assert isinstance(asserted, list) and len(asserted) >= 10, \
        "the manifest must list the personality copy the driver asserted in-run"
    copy_text = COPY_JSON.read_text(encoding="utf-8")
    for s in asserted:
        assert s in copy_text, \
            f"an in-run asserted string is not the personality's own copy " \
            f"(absent from static/copy.json): {s!r}"
    for s in PERSONALITY_COPY_REQUIRED:
        assert s in asserted, \
            f"the driver must assert the personality's string in-run: {s!r}"
    caps = " ".join(str(s.get("caption", "")) for s in doc.get("segments", []))
    assert "Where this file lives" in caps, \
        "a stage must show the viewer's where-disclosure opening on the Drive location"
    assert "Interpreted as" in caps, \
        "a stage must show the context-dependent follow-up with its 'Interpreted as' rewrite"
    blob = json.dumps(doc, ensure_ascii=False).lower()
    assert "disclosure" in blob, \
        "the manifest must disclose the closed-disclosures design the record shows"


def test_a38_driver_junit_records_the_passing_run():
    """The video records a PASSING run: the committed driver JUnit carries the
    round-3 re-record testcase with every in-run assertion held (no
    failure/error/skipped), and the raw terminal transcript of the same run is
    committed beside it."""
    if not DRIVER_JUNIT.is_file():
        pytest.fail("docs/evidence/R3-demo/junit/chromium-demo.xml is not committed — "
                    "the driver's JUnit is the A38 record of the PASSING run")
    try:
        tree = ET.parse(str(DRIVER_JUNIT))
    except ET.ParseError as e:
        pytest.fail(f"the driver JUnit does not parse: {e}")
        return  # unreachable (pytest.fail raises); keeps readers honest
    found = False
    for tc in tree.iter("testcase"):
        if tc.get("name") == DRIVER_TEST:
            found = True
            bad = [tag for tag in ("failure", "error", "skipped") if tc.find(tag) is not None]
            assert not bad, \
                f"the driver testcase did not pass cleanly ({bad}) — the video " \
                f"must record a PASSING run, never a re-enactment"
    assert found, f"the driver JUnit must carry the {DRIVER_TEST} testcase"
    assert TRANSCRIPT.is_file(), \
        "docs/evidence/R3-demo/demo-video-terminal-transcript.txt is not committed — " \
        "the raw terminal transcript of the recorded run is part of the A38 evidence"
    assert TRANSCRIPT.stat().st_size > 200, "the committed terminal transcript looks empty"
