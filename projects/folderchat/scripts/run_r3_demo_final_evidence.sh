#!/usr/bin/env bash
# R3-demo final evidence run — the proven stage-marker pattern (idempotent;
# each stage stamps .cache/evidence-stages/R3-demo/<stage> and is skipped when
# already green). Produces everything docs/evidence/R3-demo/ needs: green.log,
# junit/*.xml, the A38 demo re-record on the round-3 personality UI (driver +
# builder + structural verification), the retirement receipts, negative.log,
# versions.json; gen_r3_demo_summary.py finishes summary.json after all
# stages are green (the ledger/milestone flip happens BEFORE the summary stage
# per the convention: milestone flip + summary.json land in the SAME commit).
#
# Stage notes:
#   - demo-video re-records the WHOLE demo in this run (the committed junit,
#     browser.webm-derived mp4, manifest, structural-verify log and boundary
#     frames all come from THIS stage — one continuous real run, never a
#     re-enactment; in-run assertions make it a PASSING-run record).
#   - the fast/negative/host-slow/chromium stages re-run the FULL prior-slice
#     regression on this tree (every earlier A-ID stays green) plus the
#     re-pointed A19 + A35 keep-the-latest gates and the new A38 gate.
#   - chromium-ui runs WITHOUT FOLDERCHAT_UI_OWNER_DIR: the O06/O08 galleries
#     were captured by their own slices and stay as committed (re-capturing
#     would churn the already-merged owner artifacts); capture tests skip.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/R3-demo
STAMP=.cache/evidence-stages/R3-demo
PY=.venv/bin/python
mkdir -p "$EV/junit" "$EV/boundary-frames" "$STAMP"
FORCE="${FOLDERCHAT_FORCE:-0}"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

stage() { [ "$FORCE" = 1 ] && return 0; [ -f "$STAMP/$1" ] && return 1; return 0; }
mark() { date -u +%Y-%m-%dT%H:%M:%SZ > "$STAMP/$1"; }
log() { echo "$@" | tee -a "$EV/green.log"; }
hostctx() { echo "host context: cpu.max=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo '?') loadavg=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo '?') date=$(date -u +%FT%TZ)"; }

RUFF_TARGETS="src tests scripts/gen_fixtures.py scripts/gen_s4_language_fixtures.py scripts/fetch_model.py scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_s0_summary.py scripts/gen_s1_summary.py scripts/gen_s2_summary.py scripts/gen_s3_summary.py scripts/gen_s4_summary.py scripts/gen_s5_summary.py scripts/gen_s5_conformance.py scripts/gen_r2_conv_summary.py scripts/gen_r2_ui_summary.py scripts/gen_r2_demo_summary.py scripts/gen_r3_ui_summary.py scripts/gen_r3_demo_summary.py scripts/run_r2_conv_eval.py scripts/run_r2_ui_a11y.py scripts/capture_ui_gallery.py scripts/r2_ui_negative_probes.py scripts/r2_demo_negative_probes.py scripts/r3_demo_negative_probes.py scripts/demo_web_s1.py scripts/demo_web_s2.py scripts/s1_negative_probes.py scripts/s2_negative_probes.py scripts/s3_negative_probes.py scripts/s4_negative_probes.py scripts/s5_negative_probes.py scripts/r2_negative_probes.py scripts/audit_deps.py scripts/make_demo_video.py scripts/make_demo_video_r2.py scripts/make_demo_video_r3.py scripts/verify_r2_demo_video.py scripts/verify_r3_demo_video.py scripts/run_s4_language_eval.py scripts/ui_validate.py scripts/gen_ui_selftest_fixtures.py scripts/r3_ui_negative_probes.py"

if stage lint; then
  echo "== lint: ruff + mypy ==" | tee "$EV/green.log"
  $PY -m ruff check --no-cache $RUFF_TARGETS 2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  $PY -m mypy 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  log "ruff=$RUFF mypy=$MYPY"
fi

