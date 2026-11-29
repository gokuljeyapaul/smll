#!/usr/bin/env bash
# S1 RED: run the S1 behavioural contract against the S0-complete tree.
# The S0 fast regression must stay GREEN (the app still works); every S1 test
# must fail on the missing behaviour (folderchat serve does not exist: argparse
# exits 2 and its message surfaces verbatim in each failure).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S1
mkdir -p "$EV/junit"
# building-host convenience: reuse the preinstalled Playwright browsers when present
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi
{
  echo "# S1 RED evidence — real commands, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m "fast" --junitxml=docs/evidence/S1/junit/red-fast.staging.xml -q'
  echo '## (S0 regression must stay green while the S1 behaviour is still missing)'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m "fast" --junitxml="$EV/junit/red-fast.staging.xml" -q 2>&1 | tee -a "$EV/red.log"
FAST=${PIPESTATUS[0]}
echo "fast exit: $FAST (expected 0: the S0 regression stays intact at S1 RED)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/e2e/test_serve.py tests/integration/test_webapp_http.py tests/e2e/web --junitxml=docs/evidence/S1/junit/red-s1.staging.xml -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/e2e/test_serve.py tests/integration/test_webapp_http.py tests/e2e/web \
  --junitxml="$EV/junit/red-s1.staging.xml" -q 2>&1 | tee -a "$EV/red.log"
S1=${PIPESTATUS[0]}
echo "S1 exit: $S1 (expected non-zero: the web UI does not exist yet)" | tee -a "$EV/red.log"
echo "EXIT CODE: $S1" >> "$EV/red.log"
mv "$EV/junit/red-fast.staging.xml" "$EV/junit/red-fast.xml" 2>/dev/null || true
mv "$EV/junit/red-s1.staging.xml" "$EV/junit/red-s1.xml" 2>/dev/null || true
echo "red exit: $S1"
[ "$FAST" = 0 ] && [ "$S1" != 0 ]
