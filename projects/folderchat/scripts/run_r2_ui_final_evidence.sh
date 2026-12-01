#!/usr/bin/env bash
# R2-ui final evidence run — the proven stage-marker pattern (idempotent; each
# stage stamps .cache/evidence-stages/R2-ui/<stage> and is skipped when already
# green). Produces everything docs/evidence/R2-ui/ needs: green.log, junit/*.xml,
# negative.log, the MEASURED a11y receipts (contrast both themes x both viewports
# on every surface + the keyboard flow), the A18 audit (CLEAN + the seeded
# control), the O06 AFTER gallery from the passing chromium-ui run, versions.json;
# the conversation eval is re-run WITH the folded-in additions (passages
# gold-surfacing + the multi-turn injection trap) and committed;
# gen_r2_ui_summary.py finishes summary.json after all stages are green.
#
# Stage notes:
#   - conv-eval runs BEFORE fast: tests/unit/test_conv_eval_evidence.py (in the
#     fast stage) validates the committed evidence, so the evidence must exist
#     first. It runs the real pinned model (minutes per conversational item
#     under co-tenant load) and indexes the fixture corpus into a scratch dir.
#   - the fast/negative/host-slow/chromium stages re-run the FULL prior-slice
#     regression on this tree (every earlier A-ID stays green) plus the new
#     design-pass tests.
#   - chromium-ui sets FOLDERCHAT_UI_OWNER_DIR so the O06 AFTER gallery is
#     captured from the PASSING run.
#   - the a11y stage runs the receipts tool (writes docs/evidence/R2-ui/a11y/)
#     and its seeded-violation negative control.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/R2-ui
STAMP=.cache/evidence-stages/R2-ui
PY=.venv/bin/python
mkdir -p "$EV/junit" "$EV/a11y" "$STAMP"
FORCE="${FOLDERCHAT_FORCE:-0}"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

stage() { [ "$FORCE" = "1" ] && return 0; [ -f "$STAMP/$1" ] && return 1; return 0; }
mark() { date -u +%Y-%m-%dT%H:%M:%SZ > "$STAMP/$1"; }
log() { echo "$@" | tee -a "$EV/green.log"; }
hostctx() { echo "host context: cpu.max=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo '?') loadavg=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo '?') date=$(date -u +%FT%TZ)"; }

RUFF_TARGETS="src tests scripts/gen_fixtures.py scripts/gen_s4_language_fixtures.py scripts/fetch_model.py scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_s0_summary.py scripts/gen_s1_summary.py scripts/gen_s2_summary.py scripts/gen_s3_summary.py scripts/gen_s4_summary.py scripts/gen_s5_summary.py scripts/gen_s5_conformance.py scripts/gen_r2_conv_summary.py scripts/gen_r2_ui_summary.py scripts/run_r2_conv_eval.py scripts/run_r2_ui_a11y.py scripts/capture_ui_gallery.py scripts/r2_ui_negative_probes.py scripts/demo_web_s1.py scripts/demo_web_s2.py scripts/s1_negative_probes.py scripts/s2_negative_probes.py scripts/s3_negative_probes.py scripts/s4_negative_probes.py scripts/s5_negative_probes.py scripts/r2_negative_probes.py scripts/audit_deps.py scripts/make_demo_video.py scripts/run_s4_language_eval.py"

if stage lint; then
  echo "== lint: ruff + mypy ==" | tee "$EV/green.log"
  $PY -m ruff check --no-cache $RUFF_TARGETS 2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  $PY -m mypy 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  log "ruff=$RUFF mypy=$MYPY"
fi

if stage conv-eval; then
  log "== conv-eval (A27/A30/A34 MEASURED): deterministic resolution + retrieval contrast + passages gold-surfacing + the multi-turn injection trap + SLM rewrite + SLM conversational + bounded window; ship rule applied by machine =="
  hostctx | tee -a "$EV/green.log"
  $PY scripts/run_r2_conv_eval.py 2>&1 | tee "$EV/conv-eval.log" | tail -12 | tee -a "$EV/green.log"
  EVALRC=${PIPESTATUS[0]}
  log "conv-eval exit=$EVALRC (real pinned model; minutes per conversational item under co-tenant load)"
  [ "$EVALRC" = 0 ] && mark conv-eval
fi

