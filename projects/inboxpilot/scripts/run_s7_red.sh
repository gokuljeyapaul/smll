#!/usr/bin/env bash
# S7 RED run — the honest RED for a personality rebuild (the folderchat R3 shape):
#   1. the calibration self-test MUST PASS (every seeded violation caught by its
#      expected detector + the clean control clean) — a validator that cannot
#      fail proves nothing, so its calibration is the FIRST receipt;
#   2. the SAME audit on the PRE-slice tree MUST FAIL with the real measured
#      violation count (committed with the raw output; never rounded, never
#      trimmed to look better).
# The audit half writes to a scratch dir; the receipts are copied into
# docs/evidence/S7/ (red.log, ui-audit/red-cells.json, ui-audit/red-summary.json,
# junit/ui-selftest.xml) so the GREEN run can overwrite the live audit outputs
# without touching the RED record.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S7
SCRATCH="${TMPDIR:-/opt/data/cache/scratch}/s7-red"
mkdir -p "$EV/junit" "$EV/ui-audit" "$SCRATCH"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  # the S6 trap: the ambient PLAYWRIGHT_BROWSERS_PATH can point at a tools dir
  # with NO browsers - the canonical project cache wins unconditionally
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

{
  echo "S7 RED — $(date -u +%Y-%m-%dT%H:%M:%SZ) tree=$(git rev-parse --short HEAD)"
  echo "== 1. seeded-fixture generation (byte-stable) =="
  .venv/bin/python scripts/gen_ui_selftest_fixtures.py
  echo "gen exit=$?"

  echo "== 2. ui-validate calibration self-test (must PASS: seeded defects caught, clean control clean) =="
  .venv/bin/python scripts/ui_validate.py --self-test --out "$EV"
  echo "selftest exit=$?"

  echo "== 3. ui-validate audit on the PRE-slice tree (the real violation count; must FAIL) =="
  .venv/bin/python scripts/ui_validate.py --out "$SCRATCH"
  echo "audit exit=$?"
} 2>&1 | tee "$EV/red.log"

SELF_RC=$(grep -c "selftest exit=0" "$EV/red.log")
AUDIT_RC_LINE=$(grep "audit exit=" "$EV/red.log" | tail -1)
echo "---"
echo "self-test green lines: $SELF_RC ; audit line: $AUDIT_RC_LINE"
# copy the RED audit receipts (the real count + the failing cells)
cp "$SCRATCH/ui-audit/cells.json" "$EV/ui-audit/red-cells.json"
cp "$SCRATCH/ui-audit/summary.json" "$EV/ui-audit/red-summary.json"
cp "$EV/junit/ui-selftest.staging.xml" "$EV/junit/ui-selftest.xml"
echo "RED receipts written under $EV (red.log, ui-audit/red-cells.json, ui-audit/red-summary.json, junit/ui-selftest.xml)"
