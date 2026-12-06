#!/usr/bin/env bash
# S3 RED: run the behavioural suite against the S2 code base (no S3 behaviour yet)
# and record the real output + exit code. The S3 specs drive the real CLI surface
# (`connect`, `sync`), the incremental sync engine, the keyring credential store,
# the Gmail read adapter contracts, the label/archive EXECUTOR (S2's deferred
# work), the extended fake IMAP/HTTP contract servers and the S3 browser flow; at
# RED time every one of them fails on the missing behaviour, not on a
# collection-time import (conftest imports nothing from inboxpilot at module
# level by design).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S3
mkdir -p "$EV/junit"
{
  echo "# S3 RED evidence - real command, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m "fast or slow" --junitxml=docs/evidence/S3/junit/red.staging.xml -q'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m "fast or slow" \
  --junitxml="$EV/junit/red.staging.xml" -q 2>&1 | tee -a "$EV/red.log"
EXIT=${PIPESTATUS[0]}
echo >> "$EV/red.log"
echo "EXIT CODE: $EXIT" >> "$EV/red.log"
mv "$EV/junit/red.staging.xml" "$EV/junit/red.xml" 2>/dev/null || true
echo "red exit: $EXIT (expected non-zero: the behaviour does not exist yet)"
exit 0
