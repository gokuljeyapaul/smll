#!/usr/bin/env bash
# S2 final evidence run - the proven stage-marker pattern (idempotent; each stage
# stamps .cache/evidence-stages/S2/<stage> and is skipped when already green).
# Produces everything docs/evidence/S2/ needs: green.log, junit/*.xml, negative.log,
# e2e.log, demo.log, eval/*.json, versions.json, model_selection.md, summary.json.
# Re-run any time; INBOXPILOT_FORCE=1 redoes from scratch.
#
# ORDER MATTERS: the S2 bench runs FIRST - it decides the S2 ship rule and
# rewrites the manifest (default_draft_engine) via scripts/gen_s2_ship_rule.py -
# so every later stage (suites, demo, docs) runs against the FINAL measured state.
# Candidates run one at a time, SEQUENTIAL at the product default (4 threads) - the
# folderchat run-4 lesson. The bench is killed at a checkpoint when the 15-min
# loadavg exceeds 20 and resumed when quiet (the S1 lesson); loadavg is recorded
# per run. Exit semantics: a stage expected to refuse bad input records
# expected-vs-observed exit codes in negative.log (a control passes when
# observed == expected).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S2
STAMP=.cache/evidence-stages/S2
PY=.venv/bin/python
mkdir -p "$EV/junit" "$EV/eval" "$STAMP" artifacts
FORCE="${INBOXPILOT_FORCE:-0}"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

stage() { [ "$FORCE" = "1" ] && return 0; [ -f "$STAMP/$1" ] && return 1; return 0; }
mark() { date -u +%Y-%m-%dT%H:%M:%SZ > "$STAMP/$1"; }

echo "S2 final evidence: host context cpu.max=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo '?') loadavg=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo '?')"

if stage lint; then
  echo "== lint: ruff + mypy (fresh caches) == " | tee -a "$EV/green.log"
  .venv/bin/ruff check --no-cache src tests scripts/gen_fixtures.py scripts/fetch_model.py \
    scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_model_selection.py \
    scripts/gen_s0_summary.py scripts/gen_versions.py scripts/gen_s1_ship_rule.py \
    scripts/gen_s1_selection.py scripts/gen_s1_summary.py scripts/gen_s2_ship_rule.py \
    scripts/gen_s2_selection.py scripts/gen_s2_summary.py scripts/gen_owner_samples.py 2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  .venv/bin/mypy --no-incremental --cache-dir="${TMPDIR:-/tmp}/inboxpilot-mypy-cache" 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  echo "ruff=$RUFF mypy=$MYPY" | tee -a "$EV/green.log"
fi

# ---- THE BENCH FIRST (it decides the shipped state everything else runs against) ----
AGENT=$($PY -c "import json;print(json.load(open('scripts/model_manifest.json'))['roles']['agent']['name'])")
BENCH_CANDS="${INBOXPILOT_BENCH_CANDIDATES:-baseline $AGENT}"
for c in $BENCH_CANDS; do
  if [ -f "$EV/junit/bench-s2-$c.xml" ] && [ -f "$EV/eval/s2_$c.json" ]; then
    echo "-- S2 candidate $c already measured (promoted junit + eval json) - skipped" | tee -a "$EV/green.log"
    continue
  fi
  echo "-- S2 bench candidate $c: measuring (sequential, 4 threads) $(date -u +%H:%M:%S) loadavg=$(cut -d' ' -f1-3 /proc/loadavg)" | tee -a "$EV/green.log"
  INBOXPILOT_RUN_BENCH=1 INBOXPILOT_BENCH_THREADS=4 \
    $PY -m pytest "tests/bench/test_s2_bench.py::test_s2_eval[$c]" \
    --junitxml="$EV/junit/bench-s2-$c.staging.xml" -q -s \
    > "$EV/bench-s2-$c.log" 2>&1
  RC=$?
  if [ "$RC" = 0 ] && [ -f "$EV/junit/bench-s2-$c.staging.xml" ] && ! grep -q "<skipped" "$EV/junit/bench-s2-$c.staging.xml"; then
    mv "$EV/junit/bench-s2-$c.staging.xml" "$EV/junit/bench-s2-$c.xml"
    tail -3 "$EV/bench-s2-$c.log" | tee -a "$EV/green.log"
  else
    echo "S2 bench candidate $c FAILED (exit=$RC) - see $EV/bench-s2-$c.log" | tee -a "$EV/green.log"
    tail -30 "$EV/bench-s2-$c.log" | tee -a "$EV/green.log"
  fi
done

if stage s2-ship-rule; then
  echo "== apply the plan's ship rule to the measured S2 numbers (rewrites the manifest) ==" | tee -a "$EV/green.log"
  $PY scripts/gen_s2_ship_rule.py 2>&1 | tee -a "$EV/green.log"
  SR=${PIPESTATUS[0]}
  [ "$SR" = 0 ] && mark s2-ship-rule
  echo "s2-ship-rule exit=$SR" | tee -a "$EV/green.log"
fi

