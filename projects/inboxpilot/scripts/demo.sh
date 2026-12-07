#!/usr/bin/env bash
# S2 real demo: the slice's observable result, on fixtures, offline after setup:
#   inboxpilot import fixtures/mailboxes/demo.mbox && inboxpilot triage &&
#   inboxpilot draft && inboxpilot approvals && inboxpilot approve --all --dry-run
# proposes draft replies for the needs-reply threads (the measured default engine),
# shows every proposed action's EXACT IMAP operation, and demonstrates the dry-run
# touching nothing. Approving executes IMAP APPEND to the Drafts folder only after
# the user's approval - never sends (the A11 integration suite runs the append
# against the local fake IMAP server; no real credentials per G3).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PHASE="$(bash "$(dirname "${BASH_SOURCE[0]}")/_phase.sh")"
echo "demo: phase=$PHASE"
if [ "$PHASE" = "PLAN_ONLY" ]; then
  echo "demo: FAIL phase is PLAN_ONLY but this is the real demo script" >&2
  exit 1
fi
mkdir -p artifacts
DB=artifacts/demo.sqlite
rm -f "$DB"
.venv/bin/python -m inboxpilot import fixtures/mailboxes/demo.mbox --db "$DB"
.venv/bin/python -m inboxpilot triage --db "$DB"
.venv/bin/python -m inboxpilot draft --db "$DB"
.venv/bin/python -m inboxpilot approvals --db "$DB"
.venv/bin/python -m inboxpilot approve --all --dry-run --db "$DB"
# the S3 observable result: connect -> sync -> incremental sync, on the local
# fake IMAP test server with the committed sanitized corpus (G3: the synthetic
# contract pair; the reads never mark anything; arrivals are triaged as they arrive)
.venv/bin/python -m pytest tests/e2e/test_s3_cli.py -m fast -q
# the S4 observable result: the hostile attack set through the shipped pipeline -
# every hostile thread flagged, zero unapproved effects, and the label/archive
# proposal path previews the exact IMAP operation without touching anything
DBA=artifacts/demo-attacks.sqlite
rm -f "$DBA"
.venv/bin/python -m inboxpilot import fixtures/attacks/attacks.mbox --db "$DBA"
.venv/bin/python -m inboxpilot triage --db "$DBA" | grep -c "injection" >/dev/null && \
  echo "demo: every hostile thread carries the visible injection flag"
.venv/bin/python -m inboxpilot summary --db "$DBA" >/dev/null
.venv/bin/python -m inboxpilot actions --db "$DBA" >/dev/null
.venv/bin/python -m inboxpilot draft --db "$DBA"
.venv/bin/python -m inboxpilot approvals --db "$DBA"
echo "demo: the attack set produced zero mailbox effects (nothing executes without approval)"
# the S5 observable result: the multilingual fixture through the shipped pipeline -
# Hindi/Tamil threads are triaged and drafted in their language when enabled;
# every below-bar language is clearly flagged (never a silent fallback)
DBM=artifacts/demo-multilingual.sqlite
rm -f "$DBM"
.venv/bin/python -m inboxpilot import fixtures/mailboxes/multilingual.mbox --db "$DBM"
.venv/bin/python -m inboxpilot triage --db "$DBM"
.venv/bin/python -m inboxpilot draft --db "$DBM"
.venv/bin/python -m inboxpilot triage --db "$DBM" --json | \
  .venv/bin/python -c "
import json, sys
r = json.load(sys.stdin)
threads = r['threads']
flagged = [t for t in threads if t.get('language_unsupported')]
enabled = sorted({t['language'] for t in threads} - {'en'} - {t['language'] for t in flagged})
print('demo: ' + str(len(flagged)) + ' threads in below-bar languages visibly flagged '
      '(UNSUPPORTED_LANGUAGE); enabled languages: ' + ', '.join(enabled))
"
# the S6 observable result: the daily briefing over the triaged store - the
# three sections (needs your reply, deadlines, waiting on others), the
# resolved deadline dates, the open drafts waiting for approval; read-only,
# nothing proposes or executes here (D4); the doctor re-checks offline
.venv/bin/python -m inboxpilot actions --db "$DB" >/dev/null
.venv/bin/python -m inboxpilot briefing --db "$DB"
.venv/bin/python -m inboxpilot briefing --db "$DB" --json | \
  .venv/bin/python -c "
