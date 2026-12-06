#!/usr/bin/env bash
# S0 real test suite: ruff (fresh cache), mypy with caching DISABLED (--no-incremental
# + cache to scratch: the stale .mypy_cache lesson from folderchat - a stale cache hid
# a real failure), then pytest fast+slow with JUnit (two-pass: stage first, promote
# only after green). 'bench' (the full ~600-message eval + candidate bench) runs on the
# building host only, via scripts/run_s0_final_evidence.sh.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PHASE="$(bash "$(dirname "${BASH_SOURCE[0]}")/_phase.sh")"
echo "test: phase=$PHASE"
if [ "$PHASE" = "PLAN_ONLY" ]; then
  echo "test: FAIL phase is PLAN_ONLY but this is the real test script" >&2
  exit 1
fi
.venv/bin/ruff check --no-cache src tests scripts/gen_fixtures.py scripts/fetch_model.py \
  scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_model_selection.py \
  scripts/gen_s0_summary.py scripts/gen_versions.py scripts/run_triage_eval.py
.venv/bin/mypy --no-incremental --cache-dir="${TMPDIR:-/tmp}/inboxpilot-mypy-cache"
EV="${INBOXPILOT_EVIDENCE_DIR:-docs/evidence/S0}"
mkdir -p "$EV/junit"
.venv/bin/python -m pytest tests -m "fast or slow" \
  --junitxml="$EV/junit/host.staging.xml" -q
mv "$EV/junit/host.staging.xml" "$EV/junit/host.xml"
echo "test: OK"
