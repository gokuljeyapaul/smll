#!/usr/bin/env bash
# S1 real demo: the slice's observable result, on fixtures, offline after setup:
#   inboxpilot import fixtures/mailboxes/demo.mbox && inboxpilot triage &&
#   inboxpilot thread 7 && inboxpilot actions && inboxpilot correct 1 --bucket newsletter
# shows a faithful summary and extracted actions with resolved dates from the
# measured-and-chosen engines, and a correction changing later triage.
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
.venv/bin/python -m inboxpilot thread 7 --db "$DB"
.venv/bin/python -m inboxpilot actions --db "$DB"
.venv/bin/python -m inboxpilot correct 1 --bucket newsletter --db "$DB"
echo "demo: OK"