if stage s2-ship-junit; then
  echo "== S2 bench junit: ship rule + throughput consistency over the records ==" | tee -a "$EV/green.log"
  INBOXPILOT_RUN_BENCH=1 $PY -m pytest tests/bench/test_s2_bench.py -k "ship_rule or throughput" \
    --junitxml="$EV/junit/bench-s2-ship.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  BJ=${PIPESTATUS[0]}
  if [ "$BJ" = 0 ] && [ -f "$EV/junit/bench-s2-ship.staging.xml" ] && ! grep -q "<skipped" "$EV/junit/bench-s2-ship.staging.xml"; then
    mv "$EV/junit/bench-s2-ship.staging.xml" "$EV/junit/bench-s2-ship.xml" && mark s2-ship-junit
  else
    echo "s2-ship-junit FAILED (exit=$BJ) - not promoted" | tee -a "$EV/green.log"
  fi
fi

# ---- the suites, against the FINAL measured manifest ----
if stage fast; then
  echo "== pytest fast (no model inference; includes the A10 Playwright flows) ==" | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast" --junitxml="$EV/junit/host-fast.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host-fast.staging.xml" "$EV/junit/host-fast.xml" && mark fast
  echo "fast exit=$FAST" | tee -a "$EV/green.log"
fi

if stage negative; then
  echo "== negative controls (expected refusals; a control passes when observed exit == expected) ==" | tee "$EV/negative.log"
  rm -rf /tmp/inboxpilot-s2-neg-db; DB=/tmp/inboxpilot-s2-neg-db/empty.sqlite
  $PY -m inboxpilot import fixtures/mailboxes/demo.mbox --db "$DB" >/dev/null 2>&1
  $PY -m inboxpilot draft --db "$DB" >/tmp/s2neg1.out 2>/tmp/s2neg1.err; OBS1=$?
  echo "-- draft (nothing triaged yet)  EXPECTED exit=1  OBSERVED exit=$OBS1" | tee -a "$EV/negative.log"
  cat /tmp/s2neg1.err | tee -a "$EV/negative.log"
  $PY -m inboxpilot triage --db "$DB" >/dev/null 2>&1
  $PY -m inboxpilot approve 999 --db "$DB" >/tmp/s2neg2.out 2>/tmp/s2neg2.err; OBS2=$?
  echo "-- approve 999 (unknown id)  EXPECTED exit=1  OBSERVED exit=$OBS2" | tee -a "$EV/negative.log"
  cat /tmp/s2neg2.err | tee -a "$EV/negative.log"
  $PY -m inboxpilot approve --db "$DB" >/tmp/s2neg3.out 2>/tmp/s2neg3.err; OBS3=$?
  echo "-- approve (no ids, no --all)  EXPECTED exit=1  OBSERVED exit=$OBS3" | tee -a "$EV/negative.log"
  cat /tmp/s2neg3.err | tee -a "$EV/negative.log"
  $PY -m inboxpilot draft --db "$DB" >/dev/null 2>&1
  $PY - <<'EOF'
import sqlite3, sys
c = sqlite3.connect("/tmp/inboxpilot-s2-neg-db/empty.sqlite")
c.executescript("DELETE FROM messages; DELETE FROM threads;")
c.commit()
EOF
  $PY -m inboxpilot draft --db "$DB" >/tmp/s2neg4.out 2>/tmp/s2neg4.err; OBS4=$?
  echo "-- draft (empty store)  EXPECTED exit=1  OBSERVED exit=$OBS4" | tee -a "$EV/negative.log"
  cat /tmp/s2neg4.err | tee -a "$EV/negative.log"
  $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -3 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  [ "$OBS1" = 1 ] && [ "$OBS2" = 1 ] && [ "$OBS3" = 1 ] && [ "$OBS4" = 1 ] && [ "$NEG" = 0 ] \
    && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  echo "negative exit=$NEG (junit promoted only if all observed==expected)" | tee -a "$EV/negative.log"
fi

if stage slow; then
  echo "== pytest slow (real pinned model, CI subset per D1) ==" | tee -a "$EV/green.log"
  $PY -m pytest tests -m "slow" --junitxml="$EV/junit/host-slow.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  SLOW=${PIPESTATUS[0]}
  [ "$SLOW" = 0 ] && mv "$EV/junit/host-slow.staging.xml" "$EV/junit/host-slow.xml" && mark slow
  echo "slow exit=$SLOW" | tee -a "$EV/green.log"
fi

if stage host-junit; then
  echo "== pytest fast+slow (the host JUnit for summary.json) ==" | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast or slow" --junitxml="$EV/junit/host.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  HOST=${PIPESTATUS[0]}
  [ "$HOST" = 0 ] && mv "$EV/junit/host.staging.xml" "$EV/junit/host.xml" && mark host-junit
  echo "host exit=$HOST" | tee -a "$EV/green.log"
fi

