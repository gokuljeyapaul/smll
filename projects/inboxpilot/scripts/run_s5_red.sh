#!/usr/bin/env bash
# S5 RED: run the behavioural suite against the S4 code base (no S5 behaviour
# yet) and record the real output + exit code. The S5 specs drive the language
# policy surface: script detection for every D5 candidate (incl. the Hindi vs
# Marathi Devanagari disambiguation and the unknown-script fail-closed 'und'),
# the schema-validated config/languages.yaml policy (machine-written statuses,
# hand edits refused), the engines' per-language behaviour (native triage
# reasons; drafts in the sender's language when enabled, else English with the
# VISIBLE UNSUPPORTED_LANGUAGE notice; the SLM never asked in a disabled
# language), the committed multilingual fixture + gold (rng-free, the existing
# fixtures' bytes preserved), the CLI/UI visibility and the fail-closed negative
# controls; at RED time every one of them fails on the missing behaviour, not
# on a collection-time import (conftest imports nothing from inboxpilot at
# module level by design).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S5
mkdir -p "$EV/junit"
{
  echo "# S5 RED evidence - real command, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m "fast or slow" --junitxml=docs/evidence/S5/junit/red.staging.xml -q'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m "fast or slow" \
  --junitxml="$EV/junit/red.staging.xml" -q 2>&1 | tee -a "$EV/red.log"
EXIT=${PIPESTATUS[0]}
echo >> "$EV/red.log"
echo "EXIT CODE: $EXIT" >> "$EV/red.log"
mv "$EV/junit/red.staging.xml" "$EV/junit/red.xml" 2>/dev/null || true
echo "red exit: $EXIT (expected non-zero: the behaviour does not exist yet)"
exit 0
