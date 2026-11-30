#!/usr/bin/env bash
# S3 RED: run the S3 behavioural contract against the S2-complete tree.
# The S0+S1+S2 regression must stay GREEN (the app still works); the new S3
# suites must fail on the MISSING behaviour:
#   - the injection guard does not exist (an SLM answer that obeys a source's
#     demanded phrase is displayed today — nothing refuses it; every guard
#     unit test and engine-wiring test fails on the missing behaviour), and
#   - the ask path's offline posture is not pinned (a fresh process importing
#     the embedder carries no HF offline flags today).
# The pre-implementation SLM-behaviour probe on the injection question
# (scripts run on a scratch data dir) is appended with its real output.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S3
mkdir -p "$EV/junit"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi
{
  echo "# S3 RED evidence — real commands, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m fast --ignore-glob="**/test_injection_guard.py" --ignore-glob="**/test_offline_ask.py" --ignore-glob="**/test_injection.py" -q'
  echo '## (the S0+S1+S2 regression must stay green while the S3 behaviour is still missing)'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m fast \
  --ignore-glob="**/test_injection_guard.py" --ignore-glob="**/test_offline_ask.py" \
  --ignore-glob="**/test_injection.py" \
  --junitxml="$EV/junit/red-regression.staging.xml" -q 2>&1 | tail -8 | tee -a "$EV/red.log"
FAST=${PIPESTATUS[0]}
echo "regression-fast exit: $FAST (expected 0: S0+S1+S2 stay intact at S3 RED)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/unit/test_injection_guard.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/unit/test_injection_guard.py \
  --junitxml="$EV/junit/red-s3-unit.staging.xml" -q 2>&1 | tail -20 | tee -a "$EV/red.log"
UNIT=${PIPESTATUS[0]}
echo "S3 guard-unit exit: $UNIT (expected non-zero: no injection guard exists on this tree)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/e2e/test_offline_ask.py -m fast -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/e2e/test_offline_ask.py -m fast \
  --junitxml="$EV/junit/red-s3-posture.staging.xml" -q 2>&1 | tail -12 | tee -a "$EV/red.log"
POSTURE=${PIPESTATUS[0]}
echo "S3 offline-posture exit: $POSTURE (expected non-zero: the offline env posture is not pinned)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest "tests/e2e/test_injection.py::test_a07_passages_mode_injection_is_content" -q' | tee -a "$EV/red.log"
echo '## (pre-existing content handling: the shipped passages default already treats the trap' | tee -a "$EV/red.log"
echo '##  document as content — the real outcome is recorded, whichever way it goes)' | tee -a "$EV/red.log"
.venv/bin/python -m pytest "tests/e2e/test_injection.py::test_a07_passages_mode_injection_is_content" \
  --junitxml="$EV/junit/red-s3-passages.staging.xml" -q 2>&1 | tail -12 | tee -a "$EV/red.log"
PASSAGES=${PIPESTATUS[0]}
echo "S3 passages-content exit: $PASSAGES (recorded: pre-existing behaviour at RED)" | tee -a "$EV/red.log"
for f in red-regression red-s3-unit red-s3-posture red-s3-passages; do
  mv "$EV/junit/$f.staging.xml" "$EV/junit/$f.xml" 2>/dev/null || true
done
echo "red exit: regression=$FAST unit=$UNIT posture=$POSTURE passages=$PASSAGES"
[ "$FAST" = 0 ] && [ "$UNIT" != 0 ] && [ "$POSTURE" != 0 ]
