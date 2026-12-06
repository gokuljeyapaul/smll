#!/usr/bin/env bash
# S0 real demo: the slice's observable result, on fixtures, offline after setup:
#   inboxpilot import fixtures/mailboxes/demo.mbox && inboxpilot triage
# prints each thread's bucket and reason from the measured-and-chosen local model.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PHASE="$(bash "$(dirname "${BASH_SOURCE[0]}")/_phase.sh")"
echo "demo: phase=$PHASE"
if [ "$PHASE" = "PLAN_ONLY" ]; then
  echo "demo: FAIL phase is PLAN_ONLY but this is the real demo script" >&2
  exit 1
fi
mkdir -p artifacts
DB=artifacts/demo.sqlite
rm -f "$DB"
.venv/bin/python -m inboxpilot import fixtures/mailboxes/demo.mbox --db "$DB"
.venv/bin/python -m inboxpilot triage --db "$DB"
echo "demo: OK"