if stage demo; then
  echo "== demo: the slice's observable result (offline after setup; the fake IMAP server via the test) ==" | tee "$EV/demo.log"
  DB=artifacts/s2-demo.sqlite; rm -f "$DB"
  $PY -m inboxpilot import fixtures/mailboxes/demo.mbox --db "$DB" 2>&1 | tee -a "$EV/demo.log"
  D1=${PIPESTATUS[0]}
  $PY -m inboxpilot triage --db "$DB" 2>&1 | tee -a "$EV/demo.log"
  D2=${PIPESTATUS[0]}
  $PY -m inboxpilot draft --db "$DB" 2>&1 | tee -a "$EV/demo.log"
  D3=${PIPESTATUS[0]}
  $PY -m inboxpilot approvals --db "$DB" 2>&1 | tee -a "$EV/demo.log"
  D4=${PIPESTATUS[0]}
  $PY -m inboxpilot approve --all --dry-run --db "$DB" 2>&1 | tee -a "$EV/demo.log"
  D5=${PIPESTATUS[0]}
  $PY -m pytest tests/integration/test_s2_imap.py -m fast -q 2>&1 | tail -2 | tee -a "$EV/demo.log"
  D6=${PIPESTATUS[0]}
  [ "$D1" = 0 ] && [ "$D2" = 0 ] && [ "$D3" = 0 ] && [ "$D4" = 0 ] && [ "$D5" = 0 ] && [ "$D6" = 0 ] && mark demo
  echo "demo exits: import=$D1 triage=$D2 draft=$D3 approvals=$D4 dryrun=$D5 imap_integration=$D6" | tee -a "$EV/demo.log"
fi

if stage e2e; then
  echo "== e2e: the S2 flows via the test-suite e2e (CLI + the A10 browser flow) ==" | tee "$EV/e2e.log"
  $PY -m pytest tests/e2e tests/integration -m "fast" --ignore=tests/e2e/web \
    --junitxml="$EV/junit/e2e.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/e2e.log"
  E2E=${PIPESTATUS[0]}
  [ "$E2E" = 0 ] && mv "$EV/junit/e2e.staging.xml" "$EV/junit/e2e.xml"
  # the A10 browser (web-platform) flow gets its own JUnit at a path carrying the
  # platform token - verify_evidence.py requires web-platform PASS refs to name it
  $PY -m pytest tests/e2e/web -m "fast" --junitxml="$EV/junit/web.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/e2e.log"
  WEB=${PIPESTATUS[0]}
  if [ "$E2E" = 0 ] && [ "$WEB" = 0 ] && [ -f "$EV/junit/web.staging.xml" ] && ! grep -q "<skipped" "$EV/junit/web.staging.xml"; then
    mv "$EV/junit/web.staging.xml" "$EV/junit/web.xml" && mark e2e
  fi
  echo "e2e exit=$E2E web exit=$WEB" | tee -a "$EV/e2e.log"
fi

if stage versions; then
  echo "== versions.json (dependency closure + model metadata from the GGUF bytes) ==" | tee -a "$EV/green.log"
  $PY scripts/gen_versions.py --slice S2 2>&1 | tee -a "$EV/green.log"
  V=${PIPESTATUS[0]}
  [ "$V" = 0 ] && mark versions
fi

if stage owner-samples; then
  echo "== O02 owner samples (blind pairs, English + one Indian language) ==" | tee -a "$EV/green.log"
  $PY scripts/gen_owner_samples.py 2>&1 | tee -a "$EV/green.log"
  OS_RC=${PIPESTATUS[0]}
  [ "$OS_RC" = 0 ] && mark owner-samples
fi

if stage model-selection; then
  echo "== model_selection.md (the published S2 numbers) ==" | tee -a "$EV/green.log"
  $PY scripts/gen_s2_selection.py 2>&1 | tee -a "$EV/green.log"
  MS=${PIPESTATUS[0]}
  [ "$MS" = 0 ] && mark model-selection
fi

if stage summary; then
  echo "== summary.json (digest-matched; requires the ledger flip first) ==" | tee -a "$EV/green.log"
  $PY scripts/gen_s2_summary.py 2>&1 | tee -a "$EV/green.log"
  SU=${PIPESTATUS[0]}
  [ "$SU" = 0 ] && mark summary
fi

if stage verify; then
  echo "== verify: plan lint + evidence integrity ==" | tee -a "$EV/green.log"
  python3 scripts/plan_lint.py 2>&1 | tail -2 | tee -a "$EV/green.log"
  PL=${PIPESTATUS[0]}
  python3 scripts/verify_evidence.py 2>&1 | tail -2 | tee -a "$EV/green.log"
  VE=${PIPESTATUS[0]}
  [ "$PL" = 0 ] && [ "$VE" = 0 ] && mark verify
  echo "verify exits: plan_lint=$PL verify_evidence=$VE" | tee -a "$EV/green.log"
fi

echo "S2 final evidence run complete. Unmarked stages:"
for s in lint s2-ship-rule s2-ship-junit fast negative slow host-junit demo e2e versions owner-samples model-selection summary verify; do
  [ -f "$STAMP/$s" ] || echo "  UNMARKED: $s"
done
echo "(bench candidates: run separately per candidate via INBOXPILOT_BENCH_CANDIDATES; promoted junit+json stages are skipped above)"
exit 0
