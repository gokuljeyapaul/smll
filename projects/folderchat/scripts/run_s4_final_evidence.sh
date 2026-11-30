#!/usr/bin/env bash
# S4 final evidence run — the proven stage-marker pattern (idempotent; each stage
# stamps .cache/evidence-stages/S4/<stage> and is skipped when already green).
# Produces everything docs/evidence/S4/ needs: green.log, junit/*.xml, negative.log,
# demo.log, versions.json; gen_s4_summary.py finishes summary.json after all
# stages are green.
#
# Stage costs on the building host: the per-language evals (docs/evidence/S4/
# eval/*.json) are produced by scripts/run_s4_language_eval.py BEFORE this run
# (their SLM subsets are real model asks); the lang-verify stage recomputes each
# language's retrieval+answer verdicts on the final tree and asserts they
# reproduce. host-slow runs the real-model regression (S0 trio + S1 serve/http +
# S2 Drive flows + S3 injection/offline + the S4 language asks); the chromium
# stages re-run the S1/S2 browser regressions.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S4
STAMP=.cache/evidence-stages/S4
PY=.venv/bin/python
mkdir -p "$EV/junit" "$STAMP"
FORCE="${FOLDERCHAT_FORCE:-0}"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

stage() { [ "$FORCE" = "1" ] && return 0; [ -f "$STAMP/$1" ] && return 1; return 0; }
mark() { date -u +%Y-%m-%dT%H:%M:%SZ > "$STAMP/$1"; }
log() { echo "$@" | tee -a "$EV/green.log"; }
hostctx() { echo "host context: cpu.max=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo '?') loadavg=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo '?') date=$(date -u +%FT%TZ)"; }

if stage lint; then
  echo "== lint: ruff + mypy ==" | tee "$EV/green.log"
  $PY -m ruff check src tests scripts/gen_fixtures.py scripts/gen_s4_language_fixtures.py scripts/fetch_model.py scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_s0_summary.py scripts/gen_s1_summary.py scripts/gen_s2_summary.py scripts/gen_s3_summary.py scripts/gen_s4_summary.py scripts/demo_web_s1.py scripts/demo_web_s2.py scripts/s1_negative_probes.py scripts/s2_negative_probes.py scripts/s3_negative_probes.py scripts/s4_negative_probes.py scripts/run_s4_language_eval.py 2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  $PY -m mypy 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  log "ruff=$RUFF mypy=$MYPY"
fi

if stage fast; then
  log "== pytest fast (no model inference) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast" --junitxml="$EV/junit/host-fast.staging.xml" -q 2>&1 | tail -12 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host-fast.staging.xml" "$EV/junit/host-fast.xml" && mark fast
  log "fast exit=$FAST"
fi

if stage negative; then
  echo "== negative controls (expected == observed; PASS == the gate bit exactly) ==" | tee "$EV/negative.log"
  $PY scripts/s4_negative_probes.py 2>&1 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  echo "-- prior-slice CLI control (re-verified on this tree) --" | tee -a "$EV/negative.log"
  Q1001=$(printf 'x%.0s' {1..1001})
  DATA_NEG=$(mktemp -d)/fc-neg
  FOLDERCHAT_DATA_DIR="$DATA_NEG" $PY -m folderchat ask "$Q1001" >/dev/null 2>/tmp/s4-neg1.err; OBS1=$?
  echo "-- folderchat ask <1001 chars>  EXPECTED exit=2  OBSERVED exit=$OBS1" | tee -a "$EV/negative.log"
  cat /tmp/s4-neg1.err | tee -a "$EV/negative.log"
  echo "-- pytest negative suite --" | tee -a "$EV/negative.log"
  $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -6 | tee -a "$EV/negative.log"
  NEGSUITE=${PIPESTATUS[0]}
  [ "$NEG" = 0 ] && [ "$OBS1" = 2 ] && [ "$NEGSUITE" = 0 ] \
    && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  log "negative exit=$NEG cli-control=$OBS1 suite=$NEGSUITE"
fi

if stage lang-eval-verify; then
  log "== per-language eval verification: recompute retrieval+answer on this tree =="
  hostctx | tee -a "$EV/green.log"
  $PY scripts/run_s4_language_eval.py --verify 2>&1 | tee -a "$EV/green.log"
  VERIFY=${PIPESTATUS[0]}
  [ "$VERIFY" = 0 ] && mark lang-eval-verify
  log "lang-eval-verify exit=$VERIFY (committed verdicts reproduce on the final tree)"
fi

if stage host-slow; then
  log "== pytest host-slow (S0 trio + S1 serve/http + S2 Drive flows + S3 injection/offline + S4 language asks; real models) =="
  hostctx | tee -a "$EV/green.log"
  $PY -m pytest tests/integration tests/e2e/test_cli.py tests/e2e/test_serve.py tests/e2e/test_drive_cli.py \
    tests/e2e/test_injection.py tests/e2e/test_offline_ask.py tests/e2e/test_language_ask.py -m "slow" \
    --junitxml="$EV/junit/host-slow.staging.xml" -q 2>&1 | tee "$EV/slow-host.log" | tail -20 | tee -a "$EV/green.log"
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
  log "chromium-slm exit=$RC (real SLM asks; hours under co-tenant load)"
fi

if stage demo; then
  log "== demo (the S4 observable result: adding a language works or is refused — both measured) =="
  FOLDERCHAT_DEMO_LOG="$EV/demo.log" bash scripts/demo.sh 2>&1 | tee -a "$EV/green.log"
  DEMO=$?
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
    echo '  "packages": {'
    $PY -m pip freeze --local 2>/dev/null | grep -v "^-e" | sort | awk -F== '{printf "    \"%s\": \"%s\",\n", $1, $2}' | sed '$ s/,$//'
    echo "  },"
    echo '  "vendored_web_assets": {'
    echo '    "htmx.min.js": "'"$($PY -c 'import hashlib;print(hashlib.sha256(open("src/folderchat/static/vendor/htmx.min.js","rb").read()).hexdigest())')"'",'
    echo '    "license": "Zero-Clause BSD (htmx.org) — see src/folderchat/static/vendor/LICENSES.md"'
    echo "  }"
    echo "}"
  } > "$EV/versions.json"
  mark versions
fi

MISSING=0
for s in lint fast negative lang-eval-verify host-slow chromium-main chromium-lan chromium-drive chromium-slm demo versions; do
  if [ ! -f "$STAMP/$s" ]; then echo "STAGE NOT GREEN: $s"; MISSING=1; fi
done
if [ "$MISSING" = 0 ]; then
  echo "ALL STAGES GREEN — run scripts/gen_s4_summary.py to finish summary.json"
else
  echo "EVIDENCE INCOMPLETE (see above)"
fi
exit "$MISSING"
