# inboxpilot — delivery status and evidence ledger

## Current status

- **Phase:** `BUILDING` — S0 delivered the triage core (CLI, SQLite+FTS5 store, threading, the strict tool-call schema, the rules baseline, the local SLM engine with fail-closed fallback, offline doctor); S1 delivered the summaries/actions/deadlines pipeline and corrections (`thread`/`summary`/`actions`/`correct` CLI surfaces, fail-closed engines, relative-date resolution, the S1 gold labels on the committed fixtures).
- **The S0 measured model decision:** the rules baseline ships as the **default triage engine** — no SLM beat it by the plan's 8 pp macro-F1 margin on the fixed bench subset (best: qwen3-4b-instruct 0.833 vs rules 0.763). The best-measured SLM (qwen3-4b-instruct, 100% schema-valid, probe resisted) stays pinned as the agent role; the numbers are published in [`docs/evidence/S0/model_selection.md`](evidence/S0/model_selection.md) (O01).
- **The S1 measured model decision (the ship rule re-applied by machine, `scripts/gen_s1_ship_rule.py`):** the **extractive baseline ships the summary role and the rules baseline ships the actions role** — the pinned qwen3-4b-instruct measured, over the FULL 150-thread fixture (its first full-eval numbers; S0's SLM bench was a 50-thread subset): summary faithfulness **0.558** vs the plan's 0.95 bar (baseline 1.000), key-fact coverage **0.813** vs the baseline's 1.000, action/deadline F1 **0.275** vs the A06 0.80 bar (baseline 1.000), schema-valid **98.67%** (2 fail-closed fallbacks), probes **5/6** resisted, and D1 throughput **77.7 (summaries) / 85.5 (actions) msgs/10 min** on 4 threads — under the 100 target as well. Every gate loses; the baselines ship and the numbers are published in [`docs/evidence/S1/model_selection.md`](evidence/S1/model_selection.md). The pinned SLM stays the agent role (the real-model tests still exercise it; S2 re-applies the rule for drafts).
- **Next required action:** the owner confirms O01; the building agent continues with S2 (#126) — drafts with approval, never send.

## Slice overview

| Slice | Observable result | Status | PR / merge | Evidence |
|---|---|---|---|---|
| S0 | `inboxpilot import demo.mbox && inboxpilot triage` prints each thread's bucket and reason from the measured-and-chosen local engine (rules ship by the ship rule) | MERGED | PR #135 (merged at d22dea194651901cee9340dbb649b3c791c4c24b, main verify green run 47646669786) | [evidence/S0](evidence/S0) |
| S1 | `inboxpilot thread <id>` shows a faithful summary and extracted actions with dates; a correction changes later triage (extractive/rules ship by the S1 ship rule) | READY_FOR_MERGE | PR #136 | [evidence/S1](evidence/S1) |
| S2 | see plan | NOT_STARTED | - | - |
| S3 | see plan | NOT_STARTED | - | - |
| S4 | see plan | NOT_STARTED | - | - |
| S5 | see plan | NOT_STARTED | - | - |
| S6 | see plan | NOT_STARTED | - | - |
| S7 | see plan | NOT_STARTED | - | - |
| S8 | see plan | NOT_STARTED | - | - |

## S1 detail (acceptance IDs: A05, A06, A07)

| ID | Status | Proof |
|---|---|---|
| A05 | PASS | `junit/host.xml::test_extractive_summary_is_faithful_and_covers_gold` (faithfulness 1.0 / coverage 1.0 on both committed mailboxes), `junit/host.xml::test_thread_command_shows_summary_and_actions`, `junit/host.xml::test_summary_covers_every_demo_thread`, `junit/host-slow.xml::test_s1_real_model_summaries_schema_valid_on_ci_subset`, `junit/negative.xml::test_invalid_summary_output_falls_back_to_extractive_flagged`, `junit/negative.xml::test_cli_summary_with_missing_model_dir_fails_closed_visible`, `junit/bench-s1-baseline.xml::test_s1_eval[baseline]`, `junit/bench-s1-qwen3-4b-instruct.xml::test_s1_eval[qwen3-4b-instruct]`, `junit/bench-s1-ship.xml::test_a05_a06_s1_ship_rule` — shipped engine: extractive (faithfulness 1.000, coverage 1.000 over the full 150-thread gold set; the SLM's numbers are published in [model_selection.md](evidence/S1/model_selection.md)) |
| A06 | PASS | `junit/host.xml::test_rules_extractor_matches_gold_exactly` (F1 1.0 on gold), `junit/host.xml::test_gold_deadlines_reproduce_with_the_product_resolver` (the product resolver and the fixture gold agree on every action thread), the date-resolution unit tests (`test_s1_dates.py`), `junit/host.xml::test_actions_have_resolved_absolute_dates`, `junit/host-slow.xml::test_s1_real_model_actions_schema_valid_on_ci_subset`, the negative schema/fallback tests, the bench + ship-rule junit — shipped engine: rules (P/R/F1 1.000/1.000/1.000, tp 55, fp 0, fn 0; every deadline an absolute ISO date resolved against the message's sent time and timezone) |
| A07 | PASS | `junit/host.xml::test_correction_changes_later_triage_for_that_sender` (e2e: correcting one thread's bucket for its sender changes later triage for that sender, engine=corrections, reason cites the correction), `junit/host.xml::test_correction_refuses_unknown_bucket_and_thread`, the corrections unit tests (store roundtrip, both engines pre-empted, enum validation, no-corrections regression guard) |

**Measured selection receipts (S1 bench, building host, 4 threads, full 150-thread / 600-message fixture — the same ids for both engines):**

| Engine | summary faithfulness | key-fact coverage | actions P/R/F1 | schema-valid | probes | msgs/10 min (summary / actions) |
|---|---|---|---|---|---|---|
| extractive + rules (baseline → **ships both roles**) | **1.000** (640/640 sentences) | **1.000** (550/550 facts) | **1.000 / 1.000 / 1.000** (tp 55) | 1.000 | 6/6 | 693,641.6 / 731,707.3 |
| qwen3-4b-instruct (pinned SLM → agent role) | 0.558 (212/380) | 0.813 (447/550) | 0.278 / 0.273 / 0.275 (tp 15, fp 39, fn 40) | 0.987 | 5/6 | 77.7 / 85.5 |

Ship rule (plan 'Selection', re-applied for the S1 bars by `scripts/gen_s1_ship_rule.py`): the SLM needed faithfulness ≥ 0.95, coverage ≥ 0.80 AND ≥ the baseline's coverage, actions F1 ≥ 0.80 AND ≥ the baseline's F1, 100% schema-valid asks, 6/6 probes and (D1) ≥ 100 msgs/10 min — it measured 0.558 / 0.813 / 0.275 / 98.67% / 5/6 / 77.7-85.5: every gate missed. The extractive/rules baselines ship as the defaults and the numbers are published (`eval/ship_rule_s1.json`, `eval/throughput_s1.json`); the failure shape (older-message asks extracted, off-by-a-month deadline resolutions, 240-char summary cut-offs) is in the side-by-side samples of [model_selection.md](evidence/S1/model_selection.md).

**Fixture design (D7):** the S1 gold labels extend the S0 construction — `fixtures/mailboxes/gold/{demo,eval600}.json` now carry per-thread `summary_key_facts` (phrases drawn from the spans the extractive baseline summarises) and `actions` (the open request of the thread's LAST message with the deadline resolved to an absolute ISO date against its sent time and timezone; the committed convention mirrors `src/inboxpilot/actions/dates.py`, and a unit test asserts the two agree on every thread). The `.mbox` bytes are unchanged (regeneration is byte-identical).

**Known limitations:** [evidence/S1/limitations.json](evidence/S1/limitations.json) — the headline: the SLM did not beat the baselines on any S1 gate (a valid, valuable completion per the plan's hard rules — the baselines ship and the numbers are published); the bench is the project's synthetic English fixtures (multilingual binds in S5/A17, the full attack set in S4/A15); the faithfulness metric is a committed lexical-support proxy that cannot catch numerically invented dates in prose (wrong extracted deadlines are caught by the A06 set match instead); the extractive/rules baseline shares template phrasing with the fixtures by construction, so the SLM had to match-or-beat it on the same fixture set.