if stage conv-eval-verify; then
  log "== conv-eval-verify: the committed conversation eval (incl. the folded-in additions) reproduces on this tree (no SLM) =="
  hostctx | tee -a "$EV/green.log"
  $PY scripts/run_r2_conv_eval.py --verify 2>&1 | tee -a "$EV/green.log"
  VERIFY=${PIPESTATUS[0]}
  [ "$VERIFY" = 0 ] && mark conv-eval-verify
  log "conv-eval-verify exit=$VERIFY"
fi

if stage a11y; then
  log "== a11y receipts (A32 MEASURED): contrast on every surface, both themes x both viewports + the keyboard flow; then the seeded-violation detector control =="
  hostctx | tee -a "$EV/green.log"
  $PY scripts/run_r2_ui_a11y.py 2>&1 | tee "$EV/a11y.log" | tail -8 | tee -a "$EV/green.log"
  A11Y=${PIPESTATUS[0]}
  echo "-- seeded-violation negative control (a11y detector; expected exit 0 = the planted low-contrast pair was CAUGHT) --" | tee -a "$EV/a11y.log"
  $PY scripts/run_r2_ui_a11y.py --negative-control 2>&1 | tee -a "$EV/a11y.log" | tee -a "$EV/negative.log"
  NCTRL=${PIPESTATUS[0]}
  [ "$A11Y" = 0 ] && [ "$NCTRL" = 0 ] && mark a11y
  log "a11y exit=$A11Y negative-control=$NCTRL"
fi

if stage audit; then
  log "== audit (A18/A33): dependency/license/telemetry/model-pin — real tree CLEAN, then the seeded negative control =="
  hostctx | tee -a "$EV/green.log"
  $PY scripts/audit_deps.py --write-evidence "$EV" 2>&1 | tee -a "$EV/green.log"
  AUDIT=${PIPESTATUS[0]}
  $PY scripts/audit_deps.py --seed-violation --write-evidence "$EV" 2>&1 | tee -a "$EV/green.log"
  SEED=${PIPESTATUS[0]}
  log "audit exit=$AUDIT (real tree, 0 == CLEAN); seeded-control exit=$SEED (1 == every detector class TRIPPED, the expected negative control; 0 or 2 would be a broken gate)"
  [ "$AUDIT" = 0 ] && [ "$SEED" = 1 ] && mark audit
fi

if stage fast; then
  log "== pytest fast (no model inference; S0..S6 regression + the design-pass unit/config/eval-evidence gates) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast" \
    --junitxml="$EV/junit/host-fast.staging.xml" -q 2>&1 | tail -12 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host-fast.staging.xml" "$EV/junit/host-fast.xml" && mark fast
  log "fast exit=$FAST"
fi

if stage negative; then
  echo "== negative controls (expected == observed; PASS == the gate bit exactly) ==" | tee "$EV/negative.log"
  $PY scripts/r2_ui_negative_probes.py 2>&1 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  echo "-- prior-slice CLI control (re-verified on this tree) --" | tee -a "$EV/negative.log"
  Q1001=$(printf 'x%.0s' {1..1001})
  DATA_NEG=$(mktemp -d)/fc-neg
  FOLDERCHAT_DATA_DIR="$DATA_NEG" $PY -m folderchat ask "$Q1001" >/dev/null 2>/tmp/r2-ui-neg1.err; OBS1=$?
  echo "-- folderchat ask <1001 chars>  EXPECTED exit=2  OBSERVED exit=$OBS1" | tee -a "$EV/negative.log"
  cat /tmp/r2-ui-neg1.err | tee -a "$EV/negative.log"
  echo "-- pytest negative suite (incl. the A24 prompt-fit/timeout controls and the A30 conversation-window controls, real model) --" | tee -a "$EV/negative.log"
  $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -6 | tee -a "$EV/negative.log"
  NEGSUITE=${PIPESTATUS[0]}
  [ "$NEG" = 0 ] && [ "$OBS1" = 2 ] && [ "$NEGSUITE" = 0 ] \
    && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  log "negative exit=$NEG cli-control=$OBS1 suite=$NEGSUITE"
fi

if stage host-slow; then
  log "== pytest host-slow (S0..S6 regression trio + the conversation HTTP + lifecycle flows; real models) =="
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
  log "== chromium: the conversation thread UI (A28; S6 regression) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests/e2e/web/test_conv_ui.py --junitxml="$EV/junit/chromium-conv.staging.xml" -q \
    2>&1 | tee "$EV/chromium-conv.log" | tail -12 | tee -a "$EV/green.log"
  RC=${PIPESTATUS[0]}
  [ "$RC" = 0 ] && mv "$EV/junit/chromium-conv.staging.xml" "$EV/junit/chromium-conv.xml" && mark chromium-conv
  log "chromium-conv exit=$RC"
