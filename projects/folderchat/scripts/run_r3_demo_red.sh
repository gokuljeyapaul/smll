#!/usr/bin/env bash
# R3-demo RED: run the A38 re-record/retirement gate against the pre-slice
# tree (main @ 363b161, the merged S9 personality pass). The S0..R3-ui
# regression must stay GREEN (the finished app is untouched by this slice —
# docs/demo/ + evidence only); the new gate must FAIL on the
# not-yet-replaced state: no round-3 record committed, the R2 record still
# the repo's one demo video, the manifest still pinning it, the standing
# references still describing it. That failure IS the issue #119 acceptance
# gap (A38: "the R2 record is retired the same way the S5 record was").
# Real output + real exit codes only.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/R3-demo
mkdir -p "$EV/junit"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

{
  echo "# R3-demo RED evidence — real commands, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m fast --ignore=tests/unit/test_demo_r3.py -q'
  echo '## (the S0..R3-ui regression must stay green on the pre-slice tree: the app is'
  echo '##  finished; the demo slice changes no product code — the gate below is the'
  echo '##  missing deliverable)'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m fast --ignore=tests/unit/test_demo_r3.py \
  --junitxml="$EV/junit/red-regression.staging.xml" -q 2>&1 | tail -6 | tee -a "$EV/red.log"
FAST=${PIPESTATUS[0]}
echo "regression-fast exit: $FAST (expected 0: S0..R3-ui stay intact at R3-demo RED)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/unit/test_demo_r3.py -q' | tee -a "$EV/red.log"
echo '## (the A38 gate: the round-3 re-record + the R2-record retirement + the personality record)' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/unit/test_demo_r3.py \
  --junitxml="$EV/junit/red-a38-gate.staging.xml" -q 2>&1 | tail -25 | tee -a "$EV/red.log"
GATE=${PIPESTATUS[0]}
echo "a38-gate exit: $GATE (expected non-zero: no round-3 record committed; the R2 record not yet retired; references not yet updated)" | tee -a "$EV/red.log"
mv "$EV/junit/red-regression.staging.xml" "$EV/junit/red-regression.xml" 2>/dev/null || true
mv "$EV/junit/red-a38-gate.staging.xml" "$EV/junit/red-a38-gate.xml" 2>/dev/null || true
echo "red exit: regression=$FAST gate=$GATE" | tee -a "$EV/red.log"
[ "$FAST" = 0 ] && [ "$GATE" != 0 ]
