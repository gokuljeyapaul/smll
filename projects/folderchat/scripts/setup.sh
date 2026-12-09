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
# The pinned dependencies (numpy 2.5.x et al.) and ALL committed evidence
# standardize on Python >= 3.13 (the evidence ran on 3.13.5). CI's runner may
# provide an older system python, so setup self-provisions 3.13 via uv when
# needed - the venv, pins and evidence stay on ONE interpreter everywhere.
# (Reinstated from S0's branch: a merge resolution on the S1 branch had kept
# the Playwright additions below but dropped this block - CI's 3.11 then died
# resolving numpy==2.5.5, run 46205626028.)
py_ok() { "$1" -c "import sys; sys.exit(0 if sys.version_info >= (3, 13) else 1)" 2>/dev/null; }
if [ ! -x .venv/bin/python ] || ! py_ok .venv/bin/python; then
  if ! py_ok "$PY"; then
    if ! command -v uv >/dev/null 2>&1; then
      "$PY" -m pip install --quiet uv 2>/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
      export PATH="$HOME/.local/bin:$PATH"
    fi
    uv python install 3.13 >/dev/null
    PY="$(uv python find 3.13)"
  fi
  rm -rf .venv
  "$PY" -m venv .venv
fi
# I148: lock the transitive closure — every resolve below is constrained to the
# known-green set frozen from the suite-passing venv (the opentelemetry-api
# lesson applied to the whole closure; see scripts/constraints.txt provenance).
CONSTRAINTS="$PWD/scripts/constraints.txt"
.venv/bin/pip install -c "$CONSTRAINTS" -U pip setuptools wheel >/dev/null
.venv/bin/pip install -c "$CONSTRAINTS" -r requirements.txt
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