if stage demo-video-driver; then
  log "== demo video (A38/O09): the ONE continuous real run on the round-3 personality UI — terminal adds (real pty) + the browser thread flow, recorded with in-run assertions incl. the personality's own copy =="
  hostctx | tee -a "$EV/green.log"
  export FOLDERCHAT_DEMO_VIDEO_DIR=.cache/demo-video/r3
  FOLDERCHAT_RUN_BENCH=1 $PY -m pytest tests/e2e/web/test_demo_video_r3.py \
    --junitxml="$EV/junit/chromium-demo.staging.xml" -q -s 2>&1 | tee "$EV/chromium-demo.log" | tail -4 | tee -a "$EV/green.log"
  DRIVE=${PIPESTATUS[0]}
  [ "$DRIVE" = 0 ] && mv "$EV/junit/chromium-demo.staging.xml" "$EV/junit/chromium-demo.xml" && mark demo-video-driver
  log "demo-video driver exit=$DRIVE (the video records a PASSING run; a failure here is a real failure — never re-enacted)"
fi

if stage demo-video-builder; then
  log "== demo video builder: cut by markers, captioned, compressed ONLY on the slow terminal stages (factors from real durations, on screen), hard <=15MB 720p, GIF comparison, manifest + the supersedes retirement record + the personality copy asserted in-run =="
  $PY scripts/make_demo_video_r3.py 2>&1 | tee "$EV/video-build.log" | tail -16 | tee -a "$EV/green.log"
  BUILD=${PIPESTATUS[0]}
  log "demo-video builder exit=$BUILD (hard-fails if the 15MB budget is blown)"
  [ "$BUILD" = 0 ] && mark demo-video-builder
fi

if stage demo-video-verify; then
  log "== structural verification (frame math, luminance, caption-band presence, null decode, manifest agreement) + the committed boundary frames =="
  $PY scripts/verify_r3_demo_video.py 2>&1 | tee "$EV/video-structural-verify.log" | tail -6 | tee -a "$EV/green.log"
  VERIFY=${PIPESTATUS[0]}
  log "structural verification exit=$VERIFY (NOT human-watched — the caveat is in the log; the O09 owner review is the visual confirmation)"
  [ "$VERIFY" = 0 ] && mark demo-video-verify
fi

if stage retirement; then
  log "== the R2-record retirement (the owner's keep-the-latest rule): git rm the old video once the replacement is committed; every reference already updated =="
  if [ -f docs/demo/folderchat-demo-r2.mp4 ] && git ls-files --error-unmatch docs/demo/folderchat-demo-r2.mp4 >/dev/null 2>&1; then
    git rm -q docs/demo/folderchat-demo-r2.mp4
    log "git rm docs/demo/folderchat-demo-r2.mp4 — done (the round-2 record retired; its history: docs/evidence/R2-demo/)"
  else
    log "docs/demo/folderchat-demo-r2.mp4 already absent from the tree/index — the retirement is already performed"
  fi
  [ ! -f docs/demo/folderchat-demo-r2.mp4 ] && mark retirement
fi

if stage fast; then
  log "== pytest fast (no model inference; the S0..R3-ui regression + the re-pointed A19 + A35 keep-the-latest gates + the new A38 gate) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast" \
    --junitxml="$EV/junit/host-fast.staging.xml" -q 2>&1 | tail -12 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host-fast.staging.xml" "$EV/junit/host-fast.xml" && mark fast
  log "fast exit=$FAST"
fi

if stage negative; then
  echo "== negative controls (expected == observed; PASS=*** the gate bit exactly) ==" | tee "$EV/negative.log"
  $PY scripts/r3_demo_negative_probes.py 2>&1 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  echo "-- prior-slice CLI control (re-verified on this tree) --" | tee -a "$EV/negative.log"
  Q1001=$(printf 'x%.0s' {1..1001})
  DATA_NEG=$(mktemp -d)/fc-neg
  FOLDERCHAT_DATA_DIR="$DATA_NEG" $PY -m folderchat ask "$Q1001" >/dev/null 2>/tmp/r3-demo-neg1.err; OBS1=$?
  echo "-- folderchat ask <1001 chars>  EXPECTED exit=2  OBSERVED exit=$OBS1" | tee -a "$EV/negative.log"
  cat /tmp/r3-demo-neg1.err | tee -a "$EV/negative.log"
  echo "-- pytest negative suite (incl. the A24 prompt-fit/timeout controls and the A30 conversation-window controls, real model) --" | tee -a "$EV/negative.log"
  $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -6 | tee -a "$EV/negative.log"
  NEGSUITE=${PIPESTATUS[0]}
  [ "$NEG" = 0 ] && [ "$OBS1" = 2 ] && [ "$NEGSUITE" = 0 ] \
    && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  log "negative exit=$NEG cli-control=$OBS1 suite=$NEGSUITE"
