#!/usr/bin/env bash
# S0 real setup: project venv + pinned deps + editable install + pinned model download
# with size+sha256 verification (A01). Idempotent; offline-safe once models are fetched.
# S1 adds: Playwright Chromium for the web e2e (D2/D6; the first web-platform slice).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PHASE="$(bash "$(dirname "${BASH_SOURCE[0]}")/_phase.sh")"
echo "setup: phase=$PHASE"
if [ "$PHASE" = "PLAN_ONLY" ]; then
  echo "setup: FAIL phase is PLAN_ONLY but this is the real setup script" >&2
  exit 1
fi
bash scripts/preflight.sh build
PY="${FOLDERCHAT_PYTHON:-python3}"
if [ ! -x .venv/bin/python ]; then "$PY" -m venv .venv; fi
.venv/bin/pip install -U pip setuptools wheel >/dev/null
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e . --no-deps
# every pinned role model: download once into gitignored .cache/models/ and verify
.venv/bin/python scripts/fetch_model.py
# S1: Playwright Chromium (pinned by the playwright pin in requirements.txt; the
# pinned playwright wants exactly browser revision chromium-1255). Browsers go to
# PLAYWRIGHT_BROWSERS_PATH when set (preinstalled on the building host); CI
# downloads its own copy. Two attempts with a pause — the browser CDN occasionally
# stalls mid-download (the #58 roulette pattern), and a plain retry fixes it.
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
install_playwright_ok=0
for attempt in 1 2; do
  if .venv/bin/python -m playwright install chromium; then
    install_playwright_ok=1
    break
  fi
  echo "setup: playwright install chromium failed (attempt $attempt) — retrying after 10s" >&2
  sleep 10
done
[ "$install_playwright_ok" = 1 ] || { echo "setup: playwright chromium install failed twice" >&2; exit 1; }
# chromium system deps on a fresh CI runner (best effort; the building host already
# has them and runs as a non-root user without sudo)
if command -v sudo >/dev/null 2>&1 && sudo -n true >/dev/null 2>&1; then
  sudo .venv/bin/python -m playwright install-deps chromium >/dev/null 2>&1 || true
fi
echo "setup: OK"
