#!/usr/bin/env python3
"""S5 negative controls (expected == observed).

Exit semantics, written down: exit 0 == every control RAN and the outcome was
exactly the expected one; a control does not pass because a command failed —
it passes when the specific failure it exists to catch was caught, with the
exact expected shape. Used by scripts/run_s5_final_evidence.sh (negative.log).

Probes:
  1. audit-seeded-control   scripts/audit_deps.py --seed-violation must exit 1
                            (every detector class TRIPPED: D1 pin, D2 license,
                            D3a telemetry dep, D3b remote origin, D4 pin shape,
                            D4 cached bytes). exit 0 = the audit is blind;
                            exit 2 = a detector failed to trip — both are
                            real failures of the gate, not of the probe.
  2. audit-real-clean       scripts/audit_deps.py (the real tree) must exit 0
                            and print the CLEAN verdict — the positive twin
                            that pins the seeded control to reality.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PY = sys.executable
failures = 0


def control(name: str, expected: str, observed: str) -> None:
    global failures
    ok = expected == observed
    if not ok:
        failures += 1
    print(f"-- {name}: EXPECTED {expected} | OBSERVED {observed} | {'PASS' if ok else 'FAIL'}")


def run_audit(extra: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([PY, str(ROOT / "scripts" / "audit_deps.py"), *extra],
                          cwd=str(ROOT), capture_output=True, text=True, timeout=600)


print("audit-seeded-control: running scripts/audit_deps.py --seed-violation")
seeded = run_audit(["--seed-violation"])
control("audit-seeded-control exit code", "1", str(seeded.returncode))
detail = ("every detector class tripped" in seeded.stdout,
          "VIOLATIONS FOUND" in seeded.stdout)
control("audit-seeded-control verdict line", "True|True", "|".join(str(d) for d in detail))

print("audit-real-clean: running scripts/audit_deps.py (the real tree)")
real = run_audit([])
control("audit-real-clean exit code", "0", str(real.returncode))
control("audit-real-clean verdict line", "True", str("audit_deps: CLEAN" in real.stdout))

print()
if failures:
    print(f"s5_negative_probes: {failures} control(s) FAILED")
    sys.exit(1)
print("s5_negative_probes: every control ran and tripped exactly as expected")
sys.exit(0)
