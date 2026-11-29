#!/usr/bin/env bash
# S2 RED: run the S2 behavioural contract against the S1-complete tree.
# The S0+S1 regression must stay GREEN (the app still works); every S2 test
# must fail on the missing Drive behaviour (`folderchat drive …` does not
# exist: argparse exits 2 and its message surfaces verbatim; the web Drive
# surface is absent; the share renderer has no synced-Drive location).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S2
mkdir -p "$EV/junit"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi
{
  echo "# S2 RED evidence — real commands, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m fast --ignore-glob="**/test_drive_*.py" -q'
  echo '## (the S0+S1 regression must stay green while the S2 behaviour is still missing)'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m fast --ignore-glob="**/test_drive_*.py" \
  --junitxml="$EV/junit/red-regression.staging.xml" -q 2>&1 | tee -a "$EV/red.log"
FAST=${PIPESTATUS[0]}
echo "regression-fast exit: $FAST (expected 0: S0+S1 stay intact at S2 RED)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/unit/test_drive_share.py tests/unit/test_drive_sync.py tests/unit/test_drive_contract.py tests/unit/test_drive_audit.py tests/unit/test_drive_connect.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/unit/test_drive_share.py tests/unit/test_drive_sync.py \
  tests/unit/test_drive_contract.py tests/unit/test_drive_audit.py tests/unit/test_drive_connect.py \
  --junitxml="$EV/junit/red-s2-unit.staging.xml" -q 2>&1 | tail -25 | tee -a "$EV/red.log"
UNIT=${PIPESTATUS[0]}
echo "S2 unit exit: $UNIT (expected non-zero: the Drive capability is missing)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/e2e/test_drive_cli.py tests/integration/test_drive_web.py tests/e2e/web/test_drive_flows.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/e2e/test_drive_cli.py tests/integration/test_drive_web.py \
  tests/e2e/web/test_drive_flows.py \
  --junitxml="$EV/junit/red-s2-e2e.staging.xml" -q 2>&1 | tail -25 | tee -a "$EV/red.log"
E2E=${PIPESTATUS[0]}
echo "S2 e2e exit: $E2E (expected non-zero: no Drive CLI, no Drive web surface)" | tee -a "$EV/red.log"
echo "EXIT CODE: $E2E" >> "$EV/red.log"
for f in red-regression red-s2-unit red-s2-e2e; do
  mv "$EV/junit/$f.staging.xml" "$EV/junit/$f.xml" 2>/dev/null || true
done
echo "red exit: unit=$UNIT e2e=$E2E"
[ "$FAST" = 0 ] && [ "$UNIT" != 0 ] && [ "$E2E" != 0 ]
