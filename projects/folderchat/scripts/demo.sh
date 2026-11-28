#!/usr/bin/env bash
# S1 real demo: the issue #94 observable result, in a real browser.
#   folderchat add fixtures/corpus -> index
#   folderchat serve               -> the local web UI
#   (Chromium) ask -> streamed passages/citations -> open the source -> share
# Screenshots (phone 390x844 + desktop) and the shared-text sample land in
# docs/evidence/S1/owner/ (the O02 artifacts); the transcript in demo.log.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PHASE="$(bash "$(dirname "${BASH_SOURCE[0]}")/_phase.sh")"
echo "demo: phase=$PHASE"
if [ "$PHASE" = "PLAN_ONLY" ]; then
  echo "demo: FAIL phase is PLAN_ONLY but this is the real demo script" >&2
  exit 1
fi
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi
export FOLDERCHAT_DATA_DIR="$(mktemp -d)/folderchat-demo"
mkdir -p "$FOLDERCHAT_DATA_DIR"
LOG="${FOLDERCHAT_DEMO_LOG:-docs/evidence/S1/demo.log}"
mkdir -p "$(dirname "$LOG")"
{
  echo "== folderchat add fixtures/corpus =="
  .venv/bin/folderchat add fixtures/corpus
  echo
  echo "== folderchat serve (localhost) =="
  PORT="$("$PWD/.venv/bin/python" - <<'PY'
import socket
s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()
PY
)"
  .venv/bin/folderchat serve --port "$PORT" &
  SERVER_PID=$!
  # never leak the server: kill it however this script exits (a driver crash must
  # not leave a serve process holding the tee pipe open)
  trap 'kill "$SERVER_PID" 2>/dev/null; wait "$SERVER_PID" 2>/dev/null' EXIT
  for i in $(seq 1 60); do
    if "$PWD/.venv/bin/python" -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:$PORT/healthz',timeout=1)" 2>/dev/null; then
      break
    fi
    sleep 0.5
  done
  echo "serving on http://127.0.0.1:$PORT"
  echo
  echo "== browser demo (Chromium: ask, stream, open the source, share) =="
  FOLDERCHAT_DEMO_BASE="http://127.0.0.1:$PORT" \
    FOLDERCHAT_DEMO_OUT="$PWD/docs/evidence/S1/owner" \
    .venv/bin/python scripts/demo_web_s1.py
} 2>&1 | tee "$LOG"
echo "demo: OK (log: $LOG)"
