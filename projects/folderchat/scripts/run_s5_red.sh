#!/usr/bin/env bash
# S5 RED: run the S5 conformance gate against the S4-complete tree.
# The S0..S4 regression must stay GREEN (the app still works); the new S5
# testcases must fail on the MISSING final accounting:
#   - docs/evidence/S5/conformance_report.md does not exist (no accounting
#     for A01..A26 anywhere),
#   - docs/KNOWN_LIMITS.md is the S2/S0 stub — missing the language-detection,
#     CJK, terse-question and mixed-index limits S4 measured, and the S5
#     honesty boundary,
#   - no demo video, no video manifest (A19),
#   - no license inventory committed (A18),
#   - scripts/audit_deps.py does not exist (no A18 audit gate at all).
# Real output + real exit codes only.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S5
mkdir -p "$EV/junit"
{
  echo "# S5 RED evidence — real commands, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m fast --ignore-glob="**/test_conformance.py" -q'
  echo '## (the S0..S4 regression must stay green while the S5 accounting is still missing)'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m fast --ignore-glob="**/test_conformance.py" \
  --junitxml="$EV/junit/red-regression.staging.xml" -q 2>&1 | tail -6 | tee -a "$EV/red.log"
FAST=${PIPESTATUS[0]}
echo "regression-fast exit: $FAST (expected 0: S0..S4 stay intact at S5 RED)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/unit/test_conformance.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/unit/test_conformance.py \
  --junitxml="$EV/junit/red-s5-conformance.staging.xml" -q 2>&1 | tail -30 | tee -a "$EV/red.log"
S5=${PIPESTATUS[0]}
echo "S5 conformance-gate exit: $S5 (expected non-zero: no report, no final KNOWN_LIMITS, no video, no inventory, no audit)" | tee -a "$EV/red.log"
for f in red-regression red-s5-conformance; do
  mv "$EV/junit/$f.staging.xml" "$EV/junit/$f.xml" 2>/dev/null || true
done
echo "red exit: regression=$FAST s5-gate=$S5"
[ "$FAST" = 0 ] && [ "$S5" != 0 ]
