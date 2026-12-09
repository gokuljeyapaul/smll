"""I153 — the unused-dependency gate (issue #153).

The 2026-12-08 review found requirements.txt pinning lazy-importer==0.1.0 as
a top-level requirement while nothing in src/scripts/tests imports it — an
unused third-party package is pure supply-chain risk. The gate
(scripts/audit_unused_deps.py) sits alongside the A20 audit: every top-level
requirement must be imported somewhere, or appear in the allow-list with a
documented reason (a runtime plugin, a build tool); pins recorded under a
"transitive closure" comment are locks, exempt from the import rule.

The I153 finding, machine-checked below: lazy-importer is NOT a top-level
requirement (it was demoted into the S3 closure section) but IS a real
transitive of importlib_metadata (keyring's own transitive) — its METADATA
declares the requirement with a python_version < "3.15" marker, active on the
project's Python 3.11 — so the LOCK stays (the fresh-venv resolve report
docs/evidence/I153/resolve-report.json installs it with the top-level pin
removed; deleting the lock would leave a real transitive unpinned, the
anti-pattern the I148 constraints file exists to prevent).

Exit semantics asserted exactly (never "the command failed"), mirroring the
A20 conformance tests:
  scripts/audit_unused_deps.py                    real tree: exit 0 = CLEAN
  scripts/audit_unused_deps.py --seed-violation   control:  exit 1 = the fake
                                       unused pin TRIPPED (expected);
                                       exit 2 = the gate is broken.
"""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys

import pytest

pytestmark = pytest.mark.fast

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
GATE = PROJECT_ROOT / "scripts" / "audit_unused_deps.py"
REQUIREMENTS = PROJECT_ROOT / "requirements.txt"
CONSTRAINTS = PROJECT_ROOT / "scripts" / "constraints.txt"


def _run_gate(*args: str) -> subprocess.CompletedProcess:
    if not GATE.is_file():
        pytest.fail("the I153 unused-dependency gate is not delivered: "
                    "scripts/audit_unused_deps.py is missing")
    return subprocess.run([sys.executable, str(GATE), *args],
                          cwd=str(PROJECT_ROOT), capture_output=True,
                          text=True, timeout=300)


def test_i153_the_gate_is_clean_on_the_real_tree():
    proc = _run_gate()
    assert proc.returncode == 0, (
        f"the unused-dependency gate must be CLEAN on the real tree; "
        f"exit={proc.returncode}\n{proc.stdout[-2000:]}\n{proc.stderr[-500:]}")
    assert "audit_unused_deps: CLEAN" in proc.stdout, proc.stdout[-500:]
    assert "VIOLATIONS" not in proc.stdout


def test_i153_the_seeded_fake_unused_pin_trips_the_gate():
    """The negative control: exit 1 == the fake unused pin tripped the gate
    (expected); exit 0 = a blind gate; exit 2 = a broken gate."""
    proc = _run_gate("--seed-violation")
    assert proc.returncode == 1, (
        f"the seeded negative control must exit 1 (TRIPPED); got "
        f"{proc.returncode} — exit 0 = blind gate, exit 2 = broken gate"
        f"\n{proc.stdout[-2000:]}")
    assert "TRIPPED" in proc.stdout, proc.stdout[-800:]
    assert "acme-unused-fake-plugin" in proc.stdout, (
        "the control output must name the fake unused pin it caught")
    assert "VIOLATIONS FOUND" in proc.stdout


def test_i153_the_seeded_control_discriminates():
    """No false positives: the imported pin, the transitive-closure lock and
    the allow-listed pin must all stay UNflagged — exactly the fake unused
    pin is the violation."""
    proc = _run_gate("--seed-violation")
    violations = [ln.strip() for ln in proc.stdout.splitlines()
                  if ln.strip().startswith("- U1:")]
    assert len(violations) == 1, f"expected exactly 1 violation, got: {violations}"
    assert "acme-unused-fake-plugin" in violations[0]
    for clean in ("pytest==9.2.0", "acme-transitive-lock==1.0.0",
                  "acme-allowlisted-plugin==2.0.0"):
        assert clean not in violations[0], (
            f"the control {clean} must NOT be flagged")


def test_i153_lazy_importer_is_no_longer_a_top_level_requirement():
    """The issue's contract on the real file: the lazy-importer pin must sit
    in a transitive-closure section (a lock), never among the top-level pins;
    and the lock must survive in constraints.txt — the I148 discipline: a
    real transitive is pinned, never left to drift."""
    proc = _run_gate()
    out = proc.stdout
    top_start = out.index("top-level requirements:")
    locks_start = out.index("transitive-closure locks")
    # the top-level section lists EVERY top-level pin (imported, allow-listed
    # and flagged), so this assertion cannot pass vacuously
    top_section = out[top_start:locks_start]
    # the locks section is exactly the header + its indented pin list, up to
    # the blank line — never the violations block that follows
    locks_section = out[locks_start:out.index("\n\n", locks_start)]
    assert "lazy-importer" not in top_section, (
        "lazy-importer must not be a top-level requirement (the I153 fix "
        f"demoted it to a closure lock):\n{top_section}")
    assert "lazy-importer==0.1.0" in locks_section, (
        "the lazy-importer LOCK must stay recorded in a transitive-closure "
        "section — it is importlib_metadata's real transitive")
    constraints = CONSTRAINTS.read_text(encoding="utf-8")
    assert re.search(r"(?m)^lazy-importer==0\.1\.0\s*$", constraints), (
        "constraints.txt must keep locking lazy-importer==0.1.0 (the I148 "
        "transitive-lock discipline)")


def test_i153_the_real_transitive_need_is_machine_checked():
    """Why the pin was demoted, not deleted: importlib_metadata (keyring's
    transitive) declares 'Requires-Dist: lazy-importer>=0.1;
    python_version < \"3.15\"' — active on the project's Python 3.11. This is
    the documented need the issue's own escape hatch names ('if pip check or
    the fresh-venv resolution shows a real need, document it and allow-list
    instead')."""
    meta_dirs = sorted((PROJECT_ROOT / ".venv").glob(
        "lib/python*/site-packages/importlib_metadata-*.dist-info"))
    assert meta_dirs, ("the project venv's importlib_metadata metadata is "
                       "required for the transitive-need receipt")
    text = (meta_dirs[0] / "METADATA").read_text(encoding="utf-8")
    m = re.search(
        r'(?m)^Requires-Dist:\s*lazy-importer>=0\.1;\s*python_version < "3\.15"\s*$',
        text)
    assert m, ("importlib_metadata must still declare the lazy-importer "
               "requirement this slice documented:\n" + text[:400])
    # the marker is active on the pinned interpreter (3.11 < 3.15)
    assert sys.version_info[:2] == (3, 11), (
        "the transitive-need marker python_version < \"3.15\" is asserted "
        "active on the project's interpreter")
