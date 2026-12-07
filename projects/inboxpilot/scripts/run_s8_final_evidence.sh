#!/usr/bin/env bash
# S8 final evidence run - the proven stage-marker pattern (idempotent; each stage
# stamps .cache/evidence-stages/S8/<stage> and is skipped when already green).
# THE FINAL SLICE: produces everything docs/evidence/S8/ needs - the audit
# receipts (A20), the demo video + manifest + structural verification (A21/O04),
# the full suite re-run (fast/negative/slow/host/e2e+web + the ui matrix), the
# versions, the FINAL accounting summary (every ID A01-A23) and the conformance
# report generated from it, the conformance-final validation, and the verify.
# Re-run any time; INBOXPILOT_FORCE=1 redoes from scratch.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S8
STAMP=.cache/evidence-stages/S8
PY=.venv/bin/python
mkdir -p "$EV/junit" "$EV/ui-audit" "$EV/boundary-frames" "$STAMP" artifacts
FORCE="${INBOXPILOT_FORCE:-0}"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  # the S6 trap: the ambient PLAYWRIGHT_BROWSERS_PATH can point at a tools dir
  # with NO browsers - the canonical project cache wins unconditionally
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

stage() { [ "$FORCE" = "1" ] && return 0; [ -f "$STAMP/$1" ] && return 1; return 0; }
mark() { date -u +%Y-%m-%dT%H:%M:%SZ > "$STAMP/$1"; }
log() { echo "$@" | tee -a "$EV/green.log"; }
hostctx() { echo "host context: cpu.max=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo '?') loadavg=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo '?') date=$(date -u +%FT%TZ)" | tee -a "$EV/green.log"; }

RUFF_TARGETS="src tests scripts/gen_fixtures.py scripts/fetch_model.py \
  scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_model_selection.py \
  scripts/gen_s0_summary.py scripts/gen_versions.py scripts/gen_s1_ship_rule.py \
  scripts/gen_s1_selection.py scripts/gen_s1_summary.py scripts/gen_s2_ship_rule.py \
  scripts/gen_s2_selection.py scripts/gen_s2_summary.py scripts/gen_owner_samples.py \
  scripts/gen_s3_summary.py scripts/gen_attacks.py scripts/gen_s4_ship_rule.py \
  scripts/gen_s4_summary.py scripts/gen_s4_attack_report.py scripts/gen_multilingual.py \
  scripts/gen_s5_ship_rule.py scripts/gen_s5_summary.py scripts/gen_s6_summary.py \
  scripts/gen_s7_summary.py scripts/ui_validate.py scripts/gen_ui_selftest_fixtures.py \
  scripts/audit_deps.py scripts/gen_s8_summary.py scripts/gen_s8_conformance.py \
  scripts/make_demo_video_s8.py scripts/verify_s8_demo_video.py"

# the demo-video driver is recorded exactly once, by its own stage (bench
# marker); the suite stages skip it via the marker (a re-run would re-record)
DEMO_DRIVER=tests/e2e/web/test_demo_video_s8.py

if stage lint; then
  echo "== lint: ruff + mypy (fresh caches) == " | tee "$EV/green.log"
  .venv/bin/ruff check --no-cache $RUFF_TARGETS 2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  .venv/bin/mypy --no-incremental --cache-dir="${TMPDIR:-/tmp}/inboxpilot-mypy-cache" 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  log "ruff=$RUFF mypy=$MYPY"
fi

if stage audit; then
  log "== audit (A20): dependency/license/telemetry/model-pin — real tree, then the seeded negative control =="
  hostctx
  $PY scripts/audit_deps.py --write-evidence "$EV" 2>&1 | tee -a "$EV/green.log"
  AUDIT=${PIPESTATUS[0]}
  $PY scripts/audit_deps.py --seed-violation --write-evidence "$EV" 2>&1 | tee -a "$EV/green.log"
  SEED=${PIPESTATUS[0]}
  log "audit exit=$AUDIT (real tree, 0 == CLEAN); seeded-control exit=$SEED (1 == every detector class TRIPPED, the expected negative control; 0 or 2 would be a broken gate)"
  [ "$AUDIT" = 0 ] && [ "$SEED" = 1 ] && mark audit
fi

