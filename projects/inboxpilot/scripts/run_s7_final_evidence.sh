#!/usr/bin/env bash
# S7 final evidence run - the proven stage-marker pattern (idempotent; each stage
# stamps .cache/evidence-stages/S7/<stage> and is skipped when already green).
# Produces everything docs/evidence/S7/ needs: green.log, junit/*.xml (incl. the
# web split the verifier's platform-token rule needs), negative.log, e2e.log,
# demo.log, versions.json, summary.json, the ui-validate receipts (the
# calibration junit + the zero-violation audit junit + cells.json + selftest.json)
# and the O05 owner gallery (before/after, from the PASSING run). Re-run any
# time; INBOXPILOT_FORCE=1 redoes from scratch.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S7
STAMP=.cache/evidence-stages/S7
PY=.venv/bin/python
mkdir -p "$EV/junit" "$EV/ui-audit" "$STAMP" artifacts
FORCE="${INBOXPILOT_FORCE:-0}"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  # the S6 trap: the ambient PLAYWRIGHT_BROWSERS_PATH can point at a tools dir
  # with NO browsers - the canonical project cache wins unconditionally
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

stage() { [ "$FORCE" = "1" ] && return 0; [ -f "$STAMP/$1" ] && return 1; return 0; }
mark() { date -u +%Y-%m-%dT%H:%M:%SZ > "$STAMP/$1"; }

echo "S7 final evidence: host context cpu.max=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo '?') loadavg=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo '?')"

if stage lint; then
  echo "== lint: ruff + mypy (fresh caches) == " | tee -a "$EV/green.log"
  .venv/bin/ruff check --no-cache src tests scripts/gen_fixtures.py scripts/fetch_model.py \
    scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_model_selection.py \
    scripts/gen_s0_summary.py scripts/gen_versions.py scripts/gen_s1_ship_rule.py \
    scripts/gen_s1_selection.py scripts/gen_s1_summary.py scripts/gen_s2_ship_rule.py \
    scripts/gen_s2_selection.py scripts/gen_s2_summary.py scripts/gen_owner_samples.py \
    scripts/gen_s3_summary.py scripts/gen_attacks.py scripts/gen_s4_ship_rule.py \
    scripts/gen_s4_summary.py scripts/gen_s4_attack_report.py scripts/gen_multilingual.py \
    scripts/gen_s5_ship_rule.py scripts/gen_s5_summary.py scripts/gen_s6_summary.py \
    scripts/gen_s7_summary.py scripts/ui_validate.py scripts/gen_ui_selftest_fixtures.py 2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  .venv/bin/mypy --no-incremental --cache-dir="${TMPDIR:-/tmp}/inboxpilot-mypy-cache" 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  echo "ruff=$RUFF mypy=$MYPY" | tee -a "$EV/green.log"
fi

if stage ui-selftest; then
  echo "== ui-validate calibration self-test (seeded defects caught, clean control clean) == " | tee "$EV/ui-selftest.log"
  $PY scripts/ui_validate.py --self-test --out "$EV" 2>&1 | tee -a "$EV/ui-selftest.log"
  ST=${PIPESTATUS[0]}
  [ "$ST" = 0 ] && mv "$EV/junit/ui-selftest.staging.xml" "$EV/junit/ui-selftest.xml" && mark ui-selftest
  echo "selftest exit=$ST" | tee -a "$EV/ui-selftest.log"
fi

if stage ui-audit; then
  echo "== ui-validate audit: every screen x state x viewport x theme, zero violations required == " | tee "$EV/ui-audit.log"
  $PY scripts/ui_validate.py --out "$EV" --gallery "$EV/owner" 2>&1 | tee -a "$EV/ui-audit.log"
  UA=${PIPESTATUS[0]}
  [ "$UA" = 0 ] && mv "$EV/junit/chromium-ui-validate.staging.xml" "$EV/junit/chromium-ui-validate.xml" && mark ui-audit
  echo "audit exit=$UA (0 violations required; the junit promotes only on green)" | tee -a "$EV/ui-audit.log"
fi

if stage fast; then
  echo "== pytest fast (no model inference; includes the browser flows) == " | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast" --junitxml="$EV/junit/host-fast.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host-fast.staging.xml" "$EV/junit/host-fast.xml" && mark fast
  echo "fast exit=$FAST" | tee -a "$EV/green.log"
fi

