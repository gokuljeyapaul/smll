#!/usr/bin/env bash
# Demo2 final evidence run — the proven stage-marker pattern (idempotent; each
# stage stamps .cache/evidence-stages/Demo2/<stage> and is skipped when already
# green). Produces everything docs/evidence/Demo2/ needs: green.log, junit/*.xml,
# the demo re-record on the CURRENT app (driver + builder + the structural
# verification), the same-path retirement of the S8-era record (the manifest's
# supersedes entry; the owner's keep-the-latest rule, the postclip DV2
# precedent), the fast/negative/e2e-web re-runs with the re-pointed A21 gates
# included, versions.json; gen_demo2_summary.py finishes the digest-matched
# summary.json after all stages are green (the ledger/milestone flip happens
# BEFORE the summary stage per the convention: milestone flip + summary.json
# land in the SAME commit).
#
# Stage notes:
#   - demo-video-driver re-records the WHOLE demo in this run (the committed
#     junit, browser.webm-derived mp4, manifest, structural-verify log and
#     boundary frames all come from THIS stage — one continuous real run of
#     the CURRENT app: the cascade default triage, the two-step approval, the
#     self-hosted Nunito Sans; in-run assertions make it a PASSING-run record).
#   - demo-video-builder OVERWRITES docs/demo/inboxpilot-demo.mp4 at the same
#     path (the postclip DV2 precedent) and refreshes the manifest with the
#     supersedes record of the retired S8-era record — hard-fails if the 15 MB
#     budget is blown.
#   - the fast/negative/e2e-web stages re-run the prior regression on this
#     tree (the S4 injection + A19 offline rows included) plus the re-pointed
#     A21 conformance gates, which verify the CURRENT record at the same
#     strength as before (nothing loosened).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
EV=docs/evidence/Demo2
STAMP=.cache/evidence-stages/Demo2
PY=.venv/bin/python
mkdir -p "$EV/junit" "$EV/boundary-frames" "$STAMP"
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
  scripts/verify_evidence.py scripts/gen_versions.py \
  scripts/gen_s8_summary.py scripts/gen_s8_conformance.py \
  scripts/make_demo_video_s8.py scripts/verify_s8_demo_video.py \
  scripts/make_demo_video_demo2.py scripts/verify_demo2_video.py \
  scripts/gen_demo2_summary.py"

# the demo-video driver is recorded exactly once, by its own stage (bench
# marker); the suite stages skip it via the marker (a re-run would re-record)
DEMO_DRIVER=tests/e2e/web/test_demo_video_demo2.py

if stage lint; then
  echo "== lint: ruff + mypy (fresh caches) == " | tee "$EV/green.log"
  .venv/bin/ruff check --no-cache $RUFF_TARGETS 2>&1 | tee -a "$EV/green.log"
  RUFF=${PIPESTATUS[0]}
  .venv/bin/mypy --no-incremental --cache-dir="${TMPDIR:-/tmp}/inboxpilot-mypy-cache" 2>&1 | tee -a "$EV/green.log"
  MYPY=${PIPESTATUS[0]}
  [ "$RUFF" = 0 ] && [ "$MYPY" = 0 ] && mark lint
  log "ruff=$RUFF mypy=$MYPY"
fi

if stage demo-video-driver; then
  log "== demo video (A21/O04, the Demo2 re-record): the ONE continuous real run on the CURRENT app — the cascade triage, the two-step approval, the bundled font; terminal pty sessions + the browser flow, recorded with in-run assertions =="
  hostctx
  INBOXPILOT_RUN_BENCH=1 INBOXPILOT_DEMO_VIDEO_DIR=.cache/demo-video/demo2 \
    $PY -m pytest "$DEMO_DRIVER" \
    --junitxml="$EV/junit/web-demo.staging.xml" -q -s 2>&1 | tee "$EV/chromium-demo.log" | tail -6
  DRIVE=${PIPESTATUS[0]}
  [ "$DRIVE" = 0 ] && mv "$EV/junit/web-demo.staging.xml" "$EV/junit/web-demo.xml" && mark demo-video-driver
  log "demo-video driver exit=$DRIVE (the video records a PASSING run; a failure here is a real failure — never re-enacted)"
fi

