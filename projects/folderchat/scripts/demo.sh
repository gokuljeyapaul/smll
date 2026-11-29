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
  # The server's output goes to a file, NOT this tee pipe: uvicorn/torch spawn
  # helper processes that inherit stdout and would hold the pipe open after
  # the server dies, so the pipeline never EOFs (observed twice as a hang
  # until something SIGTERMed it, "demo exit=143", after the flows completed).
  .venv/bin/folderchat serve --port "$PORT" \
    > "$(dirname "$LOG")/demo-server.log" 2>&1 &
  SERVER_PID=$!
  # never leak the server: TERM, a bounded wait, then KILL however this script
  # exits (a driver crash must not leave a serve process running). NOTE: no
  # group-kill — a group kill on a possibly-reaped pid can hit an innocent
  # recycled process group (the second "demo exit=143" happened with one).
  trap 'set +e; kill "$SERVER_PID" 2>/dev/null; for i in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$SERVER_PID" 2>/dev/null || break; sleep 1; done; kill -9 "$SERVER_PID" 2>/dev/null; wait "$SERVER_PID" 2>/dev/null; echo "demo: server stopped (exit trap)"' EXIT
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
PIPE_RC=$?
echo "demo: pipeline rc=$PIPE_RC (server stop via exit trap; log: $LOG)"
[ "$PIPE_RC" = 0 ] || exit "$PIPE_RC"
echo "demo: OK (log: $LOG)"