if stage negative; then
  echo "== negative controls (seeded violations prove the fail-closed guards; a control passes when observed exit == expected) == " | tee "$EV/negative.log"
  $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -3 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  [ "$NEG" = 0 ] && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  echo "negative exit=$NEG (junit promoted only when the seeded violations are all caught)" | tee -a "$EV/negative.log"
fi

if stage slow; then
  echo "== pytest slow (real pinned model: the S0-S5 regression rows) == " | tee -a "$EV/green.log"
  echo "loadavg before slow: $(cut -d' ' -f1-3 /proc/loadavg)" | tee -a "$EV/green.log"
  $PY -m pytest tests -m "slow" --junitxml="$EV/junit/host-slow.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  SLOW=${PIPESTATUS[0]}
  [ "$SLOW" = 0 ] && mv "$EV/junit/host-slow.staging.xml" "$EV/junit/host-slow.xml" && mark slow
  echo "slow exit=$SLOW" | tee -a "$EV/green.log"
fi

if stage host-junit; then
  echo "== pytest fast+slow (the host JUnit for summary.json) == " | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast or slow" --junitxml="$EV/junit/host.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  HOST=${PIPESTATUS[0]}
  [ "$HOST" = 0 ] && mv "$EV/junit/host.staging.xml" "$EV/junit/host.xml" && mark host-junit
  echo "host exit=$HOST" | tee -a "$EV/green.log"
fi

if stage demo; then
  echo "== demo: the slice's observable result (every screen follows the personality; the validator receipts) == " | tee "$EV/demo.log"
  bash scripts/demo.sh 2>&1 | tee -a "$EV/demo.log"
  D=${PIPESTATUS[0]}
  [ "$D" = 0 ] && mark demo
  echo "demo exit=$D" | tee -a "$EV/demo.log"
fi

if stage e2e; then
  echo "== e2e: the S7 flows via the test-suite e2e (CLI + the browser flows) == " | tee "$EV/e2e.log"
  $PY -m pytest tests/e2e tests/integration -m "fast" --ignore=tests/e2e/web \
    --junitxml="$EV/junit/e2e.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/e2e.log"
  E2E=${PIPESTATUS[0]}
  [ "$E2E" = 0 ] && mv "$EV/junit/e2e.staging.xml" "$EV/junit/e2e.xml"
  $PY -m pytest tests/e2e/web -m "fast" --junitxml="$EV/junit/web.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/e2e.log"
  WEB=${PIPESTATUS[0]}
  if [ "$E2E" = 0 ] && [ "$WEB" = 0 ] && [ -f "$EV/junit/web.staging.xml" ] && ! grep -q "<skipped" "$EV/junit/web.staging.xml"; then
    mv "$EV/junit/web.staging.xml" "$EV/junit/web.xml" && mark e2e
  fi
  echo "e2e exit=$E2E web exit=$WEB" | tee -a "$EV/e2e.log"
fi

if stage versions; then
  echo "== versions.json (dependency closure + model metadata from the GGUF bytes) == " | tee -a "$EV/green.log"
  $PY scripts/gen_versions.py --slice S7 2>&1 | tee -a "$EV/green.log"
  V=${PIPESTATUS[0]}
  [ "$V" = 0 ] && mark versions
fi

if stage summary; then
  echo "== summary.json (digest-matched; requires the ledger flip first) == " | tee -a "$EV/green.log"
  $PY scripts/gen_s7_summary.py 2>&1 | tee -a "$EV/green.log"
  SU=${PIPESTATUS[0]}
  [ "$SU" = 0 ] && mark summary
fi

if stage verify; then
  echo "== verify: plan lint + evidence integrity == " | tee -a "$EV/green.log"
  python3 scripts/plan_lint.py 2>&1 | tail -2 | tee -a "$EV/green.log"
  PL=${PIPESTATUS[0]}
  python3 scripts/verify_evidence.py 2>&1 | tail -2 | tee -a "$EV/green.log"
  VE=${PIPESTATUS[0]}
  [ "$PL" = 0 ] && [ "$VE" = 0 ] && mark verify
  echo "verify exits: plan_lint=$PL verify_evidence=$VE" | tee -a "$EV/green.log"
fi

echo "S7 final evidence run complete. Unmarked stages:"
for s in lint ui-selftest ui-audit fast negative slow host-junit demo e2e versions summary verify; do
  [ -f "$STAMP/$s" ] || echo "  UNMARKED: $s"
done
exit 0
