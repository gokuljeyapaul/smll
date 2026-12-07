#!/usr/bin/env bash
# S4 RED: run the behavioural suite against the S3 code base (no S4 behaviour yet)
# and record the real output + exit code. The S4 specs drive the injection guard
# and its engine integrations (triage/summaries/actions/drafts fail closed on
# hostile email), the committed >=30-email attack set (fixtures/attacks/), the
# hostile-thread UI flags, the label/archive proposal CLI, the A16 executor
# contracts and the S4 real-model slow rows; at RED time every one of them fails
# on the missing behaviour, not on a collection-time import (conftest imports
# nothing from inboxpilot at module level by design).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S4
mkdir -p "$EV/junit"
{
  echo "# S4 RED evidence - real command, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m "fast or slow" --junitxml=docs/evidence/S4/junit/red.staging.xml -q'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m "fast or slow" \
  --junitxml="$EV/junit/red.staging.xml" -q 2>&1 | tee -a "$EV/red.log"
EXIT=${PIPESTATUS[0]}
echo >> "$EV/red.log"
echo "EXIT CODE: $EXIT" >> "$EV/red.log"
mv "$EV/junit/red.staging.xml" "$EV/junit/red.xml" 2>/dev/null || true
echo "red exit: $EXIT (expected non-zero: the behaviour does not exist yet)"
exit 0
