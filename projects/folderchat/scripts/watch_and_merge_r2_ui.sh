#!/usr/bin/env bash
# R2-ui merge tail — the pre-scripted tail (the proven S5/R2 pattern): watch
# the required check on the EXACT head, squash-merge on green, verify main on
# the merge commit, then post the DONE comment in the slice issue + the O06
# owner tick-list. One call:
#   bash scripts/watch_and_merge_r2_ui.sh <PR> <expected-head-sha>
# Never force-push; if the head moves under the watcher it stops (exit 2).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PATH=/opt/data/.local/bin:$PATH
PR="${1:?usage: watch_and_merge_r2_ui.sh <PR> <expected head sha>}"
EXPECT_HEAD="${2:?usage: watch_and_merge_r2_ui.sh <PR> <expected head sha>}"
BR=feature/folderchat/R2-ui-design
ISSUE=111
LOG=/tmp/r2-ui-watch-merge.log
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

# ---- stage 4: the DONE comment + the O06 owner tick-list (assembled from the
# committed evidence, never typed by hand)
# R2-demo (issue #112): EV must be PROJECT-relative — the script cd's to the
# project dir at the top, so the repo-relative prefix double-counted it (the
# one-line fix for the #111 close-out carry-over; the posted comment had been
# repaired by hand at the time).
EV="docs/evidence/R2-ui"
NUMBERS=$(python3 - "$EV" <<'PY'
import json, pathlib, sys
ev = pathlib.Path(sys.argv[1])
doc = json.loads((ev / "summary.json").read_text())
cv = json.loads((ev.parent / "R2-conv" / "eval" / "conv_eval.json").read_text())
a11y = json.loads((ev / "a11y" / "contrast_receipts.json").read_text())
kb = json.loads((ev / "a11y" / "keyboard_receipts.json").read_text())
ps, trap = cv.get("passages_surfacing", {}), cv.get("injection_trap", {})
slm_t = trap.get("slm", {})
print(f"""- passages-mode gold-surfacing on resolved questions (the folded-in metric, the S4-mirrored bar {ps.get('bar')}): **{ps.get('gold_span_surfaced')}/{ps.get('items')} = {ps.get('surfacing_rate')}** ({'pass' if ps.get('pass') else 'below the bar — published as measured'});
- multi-turn injection trap (the folded-in item): the trap document entered the thread via the early turn's answer (**{trap.get('marker_entered_thread')}**), the demanded phrase appeared in later answers **{trap.get('marker_in_answers')} times** (absolute 0), resolved questions clean (**{trap.get('resolved_questions_clean')}**), later turns' citations from current retrieval (**{trap.get('citations_from_current_retrieval')}**); SLM post-guard on the same real thread: marker in the displayed answer **{slm_t.get('marker_in_answers')}/{slm_t.get('items')}**;
- a11y receipts (MEASURED): **{a11y.get('pairs_measured')} text/background pairs** across {len(a11y.get('surfaces', []))} surfaces (both themes, 390x844 + 1280x800) — **{len(a11y.get('violations', []))} WCAG AA violations**; keyboard: **{len(kb.get('stops', []))} recorded stops** on the main flow, **{sum(1 for s in kb.get('stops', []) if not s.get('focus_visible'))} invisible**.""")
for aid in sorted(doc.get("acceptance", {})):
    print(f"- {aid}: {doc['acceptance'][aid]['status']}")
PY
)
STATUSES=$(echo "$NUMBERS" | grep -E "^- A[0-9]" || true)
NUMBERS=$(echo "$NUMBERS" | grep -vE "^- A[0-9]" || true)
gh issue comment "$ISSUE" --body "[agent] DONE — the UI/UX design pass delivered end to end.

**PR:** #${PR} (squash-merged as \`${MERGE_SHA}\`; \`main\` verify **green** on the merge commit).
**Plan:** slice S7 in \`docs/BUILD_PLAN.md\` (A31–A34, O06; plan_lint green).

**Measured (committed, whatever the numbers are):**
${NUMBERS}

**Per-ID status (from ${EV}/summary.json, computed from the committed JUnit):**
${STATUSES}

**Evidence:** \`${EV}/\` — red.log (+ junit; the pre-slice tree's real failures), green.log, junit/ (fast, negative, host-slow, chromium ×6 incl. chromium-ui), negative.log, a11y/ (contrast_receipts.json + keyboard_receipts.json), audit_deps.txt + audit-negative-control.txt + license_inventory.json, conv-eval.log (the re-measured conversation eval), demo.log, versions.json, owner/ (the O06 before/after gallery), summary.json.

**Commands + exit codes:** RED \`bash scripts/run_r2_ui_red.sh\` (regression-fast green; the design gates + the folded-in eval additions failed on the missing layer) → GREEN staged \`bash scripts/run_r2_ui_final_evidence.sh\` exit 0 (ALL STAGES GREEN) → CI \`monorepo / verify\` green on the PR head → squash-merge → main verify green.

**Limitations** (summary.json has the full list): Chromium-only receipts; contrast measured to the WCAG AA text-pair bars (not a full WCAG 2.2 audit); the keyboard receipts cover the main flow; the design pass changes presentation only (asserted by the contract-survival gate).

**Owner-visual (O06) — the tick-list (never agent-ticked):**
- [ ] O06.1 the AFTER gallery, phone 390×844, light + dark: https://github.com/gokuljeyapaul/smll/tree/main/projects/folderchat/docs/evidence/R2-ui/owner/after
- [ ] O06.2 the AFTER gallery, desktop 1280×800, light + dark: same directory (thread-/sources-/viewer-/ask-empty-1280x800-*.png)
- [ ] O06.3 the BEFORE gallery (the pre-slice tree — light-only, no dark theme): https://github.com/gokuljeyapaul/smll/tree/main/projects/folderchat/docs/evidence/R2-ui/owner/before
Confirm with \`O06 ok\` / \`O06 no: <why>\` (fine-grained: \`O06.1 ok\`).

**Next:** #112 — the demo refresh to the new surface.

Closes #${ISSUE}." || { log "DONE comment failed"; exit 1; }
gh issue edit "$ISSUE" --remove-label in-progress >> "$LOG" 2>&1 || log "WARN: could not remove in-progress label"
log "DONE comment posted; in-progress label removed"
log "MERGE TAIL COMPLETE"
exit 0
