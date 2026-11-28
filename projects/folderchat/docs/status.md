# folderchat — delivery status and evidence ledger

## Current status

- **Phase:** `BUILDING` — **S0 (cited answers, issue #93)**: `READY_FOR_MERGE` on branch `feature/folderchat/S0-cited-answers`. The full evidence run (`scripts/run_s0_final_evidence.sh`, run 5) is all-green on the building host: lint+mypy strict, fast 31/31, negative controls (expected==observed), vector-backend choice by measurement, full retrieval eval, the answer-selection bench over every pinned candidate + the BM25 baseline (sequential, product-default threads, per-question raw capture), the plan's ship rule applied by machine, the slow suite, and the demo of the shipped default.
- **Measured ship-rule verdict (A04):** **no candidate met all three bars** — the app ships in **"find passages" mode by default** and the numbers are published (`docs/evidence/S0/eval/ship_rule.json`, applied to the manifest by `scripts/gen_ship_rule.py`). Baseline bm25-top-passage answer F1 0.240; pleias-rag-1b 0.033 (cite precision 1.000, abstention 0.476); pleias-rag-350m 0.077 (1.000, 0.364); occ-rag-1.7b 0.000 (0.000, 1.000 — 17/23 asks hit the product's 300 s timeout under co-tenant load, degenerate traces); granite-4.0-micro 0.000 (immediate end-of-text / template-letter `<ref name="N">` refs; host-bench-only per D1). The metric and its bars are the plan's, unchanged.
- **Run-4 grader bug (fixed, disclosed):** the first full bench recorded a constant void profile for every candidate. Root cause: five parallel 1-thread workers self-starved on the 4-CPU cgroup (loadavg ~48) and every ask ran past the product's 300 s answer timeout → the engine failed every question closed and the grader scored that as perfect abstention; the grader also had no answering path at all for the baseline. The run-4 eval JSONs were deleted, every candidate was re-measured sequentially at the product default with per-question raw captures + not_found reasons (`eval/raw/`), and scoring is now a pure function over those records. See `docs/evidence/S0/model_selection.md` ("The run-4 void measurement and the fix").
- **Next required action:** merge the S0 PR, then start S1 (issue #94).
- **Measured CI-budget caveat:** folderchat's CI is the project's first and runs a real 2.4 GB bf16 GGUF download + a `llama-cpp-python` source build + real CPU-inference asks; the measured duration of the first runs and any smoke-size cut are recorded here and in the S0 PR.

## Slice overview

| Slice | Observable result | Status | PR / merge | Evidence |
|---|---|---|---|---|
| S0 | cited answers over a local folder: add → index (page/heading anchors) → ask → answer with machine-verified citations or "find passages" by the measured ship rule, abstention on unanswerable, limits refused; model pinned + sha256-verified, answer mode set by measurement | READY_FOR_MERGE (branch `feature/folderchat/S0-cited-answers`; ship rule: passages default, SLM numbers published) | PR: see issue #93 | `docs/evidence/S0/` (red.log, green.log, junit/, eval/ + eval/raw/, model_selection.md, summary.json, demo.log, negative.log, versions.json) |
| S1 | see plan | NOT_STARTED | - | - |
| S2 | see plan | NOT_STARTED | - | - |
| S3 | see plan | NOT_STARTED | - | - |
| S4 | see plan | NOT_STARTED | - | - |
| S5 | see plan | NOT_STARTED | - | - |
