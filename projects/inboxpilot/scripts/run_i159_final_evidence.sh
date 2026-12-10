#!/usr/bin/env bash
# I159 final evidence run - the proven stage-marker pattern (idempotent; each
# stage stamps .cache/evidence-stages/I159/<stage> and is skipped when green).
# Produces everything docs/evidence/I159/ needs. The long engine benches run
# SEPARATELY (scripts/run_i159_bench.sh with checkpoint/resume; junit captured
# at measurement time) - this script consumes their promoted records.
# ORDER MATTERS: the ship rule decides the manifest, so every later stage runs
# against the FINAL measured state.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/I159
STAMP=.cache/evidence-stages/I159
PY=.venv/bin/python
mkdir -p "$EV/junit" "$EV/eval" "$STAMP" artifacts
FORCE="${INBOXPILOT_FORCE:-0}"

stage() { [ "$FORCE" = "1" ] && return 0; [ -f "$STAMP/$1" ] && return 1; return 0; }
mark() { date -u +%Y-%m-%dT%H:%M:%SZ > "$STAMP/$1"; }

echo "I159 final evidence: host context cpu.max=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo '?') loadavg=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo '?')"

if stage lint; then
  echo "== lint: ruff + mypy (fresh caches) == " | tee -a "$EV/green.log"
  .venv/bin/ruff check --no-cache src tests scripts/gen_fixtures.py scripts/fetch_model.py \
    scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_model_selection.py \
    scripts/gen_s0_summary.py scripts/gen_versions.py scripts/gen_s1_ship_rule.py \
    scripts/gen_s1_selection.py scripts/gen_s1_summary.py scripts/gen_s2_ship_rule.py \
    scripts/gen_s2_selection.py scripts/gen_s2_summary.py scripts/gen_owner_samples.py \
    scripts/gen_s7_summary.py scripts/ui_validate.py scripts/gen_ui_selftest_fixtures.py \
    scripts/gen_fair_split.py scripts/fair_corpus_needs_reply.py scripts/fair_corpus_action.py \
    scripts/fair_corpus_waiting.py scripts/fair_corpus_fyi.py scripts/fair_corpus_newsletter.py \
    scripts/fair_corpus_promotion.py scripts/nli_faithfulness.py scripts/agreement_check.py \
    scripts/gen_i158_templated_nli.py scripts/gen_i158_ship_rule.py scripts/gen_i158_selection.py \
    scripts/gen_i158_summary.py scripts/gen_i159_split.py scripts/gen_i159_ship_rule.py \
    scripts/gen_i159_summary.py \
    2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  .venv/bin/mypy --no-incremental --cache-dir="${TMPDIR:-/tmp}/inboxpilot-mypy-cache" 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  echo "ruff=$RUFF mypy=$MYPY" | tee -a "$EV/green.log"
fi

# ---- the measured records must exist (the bench runs separately) ----
for f in unconstrained_control grammar_s0_subset dev_model_rows threshold_tuning \
         triage_cascade_eval attack_cascade ship_rule_i159; do
  if [ ! -f "$EV/eval/$f.json" ]; then
    echo "I159: MISSING measured record $EV/eval/$f.json - run scripts/run_i159_bench.sh first" | tee -a "$EV/green.log"
    exit 1
  fi
done

if stage ship-rule; then
  echo "== apply the ship rule BY MACHINE (flips the manifest only if it says so) == " | tee -a "$EV/green.log"
  $PY scripts/gen_i159_ship_rule.py 2>&1 | tee -a "$EV/green.log"
  SR=${PIPESTATUS[0]}
  [ "$SR" = 0 ] && mark ship-rule
  echo "ship-rule exit=$SR" | tee -a "$EV/green.log"
fi

