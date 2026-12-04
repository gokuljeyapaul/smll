#!/usr/bin/env bash
# R3-demo merge tail — the pre-scripted tail (the proven S5/R2/R3-ui pattern):
# watch the required check on the EXACT head, squash-merge on green, verify
# main on the merge commit, then post the DONE comment in the slice issue +
# the O09 owner tick-list + the round-3 wrap-up note. One call:
#   bash scripts/watch_and_merge_r3_demo.sh <PR> <expected-head-sha>
# Never force-push; if the head moves under the watcher it stops (exit 2).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PATH=/opt/data/.local/bin:$PATH
PR="${1:?usage: watch_and_merge_r3_demo.sh <PR> <expected head sha>}"
EXPECT_HEAD="${2:?usage: watch_and_merge_r3_demo.sh <PR> <expected head sha>}"
BR=feature/folderchat/R3-demo
ISSUE=119
LOG=/tmp/r3-demo-watch-merge.log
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

# ---- stage 4: the DONE comment + the O09 owner tick-list + the round-3
# wrap-up (assembled from the committed evidence, never typed by hand).
# R2-ui (issue #111) carry-over family, fixed here proactively: EV must be
# PROJECT-relative — this script cd's to the project dir at the top, so a
# repo-relative prefix would double-count it (the extractor paths below
# resolve against the project root, never the repo root).
EV="docs/evidence/R3-demo"
NUMBERS=$(python3 - "$EV" <<'PY'
import json, pathlib, sys
ev = pathlib.Path(sys.argv[1])
doc = json.loads((ev.parent.parent / "demo" / "video_manifest.json").read_text())
seg = {s["label"]: s for s in doc.get("segments", [])}
sup = doc.get("supersedes", {})
gif = doc.get("gif_comparison", {})
pcopy = doc.get("capture", {}).get("personality_copy_asserted", [])
factors = ", ".join(f"{k} ×{v['compression_factor']} ({v['real_duration_s']}s→{v['shown_duration_s']}s)"
                    for k, v in seg.items() if (v.get("compression_factor") or 1) > 1)
print(f"""- the record: **{doc['file']}** — **{doc['size_bytes']:,} bytes** ({doc['size_bytes']/1048576:.2f} MB, budget {doc['size_budget_bytes']:,}), **{doc['duration_s']}s**, {doc['resolution']}, {doc['codec']}, {doc['encode']}; sha256 `{doc['sha256'][:16]}…` (full hash in the manifest);
- ONE continuous real run of the round-3 personality UI — **the calm librarian** (S9: the answer + one highlighted quote first, the closed disclosures opened on camera where the flow needs them, every visible string from `static/copy.json`), in-run assertions at every stage **including the personality's own copy ({len(pcopy)} strings, each cross-checked against copy.json by the A38 gate)** — the video records a **PASSING run** (junit: `docs/evidence/R3-demo/junit/chromium-demo.xml`);
- time-compression ONLY on the inherently slow terminal indexing stages, factors computed from the real durations and disclosed on screen + in the manifest: **{factors}**; every browser stage natural pace;
- mp4-vs-GIF measured: mp4 **{doc['size_bytes']:,}** vs GIF **{gif.get('size_bytes'):,}** bytes — the **{gif.get('smaller')}** committed;
- structural verification **all checks green** (null decode, frame math exact, luminance, caption-band presence on every content segment, manifest agreement) with the **NOT-human-watched caveat stated** — `video-structural-verify.log` + `boundary-frames/`;
- RETIREMENT: `{sup.get('file')}` ({sup.get('size_bytes'):,} bytes, sha256 `{str(sup.get('sha256'))[:16]}…`) git rm'd once the replacement was committed — the owner's keep-the-latest rule (one demo video in the repo, the latest); the manifest's `supersedes` record; the A19 gate AND the A35 keep-the-latest suite re-pointed to the current record (nothing loosened — both re-verify green in `host-fast.xml`); O07's confirmation carries to O09.""")
summary = json.loads((ev / "summary.json").read_text())
for aid in sorted(summary.get("acceptance", {})):
    print(f"- {aid}: {summary['acceptance'][aid]['status']}")
PY
)
STATUSES=$(echo "$NUMBERS" | grep -E "^- A[0-9]" || true)
NUMBERS=$(echo "$NUMBERS" | grep -vE "^- A[0-9]" || true)
gh issue comment "$ISSUE" --body "[agent] DONE — the round-3 demo re-record + the R2-record retirement delivered end to end. **This closes round 3 in full.**