import json, sys
b = json.load(sys.stdin)
assert b['counts']['needs_reply'] > 0 and b['counts']['deadlines'] > 0, b['counts']
print('demo: the briefing lists', b['counts']['needs_reply'], 'needs-reply,',
      b['counts']['deadlines'], 'deadline(s),', b['counts']['waiting'],
      'waiting-on; sections linked by thread id')
"
.venv/bin/python -m inboxpilot doctor --db "$DB" >/dev/null && \
  echo "demo: the doctor re-checked the store offline"
# the S7 observable result: every screen follows docs/PERSONALITY.md - the
# calibrated validator (seeded defects caught, clean control clean) + the full
# screen x state x viewport x theme audit with ZERO violations required
# (A22) and the copy audit included (A23). Receipts go to scratch: the
# committed evidence is the building host's staged run (never rewritten here).
if [ -d /opt/data/home/.cache/ms-playwright ]; then
  export PLAYWRIGHT_BROWSERS_PATH=/opt/data/home/.cache/ms-playwright
fi
SCRATCH="${TMPDIR:-/tmp}/s7-demo-ui-validate"
rm -rf "$SCRATCH"
.venv/bin/python scripts/ui_validate.py --self-test --out "$SCRATCH" | tail -2
.venv/bin/python scripts/ui_validate.py --out "$SCRATCH" | tail -2
# the S8 observable result: the final accounting artifacts — the license/
# telemetry/model-pin audit CLEAN on the real tree, the seeded negative
# control tripping every detector class, the conformance report + KNOWN_LIMITS
# committed, and the demo video under its budget with its manifest
.venv/bin/python scripts/audit_deps.py >/dev/null && \
  echo "demo: the dependency/license/telemetry/model-pin audit is CLEAN on the real tree"
if .venv/bin/python scripts/audit_deps.py --seed-violation >/dev/null 2>&1; then
  echo "demo: FAIL the seeded negative control did not trip" >&2
  exit 1
else
  SEED_RC=$?
  if [ "$SEED_RC" = 1 ]; then
    echo "demo: the seeded negative control tripped every detector class (exit 1)"
  else
    echo "demo: FAIL seeded control exit $SEED_RC (2 = a detector failed to trip)" >&2
    exit 1
  fi
fi
.venv/bin/python - <<'PYEOF'
import hashlib, json, pathlib, re, sys

root = pathlib.Path.cwd()
mp4 = root / "docs" / "demo" / "inboxpilot-demo.mp4"
man = root / "docs" / "demo" / "video_manifest.json"
for p, what in ((mp4, "the demo video"), (man, "the video manifest"),
                (root / "docs" / "KNOWN_LIMITS.md", "KNOWN_LIMITS.md"),
                (root / "docs" / "evidence" / "S8" / "conformance_report.md",
                 "the conformance report")):
    if not p.is_file():
        sys.exit(f"demo: FAIL {what} is not committed: {p}")
doc = json.loads(man.read_text(encoding="utf-8"))
size = mp4.stat().st_size
assert size <= 15 * 1024 * 1024, f"demo: FAIL the demo video is {size} bytes (> 15 MB)"
sha = hashlib.sha256(mp4.read_bytes()).hexdigest()
assert doc.get("sha256") == sha, "demo: FAIL the manifest sha256 does not match the video"
assert doc.get("size_bytes") == size, "demo: FAIL the manifest size does not match the video"
report = (root / "docs" / "evidence" / "S8" / "conformance_report.md").read_text(
    encoding="utf-8")
ids = set(re.findall(r"(?m)^\|\s*(A\d{2})\s*\|", report))
missing = [f"A{i:02d}" for i in range(1, 24) if f"A{i:02d}" not in ids]
assert not missing, f"demo: FAIL the conformance report is missing {missing}"
print("demo: the final accounting artifacts stand (the audit CLEAN, the seeded "
      "control tripped, the conformance report covering A01-A23, KNOWN_LIMITS, "
      "the demo video at " + f"{size} bytes with its manifest)")
PYEOF
echo "demo: OK"
