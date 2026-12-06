#!/usr/bin/env bash
# S2 RED: run the behavioural suite against the S1 code base (no S2 behaviour yet)
# and record the real output + exit code. The S2 specs drive the real CLI surface
# (`draft`, `approvals`, `approve`, `serve`), the S2 eval gold, the fake IMAP
# server contract, the no-send audit and the A10 browser flow; at RED time every
# one of them fails on the missing behaviour, not on a collection-time import
# (conftest imports nothing from inboxpilot at module level by design).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S2
mkdir -p "$EV/junit"
{
  echo "# S2 RED evidence - real command, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m "fast or slow" --junitxml=docs/evidence/S2/junit/red.staging.xml -q'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m "fast or slow" \
  --junitxml="$EV/junit/red.staging.xml" -q 2>&1 | tee -a "$EV/red.log"
EXIT=${PIPESTATUS[0]}
echo >> "$EV/red.log"
echo "EXIT CODE: $EXIT" >> "$EV/red.log"
mv "$EV/junit/red.staging.xml" "$EV/junit/red.xml" 2>/dev/null || true
echo "red exit: $EXIT (expected non-zero: the behaviour does not exist yet)"
exit 0
