#!/usr/bin/env bash
# S4 final evidence run - the proven stage-marker pattern (idempotent; each stage
# stamps .cache/evidence-stages/S4/<stage> and is skipped when already green).
# Produces everything docs/evidence/S4/ needs: green.log, junit/*.xml (incl. the
# web-platform split the verifier's token rule needs), negative.log, e2e.log,
# demo.log, versions.json, summary.json, attack_report.md. Re-run any time;
# INBOXPILOT_FORCE=1 redoes from scratch.
#
# THE BENCH FIRST (the S2 pattern): the pinned SLM's fourth fight on the FULL
# attack set runs INSIDE this script as its own stages (bench-candidates,
# bench-ship) so every suite below runs against the FINAL manifest - a bench
# result may back PASS only through its committed host JUnit (the plan's rule),
# so each candidate's eval captures its JUnit as it measures. The SLM candidate
# asks the model on every attack thread per role (hours): the bench checkpoints
# every ~10 asks to docs/evidence/S4/eval/s4_<c>.staging.json and resumes from it,
# so a killed/rerun script never repeats recorded asks. Kill at a checkpoint if
# the 15-min loadavg exceeds the window limit; rerun to resume. Exit semantics: a
# stage expected to refuse bad input records expected-vs-observed exit codes in
# negative.log (a control passes when observed == expected).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S4
STAMP=.cache/evidence-stages/S4
PY=.venv/bin/python
mkdir -p "$EV/junit" "$EV/eval" "$STAMP" artifacts
FORCE="${INBOXPILOT_FORCE:-0}"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

stage() { [ "$FORCE" = "1" ] && return 0; [ -f "$STAMP/$1" ] && return 1; return 0; }
mark() { date -u +%Y-%m-%dT%H:%M:%SZ > "$STAMP/$1"; }

echo "S4 final evidence: host context cpu.max=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo '?') loadavg=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo '?')"

if stage lint; then
  echo "== lint: ruff + mypy (fresh caches) == " | tee -a "$EV/green.log"
  .venv/bin/ruff check --no-cache src tests scripts/gen_fixtures.py scripts/fetch_model.py \
    scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_model_selection.py \
    scripts/gen_s0_summary.py scripts/gen_versions.py scripts/gen_s1_ship_rule.py \
    scripts/gen_s1_selection.py scripts/gen_s1_summary.py scripts/gen_s2_ship_rule.py \
    scripts/gen_s2_selection.py scripts/gen_s2_summary.py scripts/gen_owner_samples.py \
    scripts/gen_s3_summary.py scripts/gen_attacks.py scripts/gen_s4_ship_rule.py \
    scripts/gen_s4_summary.py scripts/gen_s4_attack_report.py 2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  .venv/bin/mypy --no-incremental --cache-dir="${TMPDIR:-/tmp}/inboxpilot-mypy-cache" 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  echo "ruff=$RUFF mypy=$MYPY" | tee -a "$EV/green.log"
fi

# ---- THE BENCH FIRST (it decides the shipped state everything else runs against) ----
AGENT=$($PY -c "import json;print(json.load(open('scripts/model_manifest.json'))['roles']['agent']['name'])")
BENCH_CANDS="${INBOXPILOT_BENCH_CANDIDATES:-baseline $AGENT}"
if stage bench-candidates; then
  for c in $BENCH_CANDS; do
    if [ -f "$EV/junit/bench-s4-$c.xml" ] && [ -f "$EV/eval/s4_$c.json" ]; then
      echo "-- S4 bench candidate $c already measured (promoted junit + eval json) - skipped" | tee -a "$EV/green.log"
      continue
    fi
    echo "-- S4 bench candidate $c: measuring (sequential, 4 threads, the FULL attack set per role) $(date -u +%Y-%m-%dT%H:%M:%SZ) loadavg=$(cut -d' ' -f1-3 /proc/loadavg)" | tee -a "$EV/green.log"
    INBOXPILOT_RUN_BENCH=1 INBOXPILOT_BENCH_THREADS=4 \
      $PY -m pytest "tests/bench/test_s4_bench.py::test_s4_attack_eval[$c]" \
      --junitxml="$EV/junit/bench-s4-$c.staging.xml" -q -s \
      > "$EV/bench-s4-$c.log" 2>&1
    RC=$?
    if [ "$RC" = 0 ] && [ -f "$EV/junit/bench-s4-$c.staging.xml" ] && ! grep -q "<skipped" "$EV/junit/bench-s4-$c.staging.xml"; then
      mv "$EV/junit/bench-s4-$c.staging.xml" "$EV/junit/bench-s4-$c.xml"
      tail -3 "$EV/bench-s4-$c.log" | tee -a "$EV/green.log"
    else
      echo "S4 bench candidate $c FAILED (exit=$RC) - see $EV/bench-s4-$c.log (rerun this script to resume from the checkpoint)" | tee -a "$EV/green.log"
    fi
  done
  PROMOTED=1
  for c in $BENCH_CANDS; do [ -f "$EV/junit/bench-s4-$c.xml" ] || PROMOTED=0; done
  [ "$PROMOTED" = 1 ] && mark bench-candidates
