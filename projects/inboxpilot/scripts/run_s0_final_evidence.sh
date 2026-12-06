#!/usr/bin/env bash
# S0 final evidence run - the proven stage-marker pattern (idempotent; each stage
# stamps .cache/evidence-stages/S0/<stage> and is skipped when already green).
# Produces everything docs/evidence/S0/ needs: green.log, junit/*.xml, negative.log,
# e2e.log, demo.log, eval/*.json, versions.json, model_selection.md, summary.json.
# Re-run any time; INBOXPILOT_FORCE=1 redoes from scratch.
#
# Exit semantics are written down per stage: a stage that is expected to refuse bad
# input records expected-vs-observed exit codes in negative.log (a control passes
# when the observed refusal exit equals the expected one).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S0
STAMP=.cache/evidence-stages/S0
PY=.venv/bin/python
mkdir -p "$EV/junit" "$EV/eval" "$STAMP" artifacts
FORCE="${INBOXPILOT_FORCE:-0}"

stage() { # stage <name> -> 0 = run it, 1 = skip (already green)
  [ "$FORCE" = "1" ] && return 0
  [ -f "$STAMP/$1" ] && return 1
  return 0
}
mark() { date -u +%Y-%m-%dT%H:%M:%SZ > "$STAMP/$1"; }

echo "S0 final evidence: host context cpu.max=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo '?') loadavg=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo '?')"

if stage lint; then
  echo "== lint: ruff + mypy (fresh caches) ==" | tee -a "$EV/green.log"
  .venv/bin/ruff check --no-cache src tests scripts/gen_fixtures.py scripts/fetch_model.py \
    scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_model_selection.py \
    scripts/gen_s0_summary.py scripts/gen_versions.py 2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  .venv/bin/mypy --no-incremental --cache-dir="${TMPDIR:-/tmp}/inboxpilot-mypy-cache" 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  echo "ruff=$RUFF mypy=$MYPY" | tee -a "$EV/green.log"
fi

if stage fast; then
  echo "== pytest fast (no model inference) ==" | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast" --junitxml="$EV/junit/host-fast.staging.xml" -q 2>&1 | tail -5 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host-fast.staging.xml" "$EV/junit/host-fast.xml" && mark fast
  echo "fast exit=$FAST" | tee -a "$EV/green.log"
fi

if stage negative; then
  echo "== negative controls (expected refusals; control passes when observed exit == expected) ==" | tee "$EV/negative.log"
  # 1. import of a missing mbox -> clean refusal, exit 1
  $PY -m inboxpilot import /nonexistent-folder-xyz/inbox.mbox >/tmp/neg1.out 2>/tmp/neg1.err; OBS1=$?
  echo "-- import /nonexistent-folder-xyz/inbox.mbox  EXPECTED exit=1  OBSERVED exit=$OBS1" | tee -a "$EV/negative.log"
  cat /tmp/neg1.err | tee -a "$EV/negative.log"
  # 2. triage with no imported messages -> clean refusal, exit 1
  rm -rf /tmp/inboxpilot-neg-data && INBOXPILOT_DATA_DIR=/tmp/inboxpilot-neg-data \
    $PY -m inboxpilot triage >/tmp/neg2.out 2>/tmp/neg2.err; OBS2=$?
  echo "-- triage (empty store)  EXPECTED exit=1  OBSERVED exit=$OBS2" | tee -a "$EV/negative.log"
  cat /tmp/neg2.err | tee -a "$EV/negative.log"
  # 3. doctor with a tampered model -> FAIL with the exact numbers, exit 1
  TAMPER=/tmp/inboxpilot-neg-models; rm -rf "$TAMPER"; mkdir -p "$TAMPER"
  AGENT_FILE=$($PY -c "import json;print(json.load(open('scripts/model_manifest.json'))['roles']['agent']['file'])")
  printf 'tampered bytes, definitely not the pinned model' > "$TAMPER/$AGENT_FILE"
  $PY -m inboxpilot doctor --model-dir "$TAMPER" >/tmp/neg3.out 2>/tmp/neg3.err; OBS3=$?
  echo "-- doctor (tampered model)  EXPECTED exit=1  OBSERVED exit=$OBS3" | tee -a "$EV/negative.log"
  cat /tmp/neg3.out /tmp/neg3.err | tee -a "$EV/negative.log"
  # 4. the pytest negative suite (each asserts a refusal behaviour; PASS == refusal worked)
  $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -3 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  [ "$OBS1" = 1 ] && [ "$OBS2" = 1 ] && [ "$OBS3" = 1 ] && [ "$NEG" = 0 ] \
    && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  echo "negative exit=$NEG (junit promoted only if all observed==expected)" | tee -a "$EV/negative.log"
fi

