#!/usr/bin/env python3
"""R3-demo negative controls — the A38/keep-the-latest gates must TRIP when
their guarantees are violated (expected == observed; the tree is restored and
byte-verified after every seeded failure).

Probes (each prints EXPECTED/OBSERVED and counts):
  1. seeded tampered manifest:  the manifest's sha256 no longer matches the
     committed video bytes -> the A19/A35 manifest-agreement gate must fail;
  2. seeded second video:      a stray second .mp4 in docs/demo/ (the retired
     round-2 file name) -> the keep-the-latest gate (exactly one video, the
     latest) must fail;
  3. seeded dropped supersedes: the retirement record removed from the
     manifest -> the honest-retirement gate must fail.

Exit 0 == every seeded violation was CAUGHT by its gate and the tree was
restored byte-identical (verified against the pre-seed bytes). Exit 1 == a
gate failed to trip (a blind gate) or the restore left a diff — both real
failures.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PY = str(ROOT / ".venv" / "bin" / "python")
MANIFEST = ROOT / "docs" / "demo" / "video_manifest.json"
SEED_MP4 = ROOT / "docs" / "demo" / "folderchat-demo-r2.mp4"  # the retired name

results: list[tuple[str, bool, str]] = []


def run_gate(test: str) -> int:
    p = subprocess.run([PY, "-m", "pytest", f"tests/unit/test_demo_r2.py::{test}",
                        "-q", "--no-header"], cwd=str(ROOT), capture_output=True,
                       text=True, timeout=300)
    return p.returncode


def seed_restore_gates(note: str, seed, test: str) -> None:
    """Seed a violation, expect the gate to trip (exit 1), restore, verify."""
    import hashlib
    before = hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
    backup = MANIFEST.read_bytes()
    ok = False
    obs = ""
    try:
        seed()
        rc = run_gate(test)
        obs = f"exit={rc}"
        ok = rc != 0
    finally:
        MANIFEST.write_bytes(backup)
        if SEED_MP4.exists():
            SEED_MP4.unlink()
    # byte-identical to the PRE-SEED state (not vs HEAD: the evidence run may
    # legitimately hold uncommitted regenerated artifacts)
    import hashlib
    after = hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
    clean = (after == before) and not SEED_MP4.exists()
    results.append((note, ok and clean, f"{obs}; tree restored byte-identical={clean}"))
    print(f"  {'TRIPPED' if ok else 'BLIND GATE'}: {note} ({obs}); "
          f"tree restored byte-identical to the pre-seed state: {clean}")


def main() -> int:
    print("== R3-demo negative controls (expected == observed; PASS=*** the gate bits) ==")
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))

    def tamper_sha() -> None:
        d = json.loads(MANIFEST.read_text(encoding="utf-8"))
        d["sha256"] = "0" * 64
        MANIFEST.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")

    seed_restore_gates(
        "tampered manifest sha256 -> the manifest-agreement gate must fail",
        tamper_sha, "test_a35_r2_demo_committed_under_budget_with_manifest")

    def seed_second_video() -> None:
        # a stray 'second demo' with the retired round-2 name, byte-different
        SEED_MP4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 1024)

    seed_restore_gates(
        "a second .mp4 in docs/demo (the retired round-2 name) -> the keep-the-latest gate must fail",
        seed_second_video, "test_retirement_one_demo_video_in_the_repo_latest_only")

    def drop_supersedes() -> None:
        d = json.loads(MANIFEST.read_text(encoding="utf-8"))
        d.pop("supersedes", None)
        MANIFEST.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")

    seed_restore_gates(
        "the supersedes retirement record dropped -> the honest-retirement gate must fail",
        drop_supersedes, "test_retirement_recorded_honestly_in_the_manifest")

    # the untampered gates must PASS on the real tree (the contrast arm)
    rc = run_gate("test_a35_r2_demo_committed_under_budget_with_manifest")
    results.append(("the untampered manifest-agreement gate PASSES on the real tree",
                    rc == 0, f"exit={rc}"))
    print(f"  {'PASS' if rc == 0 else 'UNEXPECTED'}: the untampered gate on the real "
          f"tree (exit={rc})")
    print(f"manifest sha256 pinned: {doc.get('sha256', '')[:16]}… (verified above by the gate)")

    bad = [name for name, ok, _ in results if not ok]
    for name, ok, obs in results:
        print(f"  control: {'PASS' if ok else 'FAIL'} — {name} ({obs})")
    print(f"r3_demo_negative_probes: {len(results) - len(bad)}/{len(results)} controls OK")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