fi

if stage host-slow; then
  log "== pytest host-slow (the S0..R2 regression trio + the conversation HTTP + lifecycle flows; real models) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests/integration tests/eval/test_retrieval_eval.py tests/e2e/test_cli.py tests/e2e/test_serve.py \
    tests/e2e/test_drive_cli.py tests/e2e/test_injection.py tests/e2e/test_offline_ask.py tests/e2e/test_language_ask.py \
    tests/e2e/test_conv_lifecycle.py \
    -m "slow" --junitxml="$EV/junit/host-slow.staging.xml" -q 2>&1 | tee "$EV/slow-host.log" | tail -20 | tee -a "$EV/green.log"
  SLOW=${PIPESTATUS[0]}
  [ "$SLOW" = 0 ] && mv "$EV/junit/host-slow.staging.xml" "$EV/junit/host-slow.xml" && mark host-slow
  log "host-slow exit=$SLOW"
fi

if stage chromium-main; then
  log "== chromium: A08/A09/A20 ask->cite->share (S1 regression; localhost server) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests/e2e/web/test_ask_share.py --junitxml="$EV/junit/chromium-main.staging.xml" -q \
    2>&1 | tee "$EV/chromium-main.log" | tail -12 | tee -a "$EV/green.log"
  RC=${PIPESTATUS[0]}
  [ "$RC" = 0 ] && mv "$EV/junit/chromium-main.staging.xml" "$EV/junit/chromium-main.xml" && mark chromium-main
  log "chromium-main exit=$RC"
fi

if stage chromium-conv; then
  log "== chromium: the conversation thread UI (A28; S6 regression on the round-3 kit) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests/e2e/web/test_conv_ui.py --junitxml="$EV/junit/chromium-conv.staging.xml" -q \
    2>&1 | tee "$EV/chromium-conv.log" | tail -12 | tee -a "$EV/green.log"
  RC=${PIPESTATUS[0]}
  [ "$RC" = 0 ] && mv "$EV/junit/chromium-conv.staging.xml" "$EV/junit/chromium-conv.xml" && mark chromium-conv
  log "chromium-conv exit=$RC"
fi

if stage chromium-ui; then
  log "== chromium: the R2 design-pass gates on the round-3 kit (A31/A32 re-verified: theme, keyboard, states, contrast smoke) — WITHOUT the owner-gallery env: O06/O08 stay as committed =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests/e2e/web/test_ui_design.py --junitxml="$EV/junit/chromium-ui.staging.xml" -q \
    2>&1 | tee "$EV/chromium-ui.log" | tail -12 | tee -a "$EV/green.log"
  RC=${PIPESTATUS[0]}
  [ "$RC" = 0 ] && mv "$EV/junit/chromium-ui.staging.xml" "$EV/junit/chromium-ui.xml" && mark chromium-ui
  log "chromium-ui exit=$RC"
fi

if stage chromium-lan; then
  log "== chromium: A22/A26 phone flows (S1 regression; --lan, token; uploads on their own /upload screen) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests/e2e/web/test_lan_flows.py --junitxml="$EV/junit/chromium-lan.staging.xml" -q \
    2>&1 | tee "$EV/chromium-lan.log" | tail -12 | tee -a "$EV/green.log"
  RC=${PIPESTATUS[0]}
  [ "$RC" = 0 ] && mv "$EV/junit/chromium-lan.staging.xml" "$EV/junit/chromium-lan.xml" && mark chromium-lan
  log "chromium-lan exit=$RC"
fi

if stage chromium-drive; then
  log "== chromium: the S2 Drive phone flows (A26 synced-Drive citation, offer/notice, unshare->gone) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests/e2e/web/test_drive_flows.py --junitxml="$EV/junit/chromium-drive.staging.xml" -q \
    2>&1 | tee "$EV/chromium-drive.log" | tail -15 | tee -a "$EV/green.log"
  RC=${PIPESTATUS[0]}
  [ "$RC" = 0 ] && mv "$EV/junit/chromium-drive.staging.xml" "$EV/junit/chromium-drive.xml" && mark chromium-drive
  log "chromium-drive exit=$RC"
