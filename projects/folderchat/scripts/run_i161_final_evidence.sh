#!/usr/bin/env bash
# I161 final evidence run — the proven stage-marker pattern (idempotent; each
# stage stamps .cache/evidence-stages/I161/<stage> and is skipped when already
# green). Produces everything docs/evidence/I161/ needs: red.log (committed at
# RED time, preserved), green.log, junit/, negative.log, audit/, nli-calibration.json,
# reranker/, eval/ (the re-bench + the meaning metric + the ship rule),
# versions.json, summary.json. Re-run any time; FOLDERCHAT_FORCE=1 redoes.
#
# The LONG stages (the reranker bench, the answer-mode bench over the real
# models) are run SEQUENTIALLY at the product default (4 threads) — never
# parallel: parallel workers starve asks past the answer timeout and void the
# measurement (the S0 run-4 lesson). loadavg is recorded per stage; a stage
# killed at a checkpoint resumes (the raw captures flush per question).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/I161
STAMP=.cache/evidence-stages/I161
PY=.venv/bin/python
mkdir -p "$EV/junit" "$STAMP"
FORCE="${FOLDERCHAT_FORCE:-0}"

stage() { [ "$FORCE" = "1" ] && return 0; [ -f "$STAMP/$1" ] && return 1; return 0; }
mark() { date -u +%Y-%m-%dT%H:%M:%SZ > "$STAMP/$1"; }
loadnote() { echo "   [loadavg: $(cut -d' ' -f1-3 /proc/loadavg)]"; }

if stage lint; then
  echo "== lint: ruff + mypy ==" | tee -a "$EV/green.log"
  loadnote | tee -a "$EV/green.log"
  .venv/bin/ruff check --no-cache src tests scripts/gen_fixtures.py scripts/gen_s4_language_fixtures.py scripts/fetch_model.py scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_i161_audit.py scripts/gen_i161_ship_rule.py scripts/run_i161_reranker_bench.py scripts/nli_answer_metric.py scripts/i161_negative_probes.py scripts/gen_s0_summary.py scripts/gen_s1_summary.py scripts/gen_s2_summary.py scripts/gen_s3_summary.py scripts/gen_s4_summary.py scripts/gen_s5_summary.py scripts/gen_s5_conformance.py scripts/gen_r2_conv_summary.py scripts/gen_r2_ui_summary.py scripts/gen_r2_demo_summary.py scripts/run_r2_conv_eval.py scripts/run_r2_ui_a11y.py scripts/capture_ui_gallery.py scripts/r2_ui_negative_probes.py scripts/r2_demo_negative_probes.py scripts/demo_web_s1.py scripts/demo_web_s2.py scripts/s1_negative_probes.py scripts/s2_negative_probes.py scripts/s3_negative_probes.py scripts/s4_negative_probes.py scripts/s5_negative_probes.py scripts/r2_negative_probes.py scripts/audit_deps.py scripts/make_demo_video.py scripts/make_demo_video_r2.py scripts/verify_r2_demo_video.py scripts/run_s4_language_eval.py scripts/ui_validate.py scripts/gen_ui_selftest_fixtures.py scripts/r3_ui_negative_probes.py scripts/gen_r3_ui_summary.py scripts/make_demo_video_r3.py scripts/verify_r3_demo_video.py scripts/gen_r3_demo_summary.py scripts/r3_demo_negative_probes.py 2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  $PY -m mypy 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  echo "ruff=$RUFF mypy=$MYPY" | tee -a "$EV/green.log"
fi

if stage nli-calibrate; then
  echo "== the NLI judge's calibration (fit for use required BEFORE any scoring) ==" | tee -a "$EV/green.log"
  loadnote | tee -a "$EV/green.log"
  $PY scripts/nli_answer_metric.py --calibrate 2>&1 | tee -a "$EV/green.log"
  NLI=$?
  [ "$NLI" = 0 ] && mark nli-calibrate
  echo "nli-calibrate exit=$NLI (1 = the judge is NOT fit for use — no bench may be scored)" | tee -a "$EV/green.log"
fi

if stage negative; then
  echo "== I161 negative controls (seeded adversarial states; PASS = the designed refusal) ==" | tee "$EV/negative.log"
  loadnote | tee -a "$EV/negative.log"
  $PY scripts/i161_negative_probes.py 2>&1 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  # the standing negative suite (every earlier refusal control still refuses)
  FOLDERCHAT_EVIDENCE_DIR="$EV" $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -5 | tee -a "$EV/negative.log"
  NEGSUITE=${PIPESTATUS[0]}
  [ "$NEG" = 0 ] && [ "$NEGSUITE" = 0 ] && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  echo "negative exit=$NEG suite exit=$NEGSUITE" | tee -a "$EV/negative.log"
fi

