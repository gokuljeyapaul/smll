#!/usr/bin/env bash
# S2 real test suite: ruff, mypy (strict on src/), pytest fast+slow with JUnit.
# 'bench' (full evals + candidate benches) runs on the building host only, via
# scripts/run_s0_final_evidence.sh (S0) / run_s1_final_evidence.sh (S1) /
# run_s2_final_evidence.sh (S2).
# The suite includes the web e2e (Playwright Chromium) and the Drive suites
# (recorded Drive API contract fixtures via a local fake server; no credentials).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PHASE="$(bash "$(dirname "${BASH_SOURCE[0]}")/_phase.sh")"
echo "test: phase=$PHASE"
if [ "$PHASE" = "PLAN_ONLY" ]; then
  echo "test: FAIL phase is PLAN_ONLY but this is the real test script" >&2
  exit 1
fi
.venv/bin/ruff check --no-cache src tests scripts/gen_fixtures.py scripts/gen_s4_language_fixtures.py scripts/fetch_model.py scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_i161_audit.py scripts/gen_i161_ship_rule.py scripts/run_i161_reranker_bench.py scripts/nli_answer_metric.py scripts/i161_negative_probes.py scripts/gen_i161_summary.py scripts/gen_s0_summary.py scripts/gen_s1_summary.py scripts/gen_s2_summary.py scripts/gen_s3_summary.py scripts/gen_s4_summary.py scripts/gen_s5_summary.py scripts/gen_s5_conformance.py scripts/gen_r2_conv_summary.py scripts/gen_r2_ui_summary.py scripts/gen_r2_demo_summary.py scripts/run_r2_conv_eval.py scripts/run_r2_ui_a11y.py scripts/capture_ui_gallery.py scripts/r2_ui_negative_probes.py scripts/r2_demo_negative_probes.py scripts/demo_web_s1.py scripts/demo_web_s2.py scripts/s1_negative_probes.py scripts/s2_negative_probes.py scripts/s3_negative_probes.py scripts/s4_negative_probes.py scripts/s5_negative_probes.py scripts/r2_negative_probes.py scripts/audit_deps.py scripts/make_demo_video.py scripts/make_demo_video_r2.py scripts/verify_r2_demo_video.py scripts/run_s4_language_eval.py scripts/ui_validate.py scripts/gen_ui_selftest_fixtures.py scripts/r3_ui_negative_probes.py scripts/gen_r3_ui_summary.py scripts/make_demo_video_r3.py scripts/verify_r3_demo_video.py scripts/gen_r3_demo_summary.py scripts/r3_demo_negative_probes.py
.venv/bin/mypy
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi
EV="${FOLDERCHAT_EVIDENCE_DIR:-docs/evidence/S2}"
mkdir -p "$EV/junit"
# two-pass junit bootstrap: stage first, promote only after green (never leave a
# truncated JUnit behind for the evidence-integrity checks to read)
.venv/bin/python -m pytest tests -m "fast or slow" \
  --junitxml="$EV/junit/host.staging.xml" -q
mv "$EV/junit/host.staging.xml" "$EV/junit/host.xml"
echo "test: OK"