if stage demo-video-driver; then
  log "== demo video (A21/O04): record the real run — the pytest driver with in-run assertions =="
  hostctx
  INBOXPILOT_RUN_BENCH=1 INBOXPILOT_DEMO_VIDEO_DIR=.cache/demo-video/s8 \
    $PY -m pytest "$DEMO_DRIVER" \
    --junitxml="$EV/junit/web-demo.staging.xml" -q -s 2>&1 | tee "$EV/chromium-demo.log" | tail -6
  DRIVE=${PIPESTATUS[0]}
  [ "$DRIVE" = 0 ] && mv "$EV/junit/web-demo.staging.xml" "$EV/junit/web-demo.xml" && mark demo-video-driver
  log "demo-video driver exit=$DRIVE (the video records THIS passing run)"
fi

if stage demo-video-builder; then
  log "== demo video: build the <=15MB 720p mp4 + manifest + GIF comparison (hard-fails if the budget is blown) =="
  INBOXPILOT_DEMO_VIDEO_DIR=.cache/demo-video/s8 $PY scripts/make_demo_video_s8.py 2>&1 | tee "$EV/video-build.log" | tail -16 | tee -a "$EV/green.log"
  BUILD=${PIPESTATUS[0]}
  log "demo-video builder exit=$BUILD"
  [ "$BUILD" = 0 ] && mark demo-video-builder
fi

if stage demo-video-verify; then
  log "== demo video: the structural verification (frame math, luminance, caption bands, manifest agreement) =="
  $PY scripts/verify_s8_demo_video.py 2>&1 | tee "$EV/video-structural-verify.stdout" | tail -8 | tee -a "$EV/green.log"
  VER=${PIPESTATUS[0]}
  log "structural verification exit=$VER"
  [ "$VER" = 0 ] && mark demo-video-verify
fi

if stage fast; then
  log "== pytest fast (no model inference; the report-validating testcase is deselected here and runs in conformance-final against the generated report) =="
  hostctx
  $PY -m pytest tests -m "fast" \
    --deselect tests/unit/test_conformance.py::test_s8_conformance_report_accounts_for_every_acceptance_id \
    --junitxml="$EV/junit/host-fast.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host-fast.staging.xml" "$EV/junit/host-fast.xml" && mark fast
  log "fast exit=$FAST"
fi

if stage negative; then
  echo "== negative controls (seeded violations prove the fail-closed guards; a control passes when observed exit == expected) == " | tee "$EV/negative.log"
  $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -3 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  [ "$NEG" = 0 ] && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  echo "negative exit=$NEG (junit promoted only when the seeded violations are all caught)" | tee -a "$EV/negative.log"
fi

if stage slow; then
  log "== pytest slow (the real pinned model: the S0-S5 regression rows; the demo driver is bench-marker-skipped - recorded once by its own stage) =="
  hostctx
  $PY -m pytest tests -m "slow" --ignore="$DEMO_DRIVER" \
    --junitxml="$EV/junit/host-slow.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  SLOW=${PIPESTATUS[0]}
  [ "$SLOW" = 0 ] && mv "$EV/junit/host-slow.staging.xml" "$EV/junit/host-slow.xml" && mark slow
  log "slow exit=$SLOW"
fi

if stage host-junit; then
  log "== pytest fast+slow (the host JUnit for summary.json) =="
  $PY -m pytest tests -m "fast or slow" --ignore="$DEMO_DRIVER" \
    --deselect tests/unit/test_conformance.py::test_s8_conformance_report_accounts_for_every_acceptance_id \
    --junitxml="$EV/junit/host.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  HOST=${PIPESTATUS[0]}
  [ "$HOST" = 0 ] && mv "$EV/junit/host.staging.xml" "$EV/junit/host.xml" && mark host-junit
  log "host exit=$HOST"
fi

if stage e2e; then
  echo "== e2e: the S0-S8 flows via the test-suite e2e (CLI + the browser flows) == " | tee "$EV/e2e.log"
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

if stage ui-selftest; then
  echo "== ui-validate calibration self-test (seeded defects caught, clean control clean) == " | tee "$EV/ui-selftest.log"
  $PY scripts/ui_validate.py --self-test --out "$EV" 2>&1 | tee -a "$EV/ui-selftest.log"
  ST=${PIPESTATUS[0]}
  [ "$ST" = 0 ] && mv "$EV/junit/ui-selftest.staging.xml" "$EV/junit/ui-selftest.xml" && mark ui-selftest
  echo "selftest exit=$ST" | tee -a "$EV/ui-selftest.log"