if stage reranker-bench; then
  echo "== the optional-reranker bench (recall@8 / MRR / surfacing / latency; the machine ship rule) ==" | tee -a "$EV/green.log"
  loadnote | tee -a "$EV/green.log"
  $PY scripts/run_i161_reranker_bench.py 2>&1 | tee -a "$EV/green.log"
  RR=${PIPESTATUS[0]}
  [ "$RR" = 0 ] && mark reranker-bench
  echo "reranker-bench exit=$RR" | tee -a "$EV/green.log"
fi

if stage bench-answers; then
  echo "== the I161 answer-mode re-bench (the constrained mode; every candidate SEQUENTIAL at the product default) ==" | tee -a "$EV/green.log"
  loadnote | tee -a "$EV/green.log"
  BA_CANDS="${FOLDERCHAT_BENCH_CANDIDATES:-bm25-top-passage pleias-rag-350m occ-rag-1.7b pleias-rag-1b}"
  BA_OK=1
  for C in $BA_CANDS; do
    echo "-- candidate: $C" | tee -a "$EV/green.log"
    FOLDERCHAT_RUN_BENCH=1 $PY -m pytest "tests/bench/test_i161_bench.py::test_i161_candidate_eval[${C}]" \
      --junitxml="$EV/junit/bench-${C}.staging.xml" -q -s 2>&1 | tail -6 | tee -a "$EV/green.log"
    RC=${PIPESTATUS[0]}
    if [ "$RC" = 0 ] && ! grep -q "<skipped" "$EV/junit/bench-${C}.staging.xml" 2>/dev/null; then
      mv "$EV/junit/bench-${C}.staging.xml" "$EV/junit/bench-${C}.xml"
    else
      BA_OK=0; echo "candidate $C FAILED or SKIPPED (exit=$RC)" | tee -a "$EV/green.log"
    fi
  done
  [ "$BA_OK" = 1 ] && mark bench-answers
  echo "bench-answers ok=$BA_OK" | tee -a "$EV/green.log"
fi

if stage bench-nli-score; then
  echo "== the NLI meaning-metric scoring + rescore over the re-benched raws ==" | tee -a "$EV/green.log"
  loadnote | tee -a "$EV/green.log"
  FOLDERCHAT_RUN_BENCH=1 $PY -m pytest "tests/bench/test_i161_bench.py::test_i161_nli_score_and_rescore" "tests/bench/test_i161_bench.py::test_i161_granite_rescored_from_its_s0_capture" \
    --junitxml="$EV/junit/bench-nli.staging.xml" -q -s 2>&1 | tail -8 | tee -a "$EV/green.log"
  BNL=$?
  [ "$BNL" = 0 ] && mv "$EV/junit/bench-nli.staging.xml" "$EV/junit/bench-nli.xml" && mark bench-nli-score
  echo "bench-nli-score exit=$BNL" | tee -a "$EV/green.log"
fi

if stage ship-rule; then
  echo "== the plan's ship rule applied BY MACHINE to the re-bench numbers ==" | tee -a "$EV/green.log"
  $PY scripts/gen_i161_ship_rule.py 2>&1 | tee -a "$EV/green.log"
  SR=$?
  FOLDERCHAT_RUN_BENCH=1 $PY -m pytest "tests/bench/test_i161_bench.py::test_i161_ship_rule_applied_and_consistent" \
    --junitxml="$EV/junit/bench-ship-rule.staging.xml" -q -s 2>&1 | tail -4 | tee -a "$EV/green.log"
  SRT=${PIPESTATUS[0]}
  [ "$SR" = 0 ] && [ "$SRT" = 0 ] && mv "$EV/junit/bench-ship-rule.staging.xml" "$EV/junit/bench-ship-rule.xml" && mark ship-rule
  echo "ship-rule exit=$SR consistency exit=$SRT" | tee -a "$EV/green.log"
fi

if stage audit; then
  echo "== the gold-independence + saturation audit (the honest verdict recomputes on the final tree) ==" | tee -a "$EV/green.log"
  loadnote | tee -a "$EV/green.log"
  $PY scripts/gen_i161_audit.py 2>&1 | tee -a "$EV/green.log"
  AU=$?
  [ "$AU" = 0 ] && mark audit
  echo "audit exit=$AU" | tee -a "$EV/green.log"
fi

if stage fast; then
  echo "== pytest fast (no model inference) ==" | tee -a "$EV/green.log"
  loadnote | tee -a "$EV/green.log"
  FOLDERCHAT_EVIDENCE_DIR="$EV" $PY -m pytest tests -m "fast" --junitxml="$EV/junit/host-fast.staging.xml" -q 2>&1 | tail -5 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host-fast.staging.xml" "$EV/junit/host-fast.xml" && mark fast
  echo "fast exit=$FAST" | tee -a "$EV/green.log"
fi

echo "== I161 evidence: staged bench + gates complete (host-slow/chromium/demo run separately) =="
exit 0
