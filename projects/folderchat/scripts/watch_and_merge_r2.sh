#!/usr/bin/env bash
# R2-conv merge tail — the pre-scripted tail (the proven S5/R2 pattern): watch
# the required check on the EXACT head, squash-merge on green, verify main on
# the merge commit, then post the DONE comment in the slice issue. One call:
#   bash scripts/watch_and_merge_r2.sh <PR> <expected-head-sha>
# Never force-push; if the head moves under the watcher it stops (exit 2).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PATH=/opt/data/.local/bin:$PATH
PR="${1:?usage: watch_and_merge_r2.sh <PR> <expected head sha>}"
EXPECT_HEAD="${2:?usage: watch_and_merge_r2.sh <PR> <expected head sha>}"
BR=feature/folderchat/R2-conv-mode
ISSUE=110
LOG=/tmp/r2-watch-merge.log
: > "$LOG"
log() { echo "[$(date -u +%H:%M:%SZ)] $*" | tee -a "$LOG"; }

log "watching PR #$PR on branch $BR, expecting head $EXPECT_HEAD"

# ---- stage 1: the required check on the PR head
for i in $(seq 1 90); do
  HEAD=$(git ls-remote --heads origin "$BR" | cut -f1)
  if [ "$HEAD" != "$EXPECT_HEAD" ]; then log "ABORT: head moved to $HEAD"; exit 2; fi
  OUT=$(gh pr checks "$PR" 2>/dev/null)
  echo "$OUT" >> "$LOG"
  if echo "$OUT" | grep -q "pending"; then sleep 60; continue; fi
  if echo "$OUT" | grep -qE "fail|failure"; then log "CI RED on the PR head"; exit 1; fi
  if echo "$OUT" | grep -q "pass"; then log "PR checks GREEN"; break; fi
  sleep 60
  if [ "$i" = 90 ]; then log "TIMEOUT waiting for PR checks"; exit 1; fi
done

# ---- stage 2: squash-merge + verify GitHub reports MERGED
gh pr merge "$PR" --squash >> "$LOG" 2>&1 || { log "merge command failed"; exit 1; }
sleep 10
VIEW=$(gh pr view "$PR" --json state,mergeCommit --jq '{state: .state, sha: .mergeCommit.oid}')
STATE=$(echo "$VIEW" | grep -o '"state":"[A-Z]*"' | cut -d'"' -f4)
MERGE_SHA=$(echo "$VIEW" | grep -o '"sha":"[0-9a-f]*"' | cut -d'"' -f4)
log "pr state=$STATE merge_sha=$MERGE_SHA"
[ "$STATE" = "MERGED" ] || { log "NOT MERGED after the merge command"; exit 1; }

# ---- stage 3: main verify on the merge commit
git checkout main >> "$LOG" 2>&1
git pull --ff-only >> "$LOG" 2>&1 || { log "main pull failed"; exit 1; }
MAIN_HEAD=$(git rev-parse HEAD)
log "main head=$MAIN_HEAD (merge sha $MERGE_SHA)"
[ "$MAIN_HEAD" = "$MERGE_SHA" ] || { log "main is not at the merge sha"; exit 1; }
for i in $(seq 1 60); do
  RUN=$(gh run list --branch main --limit 1 --json databaseId,headSha,status,conclusion --jq '.[0]')
  RUN_SHA=$(echo "$RUN" | grep -o '"headSha":"[0-9a-f]*"' | cut -d'"' -f4)
  RUN_STATUS=$(echo "$RUN" | grep -o '"status":"[a-z]*"' | cut -d'"' -f4)
  RUN_CONCL=$(echo "$RUN" | grep -o '"conclusion":"[a-z]*"' | cut -d'"' -f4)
  if [ "$RUN_SHA" = "$MERGE_SHA" ] && [ "$RUN_STATUS" = "completed" ]; then
    log "main run on $RUN_SHA conclusion=$RUN_CONCL"
    if [ "$RUN_CONCL" = "success" ]; then break; fi
    log "MAIN VERIFY RED ($RUN_CONCL)"; exit 1
  fi
  sleep 60
  if [ "$i" = 60 ]; then log "TIMEOUT waiting for main verify"; exit 1; fi
done

# ---- stage 4: the DONE comment (assembled from the real results)
SUMMARY=projects/folderchat/docs/evidence/R2-conv/summary.json
STATUSES=$(python3 - "$SUMMARY" <<'PY'
import json, sys
doc = json.loads(open(sys.argv[1]).read())
for aid in sorted(doc.get("acceptance", {})):
    print(f"- {aid}: {doc['acceptance'][aid]['status']}")
PY
)
EV="projects/folderchat/docs/evidence/R2-conv"
gh issue comment "$ISSUE" --body "[agent] DONE — conversation mode (S6/R2-conv) delivered end to end.

**PR:** #${PR} (squash-merged as \`${MERGE_SHA}\`; \`main\` verify **green** on the merge commit).
**Plan:** slice S6 in \`docs/BUILD_PLAN.md\` (UC15, A27–A30, O05; plan_lint green).
**Measured (committed, whatever the numbers are):**
- deterministic follow-up resolution: **1.000 exact-match (15/15)** on \`fixtures/conv_eval.jsonl\`;
- retrieval contrast (gold-file recall@8): raw follow-up **0.846** vs resolved **1.000** (context-decisive: cv09, cv11);
- SLM-assisted rewrite: **0.067 (1/15)** vs deterministic 1.000 — the ship rule fails, the **deterministic resolver ships** and the numbers are published (\`config/conversation.yaml\` verdict: fail — the gate refuses an unearned slm mode at startup);
- SLM conversational (the real path, 12 items): gold surfaced **6**, not_found **3** — published as measured;
- bounded SLM window: 6 turns x 500 chars = **1512 tokens worst-case** (budget 3064, the model's own tokenizer).

**Per-ID status (from ${EV}/summary.json, computed from the committed JUnit):**
${STATUSES}

**Evidence:** \`${EV}/\` — red.log (+ junit), green.log, junit/ (fast, negative, host-slow, chromium-conv ×5), negative.log, conv-eval.log + eval/conv_eval.json, demo.log, versions.json, owner/ (O05 screenshots), summary.json.

**Commands + exit codes:** RED \`bash scripts/run_r2_conv_red.sh\` (regression-fast 121 passed/exit 0; the new gates failed behaviourally) → GREEN staged \`bash scripts/run_r2_conv_final_evidence.sh\` exit 0 (ALL STAGES GREEN) → CI \`monorepo / verify\` green on the PR head → squash-merge → main verify green.

**Limitations** (KNOWN_LIMITS.md has the full list): the resolver is a heuristic contract — a follow-up needing real semantics resolves to a mechanical reading, always shown as \"Interpreted as\"; a SIGKILL'd server skips the shutdown wipe (the TTL sweeper is the backstop); the SLM window quotes prior assistant turns (the A07 injection guard still applies to every answer).

**Owner-visual (O05):** \`${EV}/owner/\` — thread screenshots at phone (390x844) + desktop, incl. a resolved follow-up and the wiped state. Confirm with \`O05 ok\` / \`O05 no: <why>\`.

Closes #${ISSUE}." || { log "DONE comment failed"; exit 1; }
gh issue edit "$ISSUE" --remove-label in-progress >> "$LOG" 2>&1 || log "WARN: could not remove in-progress label"
log "DONE comment posted; in-progress label removed"
log "MERGE TAIL COMPLETE"
exit 0