if stage slow; then
  echo "== pytest slow (real model, CI subset per D1) ==" | tee -a "$EV/green.log"
  $PY -m pytest tests -m "slow" --junitxml="$EV/junit/host-slow.staging.xml" -q 2>&1 | tail -5 | tee -a "$EV/green.log"
  SLOW=${PIPESTATUS[0]}
  [ "$SLOW" = 0 ] && mv "$EV/junit/host-slow.staging.xml" "$EV/junit/host-slow.xml" && mark slow
  echo "slow exit=$SLOW" | tee -a "$EV/green.log"
fi

# the combined host JUnit the evidence-integrity verifier reads (two-pass)
if stage host-junit; then
  echo "== pytest fast+slow (the host JUnit for summary.json) ==" | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast or slow" --junitxml="$EV/junit/host.staging.xml" -q 2>&1 | tail -5 | tee -a "$EV/green.log"
  HOST=${PIPESTATUS[0]}
  [ "$HOST" = 0 ] && mv "$EV/junit/host.staging.xml" "$EV/junit/host.xml" && mark host-junit
  echo "host exit=$HOST" | tee -a "$EV/green.log"
fi

if stage demo; then
  echo "== demo: the slice's observable result (offline after setup) ==" | tee "$EV/demo.log"
  DB=artifacts/demo.sqlite; rm -f "$DB"
  $PY -m inboxpilot import fixtures/mailboxes/demo.mbox --db "$DB" 2>&1 | tee -a "$EV/demo.log"
  D1=${PIPESTATUS[0]}
  $PY -m inboxpilot triage --db "$DB" 2>&1 | tee -a "$EV/demo.log"
  D2=${PIPESTATUS[0]}
  [ "$D1" = 0 ] && [ "$D2" = 0 ] && mark demo
  echo "demo exits: import=$D1 triage=$D2" | tee -a "$EV/demo.log"
fi

if stage e2e; then
  echo "== e2e: import + triage on the demo mailbox via the test-suite e2e ==" | tee "$EV/e2e.log"
  $PY -m pytest tests/e2e tests/integration -m "fast" --junitxml="$EV/junit/e2e.staging.xml" -q 2>&1 | tail -5 | tee -a "$EV/e2e.log"
  E2E=${PIPESTATUS[0]}
  [ "$E2E" = 0 ] && mv "$EV/junit/e2e.staging.xml" "$EV/junit/e2e.xml" && mark e2e
  echo "e2e exit=$E2E" | tee -a "$EV/e2e.log"
fi

if stage versions; then
  echo "== versions.json (dependency closure + model metadata) ==" | tee -a "$EV/green.log"
  $PY scripts/gen_versions.py --slice S0 2>&1 | tee -a "$EV/green.log"
  V=$?
  [ "$V" = 0 ] && mark versions
fi

# ---- the bench: candidates one at a time, SEQUENTIAL at the product default ----
# (the folderchat run-4 lesson: parallel candidate workers starved every ask into
# timeouts on the 4-CPU cgroup; the bench runs the shipped configuration)
BENCH_CANDS="${INBOXPILOT_BENCH_CANDIDATES:-granite-4.0-micro qwen3-4b-instruct phi-4-mini llama-3.2-3b-instruct rules}"
for c in $BENCH_CANDS; do
  if [ -f "$EV/junit/bench-$c.xml" ] && [ -f "$EV/eval/triage_$c.json" ]; then
    echo "-- candidate $c already measured (promoted junit + eval json) - skipped" | tee -a "$EV/green.log"
    continue
  fi
  echo "-- bench candidate $c: measuring (sequential, 4 threads) $(date -u +%H:%M:%S)" | tee -a "$EV/green.log"
  INBOXPILOT_RUN_BENCH=1 INBOXPILOT_BENCH_THREADS=4 \
    $PY -m pytest "tests/bench/test_triage_bench.py::test_a03_candidate_eval[$c]" \
    --junitxml="$EV/junit/bench-$c.staging.xml" -q -s \
    > "$EV/bench-$c.log" 2>&1
  RC=$?
  echo "$RC" > "$STAMP/bench-$c.exit"
  if [ "$RC" = 0 ] && [ -f "$EV/junit/bench-$c.staging.xml" ] && ! grep -q "<skipped" "$EV/junit/bench-$c.staging.xml"; then
    mv "$EV/junit/bench-$c.staging.xml" "$EV/junit/bench-$c.xml"
    tail -3 "$EV/bench-$c.log" | tee -a "$EV/green.log"
  else
    echo "bench candidate $c FAILED (exit=$RC) - see $EV/bench-$c.log" | tee -a "$EV/green.log"
    cat "$EV/bench-$c.log" | tail -30 | tee -a "$EV/green.log"
  fi
done