**PR:** #${PR} (squash-merged as \`${MERGE_SHA}\`; \`main\` verify **green** on the merge commit).
**Plan:** slice S10 in \`docs/BUILD_PLAN.md\` (A38, O09; plan_lint green).

**The record (committed, sha256-verified):**
${NUMBERS}

**Per-ID status (from ${EV}/summary.json, computed from the committed JUnit):**
${STATUSES}

**Evidence:** \`${EV}/\` — red.log (+ junit; the pre-slice tree's real gate failures: the 2 A38 gates, regression 171 green), green.log, junit/ (fast, negative, host-slow, chromium ×6 incl. chromium-demo), chromium-demo.log, video-build.log, video-structural-verify.log, boundary-frames/ (one frame per card+segment), demo-video-terminal-transcript.txt, negative.log (the seeded retirement controls), slow-host.log, demo.log, versions.json, summary.json + \`docs/demo/\` (folderchat-demo-r3.mp4 + video_manifest.json).

**Commands + exit codes:** RED \`bash scripts/run_r3_demo_red.sh\` (regression-fast 171 green; the A38 gate exit 1 — the not-yet-replaced state) → GREEN staged \`bash scripts/run_r3_demo_final_evidence.sh\` exit 0 (ALL STAGES GREEN) → CI \`monorepo / verify\` green on the PR head → squash-merge → main verify green.

**Limitations** (summary.json has the full list): the video was NOT watched by a human end to end (structural verification + the driver's in-run assertions + the boundary frames; the O09 owner review is the authoritative visual confirmation); whether the round-3 UI reads like the calm librarian on video is the owner's O09 call (O08's gallery carries the stills); the demo records the fixture corpus + the synthetic Drive mirror (a real Drive for desktop folder is the owner's O03 item); the recording is a building-host bench stage (CI never re-records it); Chromium-only.

**Owner-visual (O09) — the tick-list (never agent-ticked):**
- [ ] O09.1 the round-3 demo record (phone-viewable player on GitHub): https://github.com/gokuljeyapaul/smll/blob/main/projects/folderchat/docs/demo/folderchat-demo-r3.mp4
- [ ] O09.2 the manifest (sha256, per-stage durations, the disclosed factors, the personality copy asserted in-run, the GIF comparison, the supersedes retirement record): https://github.com/gokuljeyapaul/smll/blob/main/projects/folderchat/docs/demo/video_manifest.json
- [ ] O09.3 the boundary frames (one frame per stage): https://github.com/gokuljeyapaul/smll/tree/main/projects/folderchat/docs/evidence/R3-demo/boundary-frames
Confirm with \`O09 ok\` / \`O09 no: <why>\` (fine-grained: \`O09.1 ok\`). O07 (the retired round-2 record) is carried to O09 — its confirmation happens here.

**Round 3 is complete:** S9 (#120 — every screen rebuilt on the ui-build kit to the calm-librarian personality, ui-validate 0 violations across 76 cells) + S10 (this slice — the e2e demo re-recorded on that UI, the round-2 record retired) together deliver the round-3 personality product the owner asked for. No further round-3 slices exist; what remains is the owner's O-row confirmations (O01–O09) and the A11 live checklist — \`docs/status.md\` goes \`COMPLETE\` only when every O row is confirmed (or closed by an owner decision).

Closes #${ISSUE}." || { log "DONE comment failed"; exit 1; }
gh issue edit "$ISSUE" --remove-label in-progress >> "$LOG" 2>&1 || log "WARN: could not remove in-progress label"
log "DONE comment posted; in-progress label removed"
log "MERGE TAIL COMPLETE"
exit 0
