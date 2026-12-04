#!/usr/bin/env bash
# R3-ui RED: run ui-validate's full profile against the PRE-SLICE tree (the
# merged #115 R2-demo state at main c4aa341). The validator and its calibration
# fixtures are committed first (the tooling), then the audit runs while the
# implementation is still the R2 UI — the honest RED:
#   - the calibration self-test PASSES (the validator catches every seeded
#     violation; a validator that cannot fail proves nothing),
#   - the audit itself FAILS with the R2-ui defects it was calibrated on:
#     internal notes in the default view (docs/evidence paths, UNSUPPORTED_,
#     env var names, raw paths), banned words in the visible chrome (mode,
#     measured, opt-in, chunks), the ?ui-state= hook absent, copy.json absent
#     (every visible string's single source), the ui-build kit absent (no
#     tokens.css; app.css full of colour literals), the raw native file
#     input, the broken table headers, the visible share dump after an ask.
# Real output + real exit codes only. Run from the project root on the
# pre-slice tree (the tooling commit checked out).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/R3-ui
PY=.venv/bin/python
mkdir -p "$EV/junit"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

{
  echo "# R3-ui RED evidence — real commands, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python scripts/ui_validate.py --self-test --out docs/evidence/R3-ui'
  echo '## (the calibration MUST pass first: the validator catches seeded violations)'
} > "$EV/red.log"
"$PY" scripts/ui_validate.py --self-test --out "$EV" 2>&1 | tee -a "$EV/red.log"
SELFTEST=${PIPESTATUS[0]}
echo "self-test exit: $SELFTEST (expected 0: the validator CAN fail — every seeded violation caught)" \
  | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python scripts/ui_validate.py --out docs/evidence/R3-ui' \
  | tee -a "$EV/red.log"
echo '## (the full profile on the CURRENT, pre-slice tree — expected NON-ZERO)' \
  | tee -a "$EV/red.log"
"$PY" scripts/ui_validate.py --out "$EV" 2>&1 | tee -a "$EV/red.log"
AUDIT=${PIPESTATUS[0]}
echo "audit exit: $AUDIT (expected non-zero: the R2-ui defects + the missing kit, hook and copy file)" \
  | tee -a "$EV/red.log"
# the RED junit keeps red-prefixed names (the other slices' convention): a
# RED run must never own the final-name receipts the summary computes PASS
# from — run_r3_ui_final_evidence.sh moves the green staging files there
for f in ui-selftest chromium-ui-validate; do
  mv "$EV/junit/$f.staging.xml" "$EV/junit/red-$f.xml" 2>/dev/null || true
done
echo "red exit: selftest=$SELFTEST audit=$AUDIT" | tee -a "$EV/red.log"
[ "$SELFTEST" = 0 ] && [ "$AUDIT" != 0 ]
