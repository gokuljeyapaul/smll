#!/usr/bin/env bash
# S3 final evidence run - the proven stage-marker pattern (idempotent; each stage
# stamps .cache/evidence-stages/S3/<stage> and is skipped when already green).
# Produces everything docs/evidence/S3/ needs: green.log, junit/*.xml (incl. the
# web-platform split the verifier's token rule needs), negative.log, e2e.log,
# demo.log, versions.json, summary.json. Re-run any time; INBOXPILOT_FORCE=1
# redoes from scratch.
#
# S3 has NO model-role fight (no new model role - the shipped engines and their
# published S0/S1/S2 numbers are unchanged), so there is no bench stage; the
# suites run against the FINAL shipped state. Exit semantics: a stage expected
# to refuse bad input records expected-vs-observed exit codes in negative.log
# (a control passes when observed == expected).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/S3
STAMP=.cache/evidence-stages/S3
PY=.venv/bin/python
mkdir -p "$EV/junit" "$STAMP" artifacts
FORCE="${INBOXPILOT_FORCE:-0}"
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi

stage() { [ "$FORCE" = "1" ] && return 0; [ -f "$STAMP/$1" ] && return 1; return 0; }
mark() { date -u +%Y-%m-%dT%H:%M:%SZ > "$STAMP/$1"; }

echo "S3 final evidence: host context cpu.max=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo '?') loadavg=$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo '?')"

if stage lint; then
  echo "== lint: ruff + mypy (fresh caches) == " | tee -a "$EV/green.log"
  .venv/bin/ruff check --no-cache src tests scripts/gen_fixtures.py scripts/fetch_model.py \
    scripts/verify_evidence.py scripts/gen_ship_rule.py scripts/gen_model_selection.py \
    scripts/gen_s0_summary.py scripts/gen_versions.py scripts/gen_s1_ship_rule.py \
    scripts/gen_s1_selection.py scripts/gen_s1_summary.py scripts/gen_s2_ship_rule.py \
    scripts/gen_s2_selection.py scripts/gen_s2_summary.py scripts/gen_owner_samples.py \
    scripts/gen_s3_summary.py 2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  .venv/bin/mypy --no-incremental --cache-dir="${TMPDIR:-/tmp}/inboxpilot-mypy-cache" 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  echo "ruff=$RUFF mypy=$MYPY" | tee -a "$EV/green.log"
fi

if stage fast; then
  echo "== pytest fast (no model inference; includes the A10/S3 browser flows) == " | tee -a "$EV/green.log"
  $PY -m pytest tests -m "fast" --junitxml="$EV/junit/host-fast.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host-fast.staging.xml" "$EV/junit/host-fast.xml" && mark fast
  echo "fast exit=$FAST" | tee -a "$EV/green.log"
fi