if stage bench-rules-full; then
  echo "== rules baseline over ALL 150 threads / 600 messages ==" | tee -a "$EV/green.log"
  INBOXPILOT_RUN_BENCH=1 $PY -m pytest "tests/bench/test_triage_bench.py::test_a03_rules_full_eval" \
    --junitxml="$EV/junit/bench-rules-full.staging.xml" -q -s 2>&1 | tail -5 | tee -a "$EV/green.log"
  BR=${PIPESTATUS[0]}
  [ "$BR" = 0 ] && mv "$EV/junit/bench-rules-full.staging.xml" "$EV/junit/bench-rules-full.xml" && mark bench-rules-full
  echo "bench-rules-full exit=$BR" | tee -a "$EV/green.log"
fi

if stage ship-rule; then
  echo "== apply the plan's ship rule to the measured numbers ==" | tee -a "$EV/green.log"
  $PY scripts/gen_ship_rule.py 2>&1 | tee -a "$EV/green.log"
  SR=${PIPESTATUS[0]}
  [ "$SR" = 0 ] && mark ship-rule
  echo "ship-rule exit=$SR" | tee -a "$EV/green.log"
fi

# combined bench JUnit (candidates + full evals + ship rule + throughput)
if stage winner-full; then
  # the ship-rule winner's FULL eval (only when the SLM ships); then the ship rule
  # re-runs so the D1 throughput gate binds the measured number (a miss flips the
  # default to rules with the numbers published).
  DEFAULT=$($PY -c "import json;print(json.load(open('docs/evidence/S0/eval/ship_rule.json'))['default_engine'])" 2>/dev/null || echo rules)
  if [ "$DEFAULT" = "slm" ]; then
    WINNER=$($PY -c "import json;print(json.load(open('docs/evidence/S0/eval/ship_rule.json'))['winning_candidate'])")
    echo "== winner $WINNER: full 150-thread eval at the product default (4 threads) $(date -u +%H:%M:%S)" | tee -a "$EV/green.log"
    INBOXPILOT_RUN_BENCH=1 INBOXPILOT_BENCH_THREADS=4 \
      $PY -m pytest "tests/bench/test_triage_bench.py::test_a03_winner_full_eval" \
      --junitxml="$EV/junit/bench-winner-full.staging.xml" -q -s \
      > "$EV/bench-winner-full.log" 2>&1
    RC=$?
    if [ "$RC" = 0 ] && [ -f "$EV/junit/bench-winner-full.staging.xml" ] && ! grep -q "<skipped" "$EV/junit/bench-winner-full.staging.xml"; then
      mv "$EV/junit/bench-winner-full.staging.xml" "$EV/junit/bench-winner-full.xml"
      tail -3 "$EV/bench-winner-full.log" | tee -a "$EV/green.log"
    else
      echo "winner full eval FAILED (exit=$RC) - see $EV/bench-winner-full.log" | tee -a "$EV/green.log"
      tail -30 "$EV/bench-winner-full.log" | tee -a "$EV/green.log"
    fi
    echo "== re-applying the ship rule with the winner's measured throughput ==" | tee -a "$EV/green.log"
    $PY scripts/gen_ship_rule.py 2>&1 | tee -a "$EV/green.log"
    SR2=${PIPESTATUS[0]}
    echo "ship-rule (final) exit=$SR2" | tee -a "$EV/green.log"
  else
    echo "== rules ship as the default - no SLM full eval needed (rules full eval already recorded) ==" | tee -a "$EV/green.log"
  fi
  mark winner-full
fi

if stage bench-junit; then
  echo "== bench junit: ship rule + throughput checks over the measured records ==" | tee -a "$EV/green.log"
  INBOXPILOT_RUN_BENCH=1 $PY -m pytest tests/bench -k "ship_rule or throughput or full_eval" \
    --junitxml="$EV/junit/bench-candidates.staging.xml" -q 2>&1 | tail -5 | tee -a "$EV/green.log"
  BJ=${PIPESTATUS[0]}
  if [ "$BJ" = 0 ] && [ -f "$EV/junit/bench-candidates.staging.xml" ] && ! grep -q "<skipped" "$EV/junit/bench-candidates.staging.xml"; then
    mv "$EV/junit/bench-candidates.staging.xml" "$EV/junit/bench-candidates.xml" && mark bench-junit
  else
    echo "bench-junit FAILED (exit=$BJ) - not promoted" | tee -a "$EV/green.log"
  fi
fi

if stage model-selection; then
  echo "== model_selection.md (O01) from the measured numbers ==" | tee -a "$EV/green.log"
  $PY scripts/gen_model_selection.py 2>&1 | tee -a "$EV/green.log"
  MS=${PIPESTATUS[0]}
  [ "$MS" = 0 ] && mark model-selection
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

echo "S0 final evidence run complete. Remaining unmarked stages:"
for s in lint fast negative slow host-junit demo e2e versions bench-rules-full ship-rule bench-junit model-selection verify; do
  [ -f "$STAMP/$s" ] || echo "  UNMARKED: $s"
done
exit 0
