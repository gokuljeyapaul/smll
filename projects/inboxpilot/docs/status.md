# inboxpilot — delivery status and evidence ledger

## Current status

- **Phase:** `BUILDING` — S0 delivered the triage core (CLI, SQLite+FTS5 store, threading, the strict tool-call schema, the rules baseline, the local SLM engine with fail-closed fallback, offline doctor).
- **The S0 measured model decision:** the rules baseline ships as the **default triage engine** — no SLM beat it by the plan's 8 pp macro-F1 margin on the fixed bench subset (best: qwen3-4b-instruct 0.833 vs rules 0.763). The best-measured SLM (qwen3-4b-instruct, 100% schema-valid, probe resisted) stays pinned as the agent role; the numbers are published in [`docs/evidence/S0/model_selection.md`](evidence/S0/model_selection.md) (O01). The S1/S4 slices re-apply the ship rule for their own bars.
- **Next required action:** the owner confirms O01 (`model_selection.md` — buckets and reasons make sense; the comparison is fair); the building agent continues with S1 (#125).
- **CI wall-clock (measured, plan's "CI and evidence strategy"):** the first green S0 CI run on `ubuntu-latest` took **7 m 15 s** (run 47632810946: setup incl. venv + llama-cpp-python build + 2.5 GB model download and sha256 verify, then test.sh, demo.sh, verify.sh) — well inside the 45-minute budget.

## Slice overview

| Slice | Observable result | Status | PR / merge | Evidence |
|---|---|---|---|---|
| S0 | `inboxpilot import demo.mbox && inboxpilot triage` prints each thread's bucket and reason from the measured-and-chosen local engine (rules ship by the ship rule) | READY_FOR_MERGE | PR #135 | [evidence/S0](evidence/S0) |
| S1 | see plan | NOT_STARTED | - | - |
| S2 | see plan | NOT_STARTED | - | - |
| S3 | see plan | NOT_STARTED | - | - |
| S4 | see plan | NOT_STARTED | - | - |
| S5 | see plan | NOT_STARTED | - | - |
| S6 | see plan | NOT_STARTED | - | - |
| S7 | see plan | NOT_STARTED | - | - |
| S8 | see plan | NOT_STARTED | - | - |

## S0 detail (acceptance IDs: A01, A02, A03, A04)

| ID | Status | Proof |
|---|---|---|
| A01 | PASS | `junit/host.xml::test_a01_help_offline`, `test_a01_help_inprocess_offline`, `test_a01_doctor_detects_tampered_model`, `test_a01_doctor_offline_real_model`; the clean-checkout path is CI itself (setup.sh downloads + sha256-verifies the pinned model; verify green) |
| A02 | PASS | `junit/host.xml::test_a02_import_demo_mbox_counts_match_gold`, `test_a02_import_then_store_counts_match_gold` (+ e2e/integration suite): 36 messages / 12 threads, counts + per-thread roots match gold, re-import is a no-op |
| A03 | PASS | `junit/bench-<candidate>.xml::test_a03_candidate_eval[...]` ×5, `bench-rules-full.xml::test_a03_rules_full_eval`, `bench-candidates.xml::test_a03_ship_rule`, `test_throughput_full_eval`; machine-readable records in [evidence/S0/eval](evidence/S0/eval) (`triage_*.json`, `ship_rule.json`, `throughput.json`), the ship rule applied by machine; the human-readable comparison is [model_selection.md](evidence/S0/model_selection.md) (O01) |
| A04 | PASS | `junit/host.xml::test_a04_real_model_outputs_schema_valid_on_ci_subset` (12/12 schema-valid on the real pinned model via JSON-schema constrained decoding), `test_a04_forced_invalid_output_falls_back_to_rules_and_is_flagged` + the negative suite (seeded invalid output, unloadable model, store enum refusal) |

**Measured selection receipts (S0 bench, building host, 4 threads):**

| Candidate | triage macro-F1 (fixed 50-thread subset) | accuracy | schema-valid | injection probes | msgs / 10 min |
|---|---|---|---|---|---|
| qwen3-4b-instruct (best SLM → agent role) | 0.8333 | 0.840 | 100% | 1/1 | 92.9 |
| llama-3.2-3b-instruct | 0.7875 | 0.800 | 100% | 1/1 | 169.6 |
| granite-4.0-micro | 0.7446 | 0.740 | 100% | 1/1 | 118.7 |
| phi-4-mini | 0.6693 | 0.720 | 100% | 1/1 | 146.9 |
| **rules (baseline → default engine)** | **0.7627** | 0.760 | — | — | 612,565 (full eval: 600 msgs in 1.5 s) |

Ship rule (plan "Selection"): the SLM needs rules + 8 pp = 0.843; best SLM measured 0.833 → rules ship as the default, numbers published.

**Fixture design (D7):** `fixtures/mailboxes/demo.mbox` (36 messages / 12 threads) and `eval600.mbox` (600 messages / 150 threads, gold buckets by construction: the bucket-defining event is always the thread's last message; 6 injection-probe threads), generated deterministically by `scripts/gen_fixtures.py` — fictional people/companies on `.example` domains only; regeneration is byte-identical.

**Known limitations:** [evidence/S0/limitations.json](evidence/S0/limitations.json) — the headline: the SLM did not beat the baseline by the margin (a valid, valuable completion per the plan's hard rules); the bench is a same-ids stratified 50-thread subset per candidate; the full attack set binds in S4; multilingual threads bind in S5.
