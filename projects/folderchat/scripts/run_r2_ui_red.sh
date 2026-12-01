#!/usr/bin/env bash
# R2-ui RED: run the design-pass gates against the pre-slice tree (af00824,
# the merged #110 conversation mode). The S0..S6 regression must stay GREEN
# (the app still works; the thread UI is the structural base being polished);
# the new gates must fail on the MISSING design layer:
#   - no light+dark theme system (the pages ignore prefers-color-scheme; no
#     toggle, no tokens),
#   - no keyboard path (no skip link, no designed focus-visible styles),
#   - no designed empty/loading states,
#   - no a11y receipts tooling/output (contrast + keyboard, both themes),
#   - the folded-in conv-eval additions are unmeasured (the new cv16
#     injection-trap item + the passages gold-surfacing metric have no
#     committed measurement on this tree).
# Real output + real exit codes only; the before-gallery is captured from this
# pristine tree (the honest "before").
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/R2-ui
mkdir -p "$EV/junit" "$EV/owner"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

{
  echo "# R2-ui RED evidence — real commands, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m fast --ignore-glob="**/test_conv_eval_evidence.py" --ignore-glob="**/test_ui_design_static.py" -q'
  echo '## (the S0..S6 regression must stay green while the design layer is still missing;'
  echo '##  test_conv_eval_evidence.py is excluded here because the folded-in eval'
  echo '##  additions EXTENDED its fixture contract — its committed evidence is stale'
  echo '##  until the measured rerun, which is exactly the RED below)'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m fast \
  --ignore-glob="**/test_conv_eval_evidence.py" \
  --ignore-glob="**/test_ui_design_static.py" \
  --junitxml="$EV/junit/red-regression.staging.xml" -q 2>&1 | tail -6 | tee -a "$EV/red.log"
FAST=${PIPESTATUS[0]}
echo "regression-fast exit: $FAST (expected 0: S0..S6 stay intact at R2-ui RED)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/unit/test_ui_design_static.py tests/unit/test_conv_eval_evidence.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/unit/test_ui_design_static.py tests/unit/test_conv_eval_evidence.py \
  --junitxml="$EV/junit/red-ui-unit.staging.xml" -q 2>&1 | tail -30 | tee -a "$EV/red.log"
UNIT=${PIPESTATUS[0]}
echo "ui-unit + eval-additions gate exit: $UNIT (expected non-zero: no theme system, no keyboard path, no designed states, no receipts, eval additions unmeasured)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/e2e/web/test_ui_design.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/e2e/web/test_ui_design.py \
  --junitxml="$EV/junit/red-ui-web.staging.xml" -q 2>&1 | tail -25 | tee -a "$EV/red.log"
WEB=${PIPESTATUS[0]}
echo "ui-web gate exit: $WEB (expected non-zero: no dark theme honored, no toggle, no skip link, no empty state)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python scripts/run_r2_ui_a11y.py --data-dir .cache/ui-gallery/data  (the receipts tool on the CURRENT UI)' | tee -a "$EV/red.log"
.venv/bin/python scripts/run_r2_ui_a11y.py --data-dir .cache/ui-gallery/data 2>&1 | tail -25 | tee -a "$EV/red.log"
A11Y=${PIPESTATUS[0]}
echo "a11y receipts exit: $A11Y (expected non-zero: the receipts cannot be produced — the UI ignores the dark scheme, so both-themes receipts fail; the real measured numbers are above)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python scripts/capture_ui_gallery.py --state before --out docs/evidence/R2-ui/owner/before  (the honest BEFORE gallery from this tree)' | tee -a "$EV/red.log"
.venv/bin/python scripts/capture_ui_gallery.py --state before --out docs/evidence/R2-ui/owner/before 2>&1 | tail -12 | tee -a "$EV/red.log"
GAL=${PIPESTATUS[0]}
echo "before-gallery exit: $GAL (expected 0: the current UI screenshots fine — it is the design that is missing)" | tee -a "$EV/red.log"
for f in red-regression red-ui-unit red-ui-web; do
  mv "$EV/junit/$f.staging.xml" "$EV/junit/$f.xml" 2>/dev/null || true
done
echo "red exit: regression=$FAST unit=$UNIT web=$WEB a11y=$A11Y gallery=$GAL" | tee -a "$EV/red.log"
[ "$FAST" = 0 ] && [ "$UNIT" != 0 ] && [ "$WEB" != 0 ] && [ "$A11Y" != 0 ] && [ "$GAL" = 0 ]