fi

if stage ui-audit; then
  echo "== ui-validate audit (A22/A23 re-verified on the final tree): every screen x state x viewport x theme, zero violations required == " | tee "$EV/ui-audit.log"
  $PY scripts/ui_validate.py --out "$EV" 2>&1 | tee -a "$EV/ui-audit.log"
  UA=${PIPESTATUS[0]}
  [ "$UA" = 0 ] && mv "$EV/junit/chromium-ui-validate.staging.xml" "$EV/junit/chromium-ui-validate.xml" && mark ui-audit
  echo "audit exit=$UA (0 violations required; the junit promotes only on green)" | tee -a "$EV/ui-audit.log"
fi

if stage demo; then
  log "== demo: every slice's observable result on fixtures, offline after setup (incl. the S8 final-accounting artifacts) =="
  bash scripts/demo.sh 2>&1 | tee -a "$EV/demo.log" | tail -8
  D=${PIPESTATUS[0]}
  [ "$D" = 0 ] && mark demo
  log "demo exit=$D"
fi

if stage versions; then
  log "== versions.json (dependency closure + model metadata from the GGUF bytes) =="
  $PY scripts/gen_versions.py --slice S8 2>&1 | tee -a "$EV/green.log"
  V=${PIPESTATUS[0]}
  [ "$V" = 0 ] && mark versions
  log "versions exit=$V"
fi

if stage summary; then
  log "== gen_s8_summary.py (the FINAL accounting: every ID A01-A23 COMPUTED from the S8 JUnit + the committed bench JUnit; requires the ledger flip first) =="
  $PY scripts/gen_s8_summary.py 2>&1 | tee -a "$EV/green.log"
  SU=${PIPESTATUS[0]}
  [ "$SU" = 0 ] && mark summary
  log "summary exit=$SU"
fi

if stage report; then
  log "== conformance report (generated from summary.json; the human-readable accounting) =="
  $PY scripts/gen_s8_conformance.py 2>&1 | tee -a "$EV/green.log"
  REP=${PIPESTATUS[0]}
  [ "$REP" = 0 ] && mark report
  log "report exit=$REP"
fi

if stage conformance-final; then
  log "== conformance-final: the S8 gate testcases run against the COMMITTED report+summary+video+audit =="
  hostctx
  $PY -m pytest tests/unit/test_conformance.py \
    --junitxml="$EV/junit/host-conformance.staging.xml" -q 2>&1 | tail -6 | tee -a "$EV/green.log"
  RC=${PIPESTATUS[0]}
  [ "$RC" = 0 ] && mv "$EV/junit/host-conformance.staging.xml" "$EV/junit/host-conformance.xml" && mark conformance-final
  log "conformance-final exit=$RC"
fi

if stage verify; then
  log "== verify: plan lint + evidence integrity =="
  python3 scripts/plan_lint.py 2>&1 | tail -2 | tee -a "$EV/green.log"
  PL=${PIPESTATUS[0]}
  python3 scripts/verify_evidence.py 2>&1 | tail -2 | tee -a "$EV/green.log"
  VE=${PIPESTATUS[0]}
  [ "$PL" = 0 ] && [ "$VE" = 0 ] && mark verify
  log "verify exits: plan_lint=$PL verify_evidence=$VE"
fi

MISSING=0
for s in lint audit demo-video-driver demo-video-builder demo-video-verify fast negative slow host-junit e2e ui-selftest ui-audit demo versions summary report conformance-final verify; do
  if [ ! -f "$STAMP/$s" ]; then echo "STAGE NOT GREEN: $s" | tee -a "$EV/green.log"; MISSING=1; fi
done
if [ "$MISSING" = 0 ]; then
  echo "ALL STAGES GREEN — S8 evidence complete (the final accounting + the conformance report committed paths verified)" | tee -a "$EV/green.log"
else
  echo "EVIDENCE INCOMPLETE (see above)" | tee -a "$EV/green.log"
fi
exit "$MISSING"