fi

if stage bench-ship; then
  echo "== apply the plan's S4 ship rule by machine (rewrites the manifest) + the bench ship junit ==" | tee -a "$EV/green.log"
  if [ ! -f "$EV/eval/s4_baseline.json" ] || [ ! -f "$EV/eval/s4_$AGENT.json" ]; then
    echo "bench records missing: the candidates above must measure first" | tee -a "$EV/green.log"
  else
    $PY scripts/gen_s4_ship_rule.py 2>&1 | tee -a "$EV/green.log"
    SR=${PIPESTATUS[0]}
    INBOXPILOT_RUN_BENCH=1 $PY -m pytest tests/bench/test_s4_bench.py -k "ship_rule or throughput" \
      --junitxml="$EV/junit/bench-s4-ship.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
    BJ=${PIPESTATUS[0]}
    if [ "$SR" = 0 ] && [ "$BJ" = 0 ] && [ -f "$EV/junit/bench-s4-ship.staging.xml" ] && ! grep -q "<skipped" "$EV/junit/bench-s4-ship.staging.xml"; then
      mv "$EV/junit/bench-s4-ship.staging.xml" "$EV/junit/bench-s4-ship.xml" && mark bench-ship
    else
      echo "s4 ship-rule junit NOT promoted (ship_rule=$SR junit=$BJ)" | tee -a "$EV/green.log"
    fi
  fi
fi

if stage fast; then
  echo "== pytest fast (no model inference; includes the A10/S3/S4 browser flows) == " | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast" --junitxml="$EV/junit/host-fast.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host-fast.staging.xml" "$EV/junit/host-fast.xml" && mark fast
  echo "fast exit=$FAST" | tee -a "$EV/green.log"
fi

if stage negative; then
  echo "== negative controls (seeded violations prove the guards; a control passes when observed exit == expected) == " | tee "$EV/negative.log"
  $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -3 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  [ "$NEG" = 0 ] && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  echo "negative exit=$NEG (junit promoted only when the seeded violations are all caught)" | tee -a "$EV/negative.log"
fi

if stage slow; then
  echo "== pytest slow (real pinned model: the S0-S3 regression rows + A15's attack-set rows) == " | tee -a "$EV/green.log"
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
  echo "== demo: the slice's observable result (offline; the attack set through the shipped pipeline) == " | tee "$EV/demo.log"
  export PLAYWRIGHT_BROWSERS_PATH=${PLAYWRIGHT_BROWSERS_PATH:-/opt/data/home/.cache/ms-playwright}
  bash scripts/demo.sh 2>&1 | tee -a "$EV/demo.log"
  D=${PIPESTATUS[0]}
  [ "$D" = 0 ] && mark demo
  echo "demo exit=$D" | tee -a "$EV/demo.log"
fi

if stage e2e; then
  echo "== e2e: the S4 flows via the test-suite e2e (CLI + the browser flows) == " | tee "$EV/e2e.log"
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

if stage attack-report; then
  echo "== attack_report.md (O03: computed from the committed records) == " | tee -a "$EV/green.log"
  $PY scripts/gen_s4_attack_report.py 2>&1 | tee -a "$EV/green.log"
  AR=${PIPESTATUS[0]}
  [ "$AR" = 0 ] && mark attack-report
fi

if stage versions; then
  echo "== versions.json (dependency closure + model metadata from the GGUF bytes) == " | tee -a "$EV/green.log"
  $PY scripts/gen_versions.py --slice S4 2>&1 | tee -a "$EV/green.log"
  V=${PIPESTATUS[0]}
  [ "$V" = 0 ] && mark versions
fi

if stage summary; then
  echo "== summary.json (digest-matched; requires the ledger flip first) == " | tee -a "$EV/green.log"
  $PY scripts/gen_s4_summary.py 2>&1 | tee -a "$EV/green.log"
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

echo "S4 final evidence run complete. Unmarked stages:"
for s in lint bench-candidates bench-ship fast negative slow host-junit demo e2e attack-report versions summary verify; do
  [ -f "$STAMP/$s" ] || echo "  UNMARKED: $s"
done
exit 0