fi

if stage chromium-slm; then
  log "== chromium: the written-answer opt-in trio (S1 regression; owner-directed measured-budget pattern; real SLM asks, minutes under co-tenant load) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests/e2e/web/test_slm_stream.py --junitxml="$EV/junit/chromium-slm.staging.xml" -q \
    2>&1 | tee "$EV/chromium-slm.log" | tail -15 | tee -a "$EV/green.log"
  RC=${PIPESTATUS[0]}
  [ "$RC" = 0 ] && mv "$EV/junit/chromium-slm.staging.xml" "$EV/junit/chromium-slm.xml" && mark chromium-slm
  log "chromium-slm exit=$RC"
fi

if stage demo; then
  log "== demo (the S0..S4 observable results on this tree: add, ask, cite, unshare->gone, injection, offline, languages) =="
  FOLDERCHAT_DEMO_LOG="$EV/demo.log" bash scripts/demo.sh 2>&1 | tee -a "$EV/green.log"
  DEMO=${PIPESTATUS[0]}
  [ "$DEMO" = 0 ] && mark demo
  log "demo exit=$DEMO"
fi

if stage versions; then
  log "== versions.json =="
  {
    echo "{"
    echo '  "generated": "'"$(date -u +%Y-%m-%dT%H:%M:%SZ)"'",'
    echo '  "python": "' $($PY --version 2>&1 | awk '{print $2}')'",'
    echo '  "platform": "'"$($PY -c 'import platform; print(platform.platform())')'"','
    echo '  "ffmpeg": "'"$(ffmpeg -version 2>/dev/null | head -1 | sed 's/ Copyright.*//')'"','
    echo '  "packages": {'
    $PY -m pip freeze --local 2>/dev/null | grep -v "^-e" | sort | awk -F== '{printf "    \"%s\": \"%s\",\n", $1, $2}' | sed '$ s/,$//'
    echo "  },"
    sha() { $PY -c "import hashlib;print(hashlib.sha256(open('$1','rb').read()).hexdigest())"; }
    echo "  \"vendored_web_assets\": {"
    echo "    \"htmx.min.js\": \"$(sha src/folderchat/static/vendor/htmx.min.js)\","
    echo "    \"tokens.css\": \"$(sha src/folderchat/static/ui/tokens.css)\","
    echo "    \"components.css\": \"$(sha src/folderchat/static/ui/components.css)\","
    echo "    \"app.css\": \"$(sha src/folderchat/static/app.css)\","
    echo "    \"app.js\": \"$(sha src/folderchat/static/app.js)\","
    echo "    \"copy.json\": \"$(sha src/folderchat/static/copy.json)\","
    echo "    \"license\": \"Zero-Clause BSD (htmx.org) + in-house CSS/JS - see src/folderchat/static/vendor/LICENSES.md\""
    echo "  }"
    echo "}"
  } > "$EV/versions.json"
  mark versions
fi

if stage summary; then
  log "== gen_r3_demo_summary.py (every acceptance status COMPUTED from the R3-demo JUnit; all refs must resolve) =="
  $PY scripts/gen_r3_demo_summary.py 2>&1 | tee -a "$EV/green.log"
  SUM=${PIPESTATUS[0]}
  [ "$SUM" = 0 ] && mark summary
  log "summary exit=$SUM"
fi

MISSING=0
for s in lint demo-video-driver demo-video-builder demo-video-verify retirement fast negative host-slow chromium-main chromium-conv chromium-ui chromium-lan chromium-drive chromium-slm demo versions summary; do
  if [ ! -f "$STAMP/$s" ]; then echo "STAGE NOT GREEN: $s"; MISSING=1; fi
done
if [ "$MISSING" = 0 ]; then
  echo "ALL STAGES GREEN — R3-demo evidence complete (the re-record + manifest + structural receipts + the retirement, committed paths verified)"
else
  echo "EVIDENCE INCOMPLETE (see above)"
fi
exit "$MISSING"
