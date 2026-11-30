#!/usr/bin/env bash
# S4 RED: run the S4 behavioural contract against the S3-complete tree.
# The S0..S3 regression must stay GREEN (the app still works); the new S4
# suites must fail on the MISSING behaviour:
#   - config/languages.yaml carries no language schema, no measured per-language
#     eval records and no enablement rule (every config test fails),
#   - there is no language detection and no UNSUPPORTED_LANGUAGE gate on the ask
#     path (every detection/gate test fails; a Japanese question is answered
#     with plain passages today, no notice),
#   - the pinned model's per-language capability is not measured anywhere (the
#     committed-eval tests fail on the missing evidence),
#   - `folderchat languages` does not exist (argparse exit 2).
# Real output + real exit codes only.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S4
mkdir -p "$EV/junit"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi
{
  echo "# S4 RED evidence — real commands, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m fast --ignore-glob="**/test_languages.py" -q'
  echo '## (the S0..S3 regression must stay green while the S4 behaviour is still missing)'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m fast --ignore-glob="**/test_languages.py" \
  --junitxml="$EV/junit/red-regression.staging.xml" -q 2>&1 | tail -8 | tee -a "$EV/red.log"
FAST=${PIPESTATUS[0]}
echo "regression-fast exit: $FAST (expected 0: S0..S3 stay intact at S4 RED)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/unit/test_languages.py -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/unit/test_languages.py \
  --junitxml="$EV/junit/red-s4-unit.staging.xml" -q 2>&1 | tail -25 | tee -a "$EV/red.log"
UNIT=${PIPESTATUS[0]}
echo "S4 languages-unit exit: $UNIT (expected non-zero: no language schema, no detection, no gate, no measured evals on this tree)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/e2e/test_language_ask.py -k "not sse" -q' | tee -a "$EV/red.log"
echo '## (real index + real CLI; the es flow is recorded whichever way it goes today)' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/e2e/test_language_ask.py -k "not sse" \
  --junitxml="$EV/junit/red-s4-cli.staging.xml" -q 2>&1 | tail -25 | tee -a "$EV/red.log"
CLI=${PIPESTATUS[0]}
echo "S4 language-CLI exit: $CLI (expected non-zero: no gate on ask, no languages subcommand)" | tee -a "$EV/red.log"
echo >> "$EV/red.log"
echo '## $ .venv/bin/python -m pytest tests/e2e/test_language_ask.py -k "sse" -q' | tee -a "$EV/red.log"
.venv/bin/python -m pytest tests/e2e/test_language_ask.py -k "sse" \
  --junitxml="$EV/junit/red-s4-sse.staging.xml" -q 2>&1 | tail -15 | tee -a "$EV/red.log"
SSE=${PIPESTATUS[0]}
echo "S4 language-SSE exit: $SSE (expected non-zero: the SSE stream carries no refusal notice today)" | tee -a "$EV/red.log"
for f in red-regression red-s4-unit red-s4-cli red-s4-sse; do
  mv "$EV/junit/$f.staging.xml" "$EV/junit/$f.xml" 2>/dev/null || true
done
echo "red exit: regression=$FAST unit=$UNIT cli=$CLI sse=$SSE"
[ "$FAST" = 0 ] && [ "$UNIT" != 0 ] && [ "$CLI" != 0 ] && [ "$SSE" != 0 ]
