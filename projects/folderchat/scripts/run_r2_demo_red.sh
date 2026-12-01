#!/usr/bin/env bash
# R2-demo RED: run the A35 retirement/re-record gate against the pre-slice
# tree (main @ 3441d76, the merged #111 design pass). The S0..S7 regression
# must stay GREEN (the finished app is untouched by this slice — docs/demo/
# evidence only); the new gates must FAIL on the not-yet-replaced state: no
# round-2 record committed, the S5 record still the repo's one demo video,
# the manifest still pinning it, the standing references still describing it.
# That failure IS the issue #112 acceptance gap (the owner's Telegram
# 2026-11-30 instruction: clean up the existing e2e demo, create the new one).
# Real output + real exit codes only.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/R2-demo
mkdir -p "$EV/junit"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

{
  echo "# R2-demo RED evidence — real commands, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m fast --ignore=tests/unit/test_demo_r2.py -q'
  echo '## (the S0..S7 regression must stay green on the pre-slice tree: the app is finished;'
  echo '##  the demo slice changes no product code — the gate below is the missing deliverable)'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m fast --ignore=tests/unit/test_demo_r2.py \
  --junitxml="$EV/junit/red-regression.staging.xml" -q 2>&1 | tail -6 | tee -a "$EV/red.log"
FAST=${PIPESTATUS[0]}
echo "regression-fast exit: $FAST (expected 0: S0..S7 stay intact at R2-demo RED)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/unit/test_demo_r2.py -q' | tee -a "$EV/red.log"
echo '## (the A35 gate: the round-2 re-record + the S5-record retirement + every reference)' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/unit/test_demo_r2.py \
  --junitxml="$EV/junit/red-a35-gate.staging.xml" -q 2>&1 | tail -45 | tee -a "$EV/red.log"
GATE=${PIPESTATUS[0]}
echo "a35-gate exit: $GATE (expected non-zero: no round-2 record committed; the S5 record not yet retired; references not yet updated)" | tee -a "$EV/red.log"
mv "$EV/junit/red-regression.staging.xml" "$EV/junit/red-regression.xml" 2>/dev/null || true
mv "$EV/junit/red-a35-gate.staging.xml" "$EV/junit/red-a35-gate.xml" 2>/dev/null || true
echo "red exit: regression=$FAST gate=$GATE" | tee -a "$EV/red.log"
[ "$FAST" = 0 ] && [ "$GATE" != 0 ]
