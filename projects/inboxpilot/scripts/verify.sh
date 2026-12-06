#!/usr/bin/env bash
# S0 real verify: plan lint + evidence integrity (verify_evidence.py: every PASS
# backed by a passing JUnit testcase; the current slice's summary source_digest must
# match the working tree; PLAN_ONLY may claim no PASS).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PHASE="$(bash "$(dirname "${BASH_SOURCE[0]}")/_phase.sh")"
echo "verify: phase=$PHASE"
if [ "$PHASE" = "PLAN_ONLY" ]; then
  echo "verify: FAIL phase is PLAN_ONLY but this is the real verify script" >&2
  exit 1
fi
python3 scripts/plan_lint.py
python3 scripts/verify_evidence.py
echo "verify: OK"
