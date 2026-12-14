#!/usr/bin/env bash
# S2 real test suite: ruff (fresh cache), mypy with caching DISABLED (--no-incremental
# + cache to scratch: the stale .mypy_cache lesson from folderchat - a stale cache hid
# a real failure), then pytest fast+slow with JUnit (two-pass: stage first, promote
# only after green). 'bench' (the full ~600-message evals + candidate benches) runs
# on the building host only, via scripts/run_s0_final_evidence.sh (S0 triage),
# scripts/run_s1_final_evidence.sh (S1 summaries/actions) and
# scripts/run_s2_final_evidence.sh (S2 drafts).
# The suite includes the S2 web e2e (Playwright Chromium, A10's approval UI against
# the local fake IMAP test server).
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
  scripts/gen_s0_summary.py scripts/gen_versions.py scripts/gen_s1_ship_rule.py \
  scripts/gen_s1_selection.py scripts/gen_s1_summary.py scripts/gen_s2_ship_rule.py \
  scripts/gen_s2_selection.py scripts/gen_s2_summary.py scripts/gen_owner_samples.py \
  scripts/gen_s7_summary.py scripts/ui_validate.py scripts/gen_ui_selftest_fixtures.py \
  scripts/gen_fair_split.py scripts/fair_corpus_needs_reply.py scripts/fair_corpus_action.py \
  scripts/fair_corpus_waiting.py scripts/fair_corpus_fyi.py scripts/fair_corpus_newsletter.py \
  scripts/fair_corpus_promotion.py scripts/nli_faithfulness.py scripts/agreement_check.py \
  scripts/gen_i158_templated_nli.py scripts/gen_i158_ship_rule.py scripts/gen_i158_selection.py \
  scripts/gen_i158_summary.py scripts/gen_i159_split.py scripts/gen_i159_ship_rule.py \
  scripts/gen_i159_summary.py scripts/ship_bar.py scripts/gen_i183_ship_rule.py \
  scripts/gen_i184_ship_rule.py scripts/gen_i160_ship_rule.py \
  scripts/make_demo_video_demo2.py scripts/verify_demo2_video.py \
  scripts/gen_demo2_summary.py
.venv/bin/mypy --no-incremental --cache-dir="${TMPDIR:-/tmp}/inboxpilot-mypy-cache"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi
EV="${INBOXPILOT_EVIDENCE_DIR:-docs/evidence/S2}"
mkdir -p "$EV/junit"
# two-pass junit bootstrap: stage first, promote only after green (never leave a
# truncated JUnit behind for the evidence-integrity checks to read)
.venv/bin/python -m pytest tests -m "fast or slow" \
  --junitxml="$EV/junit/host.staging.xml" -q
mv "$EV/junit/host.staging.xml" "$EV/junit/host.xml"
echo "test: OK"
