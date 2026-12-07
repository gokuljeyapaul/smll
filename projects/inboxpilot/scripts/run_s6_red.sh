#!/usr/bin/env bash
# S6 RED: run the behavioural suite against the S5 code base (no S6 behaviour
# yet) and record the real output + exit code. The S6 specs drive:
#  * A18 the daily briefing over the store - the three sections (Needs your
#    reply, Deadlines, Waiting on others) with thread references in the CLI
#    text/JSON and real links in the UI, Share copying the plain text (read
#    back from the clipboard), every visible flag (hostile threads, language
#    notices, untriaged threads), the corrections feeding the buckets, and
#    D4 (the briefing proposes and executes nothing);
#  * A19 the offline posture - after sync, triage/summary/actions/draft/the
#    briefing/the doctor run under a fully cut network (in-process guard AND
#    a CLI-subprocess guard: provably zero socket creations), no mail content
#    in the logs (audit table, stderr, doctor lines), no telemetry, and the
#    outbound-import audit confining network-capable imports to the approved
#    fetch/UI surfaces.
# At RED time every missing behaviour fails per-test (the CLI refuses the
# briefing command rc 2, /briefing 404s, the per-test find_spec/hasattr
# asserts fire) - never a collection-time import (conftest imports nothing
# from inboxpilot at module level by design).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S6
mkdir -p "$EV/junit"
# the project's browser cache (the building-host session may carry an
# unrelated PLAYWRIGHT_BROWSERS_PATH whose chromium is absent - pin the
# known-good cache the way scripts/test.sh does, so the web rows fail on
# the missing behaviour, never on a browser-launch environment error)
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi
{
  echo "# S6 RED evidence - real command, real output, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '## $ .venv/bin/python -m pytest tests -m "fast or slow" --junitxml=docs/evidence/S6/junit/red.staging.xml -q'
} > "$EV/red.log"
.venv/bin/python -m pytest tests -m "fast or slow" \
  --junitxml="$EV/junit/red.staging.xml" -q 2>&1 | tee -a "$EV/red.log"
EXIT=${PIPESTATUS[0]}
echo >> "$EV/red.log"
echo "EXIT CODE: $EXIT" >> "$EV/red.log"
mv "$EV/junit/red.staging.xml" "$EV/junit/red.xml" 2>/dev/null || true
echo "red exit: $EXIT (expected non-zero: the behaviour does not exist yet)"
exit 0
