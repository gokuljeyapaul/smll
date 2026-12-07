#!/usr/bin/env bash
# S8 RED: run the S8 conformance gate against the S7-complete tree.
# The S0..S7 regression must stay GREEN (the app still works); the new S8
# testcases must fail on the MISSING final accounting:
#   - docs/evidence/S8/conformance_report.md does not exist (no accounting
#     for A01..A23 anywhere),
#   - docs/KNOWN_LIMITS.md does not exist (no final honest boundary),
#   - no demo video, no video manifest (A21),
#   - no license inventory committed (A20),
#   - scripts/audit_deps.py does not exist (no A20 audit gate at all).
# Real output + real exit codes only.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S8
mkdir -p "$EV/junit"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  # the S6 trap: the ambient PLAYWRIGHT_BROWSERS_PATH can point at a tools dir
  # with NO browsers - the canonical project cache wins unconditionally
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi
{
  echo "# S8 RED evidence — real commands, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ) tree=$(git rev-parse --short HEAD)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m fast --ignore-glob="**/test_conformance.py" -q'
  echo '## (the S0..S7 regression must stay green while the S8 accounting is still missing)'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m fast --ignore-glob="**/test_conformance.py" \
  --junitxml="$EV/junit/red-regression.staging.xml" -q 2>&1 | tail -6 | tee -a "$EV/red.log"
FAST=${PIPESTATUS[0]}
echo "regression-fast exit: $FAST (expected 0: S0..S7 stay intact at S8 RED)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/unit/test_conformance.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/unit/test_conformance.py \
  --junitxml="$EV/junit/red-s8-conformance.staging.xml" -q 2>&1 | tail -40 | tee -a "$EV/red.log"
S8=${PIPESTATUS[0]}
echo "S8 conformance-gate exit: $S8 (expected non-zero: no report, no KNOWN_LIMITS, no video, no inventory, no audit)" | tee -a "$EV/red.log"
for f in red-regression red-s8-conformance; do
  mv "$EV/junit/$f.staging.xml" "$EV/junit/$f.xml" 2>/dev/null || true
done
echo "red exit: regression=$FAST s8-gate=$S8"
[ "$FAST" = 0 ] && [ "$S8" != 0 ]
