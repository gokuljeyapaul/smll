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
.venv/bin/pip install -U pip setuptools wheel >/dev/null
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e . --no-deps
# every pinned role model: download once into the gitignored .cache/models/ and verify
.venv/bin/python scripts/fetch_model.py
echo "setup: OK"
