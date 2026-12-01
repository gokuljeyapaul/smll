#!/usr/bin/env bash
# R2-conv RED: run the conversation-mode tests against the S5-complete tree.
# The S0..S5 regression must stay GREEN (the app still works); the new
# conversation tests must fail on the MISSING behaviour:
#   - no folderchat.conversation module (no follow-up resolver, no transient
#     conversation store with its spool/wipe/TTL semantics),
#   - no conversation limits in config/limits.yaml (unknown/missing limits are
#     refused at startup — load_limits raises),
#   - no conversation.yaml ship-rule gate (load_conversation does not exist),
#   - no thread UI / conv endpoints in the web app (no conversation turn
#     rendering, no /conv/end, no session cid),
#   - no bounded conversation window in the SLM prompt
#     (assemble_prompt takes no history),
#   - no committed conversation eval evidence (A27 requires MEASURED numbers).
# Real output + real exit codes only.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/R2-conv
mkdir -p "$EV/junit"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi
{
  echo "# R2-conv RED evidence — real commands, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m fast --ignore-glob="**/test_conversation.py" --ignore-glob="**/test_conv_eval_evidence.py" --ignore-glob="**/test_conv_window.py" -q'
  echo '## (the S0..S5 regression must stay green while conversation mode is still missing)'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m fast \
  --ignore-glob="**/test_conversation.py" --ignore-glob="**/test_conv_eval_evidence.py" \
  --ignore-glob="**/test_conv_window.py" \
  --junitxml="$EV/junit/red-regression.staging.xml" -q 2>&1 | tail -6 | tee -a "$EV/red.log"
FAST=${PIPESTATUS[0]}
echo "regression-fast exit: $FAST (expected 0: S0..S5 stay intact at R2-conv RED)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/unit/test_conversation.py tests/unit/test_conv_eval_evidence.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/unit/test_conversation.py tests/unit/test_conv_eval_evidence.py \
  --junitxml="$EV/junit/red-conv-unit.staging.xml" -q 2>&1 | tail -30 | tee -a "$EV/red.log"
UNIT=${PIPESTATUS[0]}
echo "conv-unit gate exit: $UNIT (expected non-zero: no resolver, no store, no conv limits, no eval evidence)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/negative/test_conv_window.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/negative/test_conv_window.py \
  --junitxml="$EV/junit/red-conv-window.staging.xml" -q 2>&1 | tail -12 | tee -a "$EV/red.log"
WINDOW=${PIPESTATUS[0]}
echo "conv-window gate exit: $WINDOW (expected non-zero: assemble_prompt takes no history — the bounded window is missing)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/integration/test_conv_http.py tests/e2e/test_conv_lifecycle.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/integration/test_conv_http.py tests/e2e/test_conv_lifecycle.py \
  --junitxml="$EV/junit/red-conv-http.staging.xml" -q 2>&1 | tail -20 | tee -a "$EV/red.log"
HTTP=${PIPESTATUS[0]}
echo "conv-http gate exit: $HTTP (expected non-zero: no thread UI, no cid, no /conv/end, no spool, no shutdown/TTL wipe)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/e2e/web/test_conv_ui.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/e2e/web/test_conv_ui.py \
  --junitxml="$EV/junit/red-conv-ui.staging.xml" -q 2>&1 | tail -15 | tee -a "$EV/red.log"
UI=${PIPESTATUS[0]}
echo "conv-ui gate exit: $UI (expected non-zero: the chat thread UI does not exist)" | tee -a "$EV/red.log"
for f in red-regression red-conv-unit red-conv-window red-conv-http red-conv-ui; do
  mv "$EV/junit/$f.staging.xml" "$EV/junit/$f.xml" 2>/dev/null || true
done
echo "red exit: regression=$FAST unit=$UNIT window=$WINDOW http=$HTTP ui=$UI"
[ "$FAST" = 0 ] && [ "$UNIT" != 0 ] && [ "$WINDOW" != 0 ] && [ "$HTTP" != 0 ] && [ "$UI" != 0 ]
