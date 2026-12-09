#!/usr/bin/env bash
# S0 real setup: project venv (Python 3.11, D2) + pinned deps + editable install +
# pinned model download with size+sha256 verification (A01). Idempotent; offline-safe
# once the models are fetched.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PHASE="$(bash "$(dirname "${BASH_SOURCE[0]}")/_phase.sh")"
echo "setup: phase=$PHASE"
if [ "$PHASE" = "PLAN_ONLY" ]; then
  echo "setup: FAIL phase is PLAN_ONLY but this is the real setup script" >&2
  exit 1
fi
bash scripts/preflight.sh build
PY="${INBOXPILOT_PYTHON:-python3}"
# D2: Python 3.11 everywhere. CI provides 3.11 via actions/setup-python; the building
# host's system python is newer, so setup self-provisions 3.11 via uv when needed -
# the venv, the pins and the evidence all stay on ONE interpreter (the runner-doc
# self-provisioning pattern proven by folderchat).
py_ok() { "$1" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 11) else 1)" 2>/dev/null; }
if [ ! -x .venv/bin/python ] || ! py_ok .venv/bin/python; then
  if ! py_ok "$PY"; then
    if ! command -v uv >/dev/null 2>&1; then
      "$PY" -m pip install --quiet uv 2>/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
      export PATH="$HOME/.local/bin:$PATH"
    fi
    uv python install 3.11 >/dev/null
    PY="$(uv python find 3.11)"
  fi
  rm -rf .venv
  "$PY" -m venv .venv
fi
# I148: lock the transitive closure — every resolve below is constrained to the
# known-green set frozen from the suite-passing venv (the S0 "full closure in
# requirements.txt" pin discipline, now enforced at resolve time too).
CONSTRAINTS="$PWD/scripts/constraints.txt"
.venv/bin/pip install -c "$CONSTRAINTS" -U pip setuptools wheel >/dev/null
.venv/bin/pip install -c "$CONSTRAINTS" -r requirements.txt
.venv/bin/pip install -e . --no-deps
# every pinned role model: download once into gitignored .cache/models/ and verify
.venv/bin/python scripts/fetch_model.py
# S2: Playwright Chromium (pinned by the playwright pin in requirements.txt; the
# pinned playwright wants exactly browser revision chromium-1255) - the folderchat
# setup pattern. Browsers go to PLAYWRIGHT_BROWSERS_PATH when set (preinstalled on
# the building host); CI downloads its own copy. Two attempts with a pause - the
# browser CDN occasionally stalls mid-download and a plain retry fixes it.
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
install_playwright_ok=0
for attempt in 1 2; do
  if .venv/bin/python -m playwright install chromium; then
    install_playwright_ok=1
    break
  fi
  echo "setup: playwright install chromium failed (attempt $attempt) - retrying after 10s" >&2
  sleep 10
done
[ "$install_playwright_ok" = 1 ] || { echo "setup: playwright chromium install failed twice" >&2; exit 1; }
if command -v sudo >/dev/null 2>&1 && sudo -n true >/dev/null 2>&1; then
  sudo .venv/bin/python -m playwright install-deps chromium >/dev/null 2>&1 || true
fi
echo "setup: OK"