fi

if stage chromium-ui; then
  log "== chromium: the design-pass gates (A31/A32) + the O06 AFTER gallery from the passing run =="
  hostctx | tee -a "$EV/green.log"
  FOLDERCHAT_UI_OWNER_DIR="$EV/owner" $PY -m pytest tests/e2e/web/test_ui_design.py \
    --junitxml="$EV/junit/chromium-ui.staging.xml" -q \
    2>&1 | tee "$EV/chromium-ui.log" | tail -12 | tee -a "$EV/green.log"
  RC=${PIPESTATUS[0]}
  [ "$RC" = 0 ] && mv "$EV/junit/chromium-ui.staging.xml" "$EV/junit/chromium-ui.xml" && mark chromium-ui
  log "chromium-ui exit=$RC (O06 AFTER artifacts in $EV/owner/after/)"
fi

if stage chromium-lan; then
  log "== chromium: A22/A26 phone flows (S1 regression; --lan, token) =="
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
  log "== chromium: the SLM opt-in UI trio (S1 regression; owner-directed measured-budget pattern) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests/e2e/web/test_slm_stream.py --junitxml="$EV/junit/chromium-slm.staging.xml" -q \
    2>&1 | tee "$EV/chromium-slm.log" | tail -15 | tee -a "$EV/green.log"
  RC=${PIPESTATUS[0]}
  [ "$RC" = 0 ] && mv "$EV/junit/chromium-slm.staging.xml" "$EV/junit/chromium-slm.xml" && mark chromium-slm
  log "chromium-slm exit=$RC (real SLM asks; minutes under co-tenant load)"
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
    echo '  "platform": "'"$($PY -c 'import platform; print(platform.platform())')"'",'
    echo '  "ffmpeg": "'"$(ffmpeg -version 2>/dev/null | head -1 | sed 's/ Copyright.*//')"'",'
    echo '  "packages": {'
    $PY -m pip freeze --local 2>/dev/null | grep -v "^-e" | sort | awk -F== '{printf "    \"%s\": \"%s\",\n", $1, $2}' | sed '$ s/,$//'
    echo "  },"
    HTMX_SHA="$($PY -c 'import hashlib;print(hashlib.sha256(open("src/folderchat/static/vendor/htmx.min.js","rb").read()).hexdigest())')"
    CSS_SHA="$($PY -c 'import hashlib;print(hashlib.sha256(open("src/folderchat/static/app.css","rb").read()).hexdigest())')"
    JS_SHA="$($PY -c 'import hashlib;print(hashlib.sha256(open("src/folderchat/static/app.js","rb").read()).hexdigest())')"
    echo "  \"vendored_web_assets\": {"
    echo "    \"htmx.min.js\": \"$HTMX_SHA\","
    echo "    \"app.css\": \"$CSS_SHA\","
    echo "    \"app.js\": \"$JS_SHA\","
    echo "    \"license\": \"Zero-Clause BSD (htmx.org) + in-house CSS/JS - see src/folderchat/static/vendor/LICENSES.md\""
    echo "  }"
    echo "}"
  } > "$EV/versions.json"
  mark versions
fi

if stage summary; then
  log "== gen_r2_ui_summary.py (every acceptance status COMPUTED from the R2-ui JUnit; all refs must resolve) =="
  $PY scripts/gen_r2_ui_summary.py 2>&1 | tee -a "$EV/green.log"
  SUM=${PIPESTATUS[0]}
  [ "$SUM" = 0 ] && mark summary
  log "summary exit=$SUM"
fi

MISSING=0
for s in lint conv-eval conv-eval-verify a11y audit fast negative host-slow chromium-main chromium-conv chromium-ui chromium-lan chromium-drive chromium-slm demo versions summary; do
  if [ ! -f "$STAMP/$s" ]; then echo "STAGE NOT GREEN: $s"; MISSING=1; fi
done
if [ "$MISSING" = 0 ]; then
  echo "ALL STAGES GREEN — R2-ui evidence complete (summary.json + the measured a11y receipts + the re-measured conversation eval + the O06 gallery committed paths verified)"
else
  echo "EVIDENCE INCOMPLETE (see above)"
fi
exit "$MISSING"