if stage demo-video-builder; then
  log "== demo video builder: cut by markers, captioned, time-compressed ONLY on the inherently slow stages (factors from the REAL durations, on screen), the SAME-PATH overwrite of the retired S8-era record + the manifest's supersedes record, hard <=15MB 720p, GIF comparison =="
  INBOXPILOT_DEMO_VIDEO_DIR=.cache/demo-video/demo2 $PY scripts/make_demo_video_demo2.py 2>&1 | tee "$EV/video-build.log" | tail -16 | tee -a "$EV/green.log"
  BUILD=${PIPESTATUS[0]}
  log "demo-video builder exit=$BUILD (hard-fails if the 15MB budget is blown)"
  [ "$BUILD" = 0 ] && mark demo-video-builder
fi

if stage demo-video-verify; then
  log "== structural verification (frame math, luminance, caption-band presence, null decode, manifest agreement, the retirement record) + the committed boundary frames =="
  $PY scripts/verify_demo2_video.py 2>&1 | tee "$EV/video-structural-verify.stdout" | tail -8 | tee -a "$EV/green.log"
  VER=${PIPESTATUS[0]}
  log "structural verification exit=$VER (NOT human-watched — the caveat is in the log; the owner's O04 review is the visual confirmation)"
  [ "$VER" = 0 ] && mark demo-video-verify
fi

if stage fast; then
  log "== pytest fast (the prior regression + the re-pointed A21 gates verifying the CURRENT record at the same strength) =="
  hostctx
  $PY -m pytest tests -m "fast" \
    --junitxml="$EV/junit/host.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  FAST=${PIPESTATUS[0]}
  [ "$FAST" = 0 ] && mv "$EV/junit/host.staging.xml" "$EV/junit/host.xml" && mark fast
  log "fast exit=$FAST"
fi

if stage negative; then
  echo "== negative controls (the S4 injection + A19 offline seeded violations prove the fail-closed guards; a control passes when observed exit == expected) == " | tee "$EV/negative.log"
  $PY -m pytest tests/negative -m "fast or slow" --junitxml="$EV/junit/negative.staging.xml" -q 2>&1 | tail -3 | tee -a "$EV/negative.log"
  NEG=${PIPESTATUS[0]}
  [ "$NEG" = 0 ] && mv "$EV/junit/negative.staging.xml" "$EV/junit/negative.xml" && mark negative
  echo "negative exit=$NEG (junit promoted only when the seeded violations are all caught)" | tee -a "$EV/negative.log"
fi

if stage e2e-web; then
  log "== e2e web (the browser flows incl. the two-step approval + exactly-once rows on the current UI) =="
  $PY -m pytest tests/e2e/web -m "fast" --junitxml="$EV/junit/web.staging.xml" -q 2>&1 | tail -4 | tee -a "$EV/green.log"
  WEB=${PIPESTATUS[0]}
  [ "$WEB" = 0 ] && mv "$EV/junit/web.staging.xml" "$EV/junit/web.xml" && mark e2e-web
  log "e2e-web exit=$WEB"
fi

if stage versions; then
  log "== versions.json (dependency closure + model metadata from the GGUF bytes) =="
  $PY scripts/gen_versions.py --slice Demo2 2>&1 | tee -a "$EV/green.log"
  V=${PIPESTATUS[0]}
  [ "$V" = 0 ] && mark versions
  log "versions exit=$V"
fi

if stage summary; then
  log "== gen_demo2_summary.py (A21 restated on the Demo2 record, COMPUTED from the committed Demo2 JUnit; requires the ledger/milestone flip first) =="
  $PY scripts/gen_demo2_summary.py 2>&1 | tee -a "$EV/green.log"
  SU=${PIPESTATUS[0]}
  [ "$SU" = 0 ] && mark summary
  log "summary exit=$SU"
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
for s in lint demo-video-driver demo-video-builder demo-video-verify fast negative e2e-web versions summary verify; do
  if [ ! -f "$STAMP/$s" ]; then echo "STAGE NOT GREEN: $s" | tee -a "$EV/green.log"; MISSING=1; fi
done
if [ "$MISSING" = 0 ]; then
  echo "ALL STAGES GREEN — Demo2 evidence complete (the re-record + the same-path retirement + the re-pointed gates verified)" | tee -a "$EV/green.log"
else
  echo "EVIDENCE INCOMPLETE (see above)" | tee -a "$EV/green.log"
fi
exit "$MISSING"