if stage negative; then
  echo "== negative controls (expected refusals; a control passes when observed exit == expected) == " | tee "$EV/negative.log"
  rm -rf /tmp/inboxpilot-s3-neg-db; DB=/tmp/inboxpilot-s3-neg-db/empty.sqlite
  $PY tests/_neg_server.py > /tmp/s3-neg-server.json 2>/dev/null &
  NEGSRV=$!
  sleep 1.5
  NEGPORT=$($PY -c "import json;print(json.load(open('/tmp/s3-neg-server.json'))['port'])")
  INBOXPILOT_IMAP_HOST=127.0.0.1 INBOXPILOT_IMAP_PORT=$NEGPORT \
    INBOXPILOT_IMAP_USER=priya@testmail.example INBOXPILOT_IMAP_PASSWORD=synthetic-app-password-000 \
    INBOXPILOT_IMAP_SSL=0 $PY -m inboxpilot connect --db "$DB" --no-keyring >/tmp/s3neg0.out 2>/tmp/s3neg0.err
  OBS0=$?   # the fake server accepts: expected exit 0 (the control baseline)
  echo "-- connect (the fake mailbox; --no-keyring)  EXPECTED exit=0  OBSERVED exit=$OBS0" | tee -a "$EV/negative.log"
  cat /tmp/s3neg0.err | tee -a "$EV/negative.log"
  $PY -m inboxpilot sync --db "$DB" 2>/tmp/s3neg1.err >/tmp/s3neg1.out; OBS1=$?
  echo "-- sync (no mailbox configured)  EXPECTED exit=1  OBSERVED exit=$OBS1" | tee -a "$EV/negative.log"
  cat /tmp/s3neg1.err | tee -a "$EV/negative.log"
  INBOXPILOT_IMAP_HOST=127.0.0.1 INBOXPILOT_IMAP_PORT=$NEGPORT \
    INBOXPILOT_IMAP_USER=priya@testmail.example INBOXPILOT_IMAP_PASSWORD=synthetic-app-password-000 \
    INBOXPILOT_IMAP_SSL=0 $PY -m inboxpilot sync --db "$DB" --source gmail 2>/tmp/s3neg2.err >/tmp/s3neg2.out; OBS2=$?
  echo "-- sync --source gmail (disabled per D3)  EXPECTED exit=1  OBSERVED exit=$OBS2" | tee -a "$EV/negative.log"
  cat /tmp/s3neg2.err | tee -a "$EV/negative.log"
  INBOXPILOT_IMAP_HOST=127.0.0.1 INBOXPILOT_IMAP_PORT=1 \
    INBOXPILOT_IMAP_USER=priya@testmail.example INBOXPILOT_IMAP_PASSWORD=synthetic-app-password-000 \
    INBOXPILOT_IMAP_SSL=0 $PY -m inboxpilot sync --db "$DB" --retry-attempts 2 --retry-delay 0.01 \
    2>/tmp/s3neg3.err >/tmp/s3neg3.out; OBS3=$?
  echo "-- sync (dead server; bounded retries then fail closed)  EXPECTED exit=1  OBSERVED exit=$OBS3" | tee -a "$EV/negative.log"
  cat /tmp/s3neg3.err | tee -a "$EV/negative.log"
  $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -3 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  [ "$OBS0" = 0 ] && [ "$OBS1" = 1 ] && [ "$OBS2" = 1 ] && [ "$OBS3" = 1 ] && [ "$NEG" = 0 ] \
    && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  echo "negative exit=$NEG (junit promoted only if all observed==expected)" | tee -a "$EV/negative.log"
  kill "$NEGSRV" 2>/dev/null || true
  wait "$NEGSRV" 2>/dev/null || true
fi

if stage slow; then
  echo "== pytest slow (real pinned model, CI subset per D1) == " | tee -a "$EV/green.log"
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
  echo "== demo: the slice's observable result (offline after setup; the fake IMAP server via the e2e suite) == " | tee "$EV/demo.log"
  export PLAYWRIGHT_BROWSERS_PATH=${PLAYWRIGHT_BROWSERS_PATH:-/opt/data/home/.cache/ms-playwright}
  bash scripts/demo.sh 2>&1 | tee -a "$EV/demo.log"
  D=${PIPESTATUS[0]}
  [ "$D" = 0 ] && mark demo
  echo "demo exit=$D" | tee -a "$EV/demo.log"
fi

if stage e2e; then
  echo "== e2e: the S3 flows via the test-suite e2e (CLI + the browser flows) == " | tee "$EV/e2e.log"
  $PY -m pytest tests/e2e tests/integration -m "fast" --ignore=tests/e2e/web \
    --junitxml="$EV/junit/e2e.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/e2e.log"
  E2E=${PIPESTATUS[0]}
  [ "$E2E" = 0 ] && mv "$EV/junit/e2e.staging.xml" "$EV/junit/e2e.xml"
  # the browser (web-platform) flows get their own JUnit at a path carrying the
  # platform token - verify_evidence.py requires web-platform PASS refs to name it
  $PY -m pytest tests/e2e/web -m "fast" --junitxml="$EV/junit/web.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/e2e.log"
  WEB=${PIPESTATUS[0]}
  if [ "$E2E" = 0 ] && [ "$WEB" = 0 ] && [ -f "$EV/junit/web.staging.xml" ] && ! grep -q "<skipped" "$EV/junit/web.staging.xml"; then
    mv "$EV/junit/web.staging.xml" "$EV/junit/web.xml" && mark e2e
  fi
  echo "e2e exit=$E2E web exit=$WEB" | tee -a "$EV/e2e.log"
fi

if stage versions; then
  echo "== versions.json (dependency closure + model metadata from the GGUF bytes) == " | tee -a "$EV/green.log"
  $PY scripts/gen_versions.py --slice S3 2>&1 | tee -a "$EV/green.log"
  V=${PIPESTATUS[0]}
  [ "$V" = 0 ] && mark versions
fi

if stage summary; then
  echo "== summary.json (digest-matched; requires the ledger flip first) == " | tee -a "$EV/green.log"
  $PY scripts/gen_s3_summary.py 2>&1 | tee -a "$EV/green.log"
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

echo "S3 final evidence run complete. Unmarked stages:"
for s in lint fast negative slow host-junit demo e2e versions summary verify; do
  [ -f "$STAMP/$s" ] || echo "  UNMARKED: $s"
done
exit 0