if stage ship-junit; then
  echo "== the I159 ship-rule junit (the manifest/verdict agreement) == " | tee -a "$EV/green.log"
  INBOXPILOT_RUN_BENCH=1 $PY -m pytest tests/bench/test_i159_bench.py -k "ship_rule or schema_validity_over_s0" \
    --junitxml="$EV/junit/bench-i159-ship.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  BJ=${PIPESTATUS[0]}
  if [ "$BJ" = 0 ] && ! grep -q "<skipped" "$EV/junit/bench-i159-ship.staging.xml"; then
    mv "$EV/junit/bench-i159-ship.staging.xml" "$EV/junit/bench-i159-ship.xml" && mark ship-junit
  else
    echo "ship-junit FAILED (exit=$BJ) - not promoted" | tee -a "$EV/green.log"
  fi
fi

if stage fast; then
  echo "== pytest fast (no model inference) == " | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast" --junitxml="$EV/junit/host-fast.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host-fast.staging.xml" "$EV/junit/host-fast.xml" && mark fast
  echo "fast exit=$FAST" | tee -a "$EV/green.log"
fi

if stage negative; then
  echo "== negative controls (expected refusals) == " | tee "$EV/negative.log"
  $PY -m inboxpilot import /nonexistent-folder-xyz/inbox.mbox >/tmp/i159neg1.out 2>/tmp/i159neg1.err; OBS1=$?
  echo "-- import /nonexistent-folder-xyz/inbox.mbox  EXPECTED exit=1  OBSERVED exit=$OBS1" | tee -a "$EV/negative.log"
  cat /tmp/i159neg1.err | tee -a "$EV/negative.log"
  $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -3 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  [ "$OBS1" = 1 ] && [ "$NEG" = 0 ] && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  echo "negative exit=$NEG" | tee -a "$EV/negative.log"
fi

if stage slow; then
  echo "== pytest slow (real pinned models, the CI subset per D1) == " | tee -a "$EV/green.log"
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
  echo "== demo: the SHIPPED product path (whatever the manifest's default now is) == " | tee "$EV/demo.log"
  DB=artifacts/i159-demo.sqlite; rm -f "$DB"
  $PY -m inboxpilot import fixtures/mailboxes/demo.mbox --db "$DB" 2>&1 | tee -a "$EV/demo.log"
  D1=${PIPESTATUS[0]}
  $PY -m inboxpilot triage --db "$DB" 2>&1 | tail -3 | tee -a "$EV/demo.log"
  D2=${PIPESTATUS[0]}
  $PY -m inboxpilot import fixtures/mailboxes/fair_split.mbox --db "$DB" 2>&1 | tail -1 | tee -a "$EV/demo.log"
  D3=${PIPESTATUS[0]}
  [ "$D1" = 0 ] && [ "$D2" = 0 ] && [ "$D3" = 0 ] && mark demo
  echo "demo exits: import=$D1 triage=$D2 import-fair-split=$D3" | tee -a "$EV/demo.log"
fi

if stage e2e; then
  echo "== e2e: the flows via the test-suite e2e == " | tee "$EV/e2e.log"
  $PY -m pytest tests/e2e tests/integration -m "fast" --junitxml="$EV/junit/e2e.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/e2e.log"
  E2E=${PIPESTATUS[0]}
  [ "$E2E" = 0 ] && mv "$EV/junit/e2e.staging.xml" "$EV/junit/e2e.xml" && mark e2e
  echo "e2e exit=$E2E" | tee -a "$EV/e2e.log"
fi

if stage versions; then
  echo "== versions.json (dependency closure + model metadata) == " | tee -a "$EV/green.log"
  $PY scripts/gen_versions.py --slice I159 2>&1 | tee -a "$EV/green.log"
  V=${PIPESTATUS[0]}
  [ "$V" = 0 ] && mark versions
fi

if stage summary; then
  echo "== summary.json (digest-matched; requires the ledger flip first) == " | tee -a "$EV/green.log"
  $PY scripts/gen_i159_summary.py 2>&1 | tee -a "$EV/green.log"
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
  echo "verify plan_lint=$PL verify_evidence=$VE" | tee -a "$EV/green.log"
fi

echo "I159 final evidence COMPLETE (all stages green: $(ls "$STAMP" | tr '\n' ' '))"
