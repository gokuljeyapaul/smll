#!/usr/bin/env bash
# I159 measurement runner: every bench stage sequentially, junit at measurement
# time per stage, one log per stage; stop at the first failure (the staging files
# make every long stage resumable - re-run this script to continue).
set -u
cd /opt/data/workspace/smll/projects/inboxpilot
export PATH=/opt/data/.local/bin:$PATH
mkdir -p docs/evidence/I159/junit docs/evidence/I159/stage_logs

stage() {
  name="$1"
  echo "==== I159 STAGE $name start $(date -Is) loadavg $(cat /proc/loadavg | cut -d' ' -f1-3) ===="
  INBOXPILOT_RUN_BENCH=1 .venv/bin/python -m pytest \
    "tests/bench/test_i159_bench.py::$name" \
    --junitxml="docs/evidence/I159/junit/$2" -q -s \
    > "docs/evidence/I159/stage_logs/$2.log" 2>&1
  rc=$?
  echo "==== I159 STAGE $name exit $rc $(date -Is) loadavg $(cat /proc/loadavg | cut -d' ' -f1-3) ===="
  tail -3 "docs/evidence/I159/stage_logs/$2.log" | sed 's/^/    /'
  if [ $rc -ne 0 ]; then
    echo "I159 runner: stage $name FAILED - stopping (resume: fix + re-run)"
    exit $rc
  fi
}

stage test_i159_grammar_100pct_over_s0_subset bench-grammar-s0.xml
stage test_i159_dev_model_rows            bench-dev-model-rows.xml
stage test_i159_threshold_tuning           bench-threshold-tuning.xml
stage test_i159_cascade_eval               bench-cascade-eval.xml
stage test_i159_attack_set_cascade         bench-attack-cascade.xml
stage test_i159_ship_rule                  bench-i159-ship.xml
echo "I159 runner: ALL STAGES COMPLETE $(date -Is)"
