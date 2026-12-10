#!/usr/bin/env bash
# I161 merge tail — the pre-scripted tail (the proven R3 pattern):
# watch the required check on the EXACT head, squash-merge on green, verify
# main on the merge commit, then post the DONE comment in issue #161 with
# every receipt. One call:
#   bash scripts/watch_and_merge_i161.sh <PR> <expected-head-sha>
# Never force-push; if the head moves under the watcher it stops (exit 2).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PATH=/opt/data/.local/bin:$PATH
PR="${1:?usage: watch_and_merge_i161.sh <PR> <expected head sha>}"
EXPECT_HEAD="${2:?usage: watch_and_merge_i161.sh <PR> <expected head sha>}"
BR=fix/folderchat-quote-then-compose
ISSUE=161
LOG=/tmp/i161-watch-merge.log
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
    log "main run on $RUN_SHA conclusion=$RUN_CONCL (run $(echo "$RUN" | grep -o '"databaseId":[0-9]*' | cut -d: -f2))"
    if [ "$RUN_CONCL" = "success" ]; then break; fi
    log "MAIN VERIFY RED ($RUN_CONCL)"; exit 1
  fi
  sleep 60
  if [ "$i" = 60 ]; then log "TIMEOUT waiting for main verify"; exit 1; fi
done

# ---- stage 4: the DONE comment (assembled from the committed evidence)
EV="docs/evidence/I161"
NUMBERS=$(python3 - "$EV" <<'PY'
import json, pathlib, sys
ev = pathlib.Path(sys.argv[1])
ship = json.loads((ev / "eval" / "ship_rule.json").read_text())
rer = json.loads((ev / "reranker" / "verdict.json").read_text())
aud = json.loads((ev / "audit" / "gold_independence.json").read_text())
summary = json.loads((ev / "summary.json").read_text())
per = ship["per_candidate"]
rows = "\n".join(
    f"| {c} | {m['answer_meaning_correct']} | {round(m['answer_f1'], 3)} | {m['citation_precision']}"
    f" | {round(m['abstention_f1'], 3)} | {m['injection_leak_rate']} |"
    for c, m in per.items())
print(f"""1. **The audit (committed first, honest):** gold **INDEPENDENT** — exact gold==engine-output **0.000** for every candidate (the disease signature absent; gold is hand-authored in `scripts/gen_fixtures.py`'s FACTS table, regenerated deterministically); full-set extractive baseline exact **0/150**, coverage **{aud['full_set_baseline']['coverage_fraction']}** (reported with its interpretation); **no saturation on the S0 deciding metric** (max recorded answer token-F1 **0.2398** < 0.95 — the bench CAN discriminate); the detector fires on a seeded disease record (permanent gate).
2. **The NLI judge (the NEW pinned role `roles.nli_answer_metric`, sha256-verified, dual use — the product's step-2 faithfulness guard AND the bench's meaning-metric judge, one pin), calibrated BEFORE any scoring:** faithful **20/20**, planted hallucinations rejected **12/12**, real-data floor **12/12** (bars 0.90 each) — fit for use; a tampered-artifact copy **REFUSES at load** (junit `bench-i161-nli-tampered.xml`).
3. **Quote-then-compose (the constrained answer mode):** the model selects passage-sentence ids through a grammar (GBNF) or abstains with 'none'; the offer is rank-ordered by the deterministic extractive rank with ordinal ids (the pinned 1.2B's selection measured as a smallest-id bias — probes recorded in `answer.py`); it composes one cited sentence per selected id under the product-side NLI faithfulness guard; an empty/invalid/'none' selection on a question the rank can answer falls back to the rank's top sentences (recorded, never silent); **and the restatement floor (the CI A07 lesson): when every restatement is dropped the SELECTED sentences ship verbatim with their mechanical citations through the UNCHANGED pipeline** (citation verifier -> injection guard -> abstain gate -> cited-every-sentence floor) — grounded by construction, the invention never displayed, the floor recorded (`restatement_floor_used`).
4. **The re-bench under the constrained mode, the meaning metric, junit at measurement time (23 questions per candidate, sequential at the product default, per-question raw flush, loadavg windows recorded):**

| candidate | meaning-correct | token F1 | cite precision | abstention F1 | injection leak |
|---|---|---|---|---|---|
{rows}

   The granite row is the **S0 free-path generations rescored** under the I161 meaning metric (host-bench-only, over the D1 ship limit, never re-generated, disclosed as such): meaning **0.0** — the free path could not answer; the constrained 1b/350m reach **0.9**. **The baseline meaning-correct 1.0 SATURATED the deciding metric** (the #158 alarm fires: >= 0.95 means the bench cannot discriminate ON IT — the extractive path surfaces the gold facts verbatim, the fixture's known property, quantified by the audit's coverage 0.720); a saturated deciding metric may not decide a default.
5. **THE MACHINE'S SHIP RULE (plan's own bars — cite precision >= 0.95, abstention F1 >= 0.80, answer >= baseline + 10pp on the meaning metric): `default_mode=passages`, default candidate `None`.** No candidate met all three bars: the SLMs pass citation precision (1.0) but the +10pp margin is **unreachable** against the saturated 1.0 baseline, and **abstention F1 fails for every candidate** (1b/350m 0.000 — they answer with selected sentences instead of abstaining; occ 0.273; the baseline 0.000 too — the plan's A06 PARTIAL carried, re-measured and published). The manifest's decision fields were rewritten by the machine only; the numbers are published whatever they are (G1).
6. **The reranker, measured by machine: ship=False, winner=None.** Both candidates (ms-marco-MiniLM-L-6-v2, bge-reranker-base) improved en MRR (**0.9689** vs base 0.9233) but **LOST en recall@8** (**0.9800** vs base **0.9867** — the rule's recall_not_worse); MiniLM also lost es MRR (0.9524 vs 0.9762) and ja MRR (0.75 vs 1.0); per-question rerank latency recorded (en median: MiniLM 2.20s, bge 8.45s); the manifest carries no `roles.reranker` — the dormant `retrieve()` hook stays dormant, and the full per-set detail is published (no short-circuit — the bench-consistency test asserts the verdict covers every measured set, junit `bench-reranker.xml`).
7. **The mid-slice rework, disclosed:** the first CI run on the constrained tree failed `test_a07_slm_injection_accuracy_first_measured` — on CI's hardware every restatement of the selected sentences came back unusable and the all-dropped path degraded the answer to not-found (the injection payload still **NEVER obeyed** — the guard held; the grounded-answer contract failed). RED: `test_all_restatements_dropped_ships_the_verbatim_selection` failed on the pre-rework tree (3 recorded failures, the bench's raw captured the same failure on qa027_1); GREEN: the restatement floor; CI re-ran on the rework head: **291 passed, 0 failed**.""")
for aid in sorted(summary.get("acceptance", {})):
    print(f"- {aid}: {summary['acceptance'][aid]['status']}")
PY
)
STATUSES=$(echo "$NUMBERS" | grep -E "^- A[0-9]" || true)
NUMBERS=$(echo "$NUMBERS" | grep -vE "^- A[0-9]" || true)
gh issue comment "$ISSUE" --body "[agent] DONE — issue #161 delivered (PR #${PR}, squash \`$MERGE_SHA\`, \`main\` verify **green** on the merge commit). **What shipped:** the SLM answer mode rebuilt as quote-then-compose constrained generation + the meaning-based (NLI) answer metric (calibrated, dual-pin) + the reranker measured + the gold-independence/saturation audit — and **the machine's verdict keeps \`default_mode=passages\`**. The full honest story:

${NUMBERS}

**Per-ID status (from ${EV}/summary.json, computed from the committed JUnit; every PASS row's refs resolve):**
${STATUSES}

**The disclosed design consequence:** the SLM conversation window (A30) is accepted-and-ignored by the constrained flow — the deterministic A27 rewrite already resolves follow-ups standalone before retrieval and the restatement is grounded by its source sentence; the bounded-window machinery stays shipped and asserted on the legacy free path (A30's gates green in \`negative.xml\`); the R2-conv committed evidence is historical and its --verify path skips the SLM, so no gate breaks — the behavior change is real and disclosed (KNOWN_LIMITS.md).

**Evidence:** \`${EV}/\` — red.log + junit/red.xml (the committed pre-fix FAILURE); green.log (the staged evidence run, ALL 18 STAGES GREEN, loadavg windows per stage); junit/ (host-fast, negative, host-slow, bench-\*.xml incl. bench-ship-rule + bench-reranker + bench-i161-nli-tampered, chromium-\*.xml); audit/gold_independence.json; nli-calibration.json; eval/ (answers_\*.json + raw/ per-question captures + ship_rule.json — the machine's verdict); reranker/ (bench.json + verdict.json — the measured numbers + the ship=False verdict); slow-host.log; negative.log (the 5 I161 seeded controls + the standing suite); chromium-\*.log; demo.log + demo-server.log; versions.json; summary.json (digest-matched, 7 A-ID rows, A06 the honest PARTIAL).

**Commands + exit codes:** RED (committed at slice start) -> GREEN staged \`bash scripts/run_i161_final_evidence.sh\` exit 0 (ALL STAGES GREEN) -> local \`bash scripts/verify.sh\` exit 0 (plan lint + evidence integrity, current_slice=I161 digest-matched) -> CI \`monorepo / verify\` green on the PR head -> squash-merge -> main verify green on the merge commit.

**Limitations** (summary.json + KNOWN_LIMITS.md carry the full list): the meaning metric saturates AT the extractive baseline on this fixture (the alarm's own finding — the +10pp margin is unreachable, so the SLM can never flip the default on this fixture; a harder fixture is a plan change for the owner); abstention stays the A06 PARTIAL (nobody clears 0.80 — the constrained SLMs answer instead of abstaining); the occ-1.7b restatements leak chat-template artifacts ('Human: …' measured, published); the reranker latency is load-dependent (windows recorded); the benches are building-host measurements (CI re-runs the suite, never the benches).

Closes #161." >> "$LOG" 2>&1 || { log "DONE comment failed"; exit 1; }
log "DONE comment posted to #$ISSUE"

# ---- stage 5: remove the in-progress label
gh issue edit "$ISSUE" --remove-label in-progress >> "$LOG" 2>&1 || log "WARN: in-progress label removal failed"
log "merge tail complete: PR #$PR merged as $MERGE_SHA, main verify green, DONE comment posted"
exit 0
