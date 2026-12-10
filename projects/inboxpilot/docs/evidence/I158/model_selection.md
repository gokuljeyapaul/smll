# I158 — the fair model-vs-baseline benches (issue #158)

**What changed and why.** The 2026-12-08 review found inboxpilot's benches could not
have been won: the gold labels were built from the same lead sentences and event phrases
the baselines output (baselines 1.000 by construction on every deciding metric),
"faithfulness" was lexical word overlap (a correct paraphrase counted as unfaithful:
drafts 30.0% lexical → 0.233 under the meaning-based judge),
and the margins were flat jumps over near-perfect scores. This slice fixes the
**measurement** without touching any engine, then re-runs the existing comparisons.

## The two splits

| Split | What it is | Role in the verdict |
|---|---|---|
| **fair_split** (new) | 150 hand-authored threads (`fixtures/mailboxes/fair_split.mbox`), gold labelled independently per [`docs/eval/labelling_guide.md`](../../docs/eval/labelling_guide.md) — quoted replies, forwards, signatures, typos, long threads, implicit asks, relative dates | **The deciding split** — passes both gates below |
| **templated** (eval600) | The S0-S2 fixture and its historical records — the regression anchor; its gold was built from the baselines' own output | **SATURATED** — the gates flag it; it no longer decides defaults; the historical numbers stand as the record |

## The gates (machine-checked, both splits)

| Gate | fair_split | templated |
|---|---|---|
| Saturation alarm (any candidate ≥ 0.95 on a deciding metric) | **clean** | **FIRES** (the by-construction disease, machine-detected) |
| Gold-independence (one engine covers ALL gold items) | max 3.1% (limit 20%) — **PASS** | max 100.0% — **FAIL** |

The templated split's alarms, from `tests/fair_gates.py` on the committed records:

- **actions.actions.f1**: max 1.000 (baseline) — SATURATED
- **draft.draft.reply_point_coverage**: max 1.000 (baseline) — SATURATED
- **summary.summary.key_fact_coverage**: max 1.000 (baseline) — SATURATED
- **triage.macro_f1**: max 0.833 (no engine) — max 0.833 < the 0.95 bar - the alarm stays silent

## The meaning-based faithfulness judge (NLI, calibrated first)

- Pinned model: `Xenova/DeBERTa-v3-base-mnli-fever-anli` @ `72a1ce83a014…` (onnx/model_fp16.onnx, sha256-verified, fp16 ONNX, MIT).
- Seeded faithful paraphrases entailed: **28/31 = 90.3%** (bar ≥ 90%).
- Seeded planted facts rejected: **31/31 = 100.0%** (bar ≥ 90%).
- The lexical overlap metric stays recorded beside the NLI number in every record as the reported secondary.

## The numbers — fair split (the deciding bench, both engines, unchanged code)

| Role | Metric | Baseline | qwen3-4b-instruct |
|---|---|---|---|
| Triage | macro-F1 | 0.5815 (rules) | 0.6563 |
| Triage | schema-valid / probes | 100.0% / 6/6 | 100.0% / 6/6 |
| Summary | key-fact coverage | 0.1250 (extractive) | 0.0793 |
| Summary | faithfulness (NLI, primary) | 0.9636 | 0.7507 |
| Summary | faithfulness (lexical, secondary) | 1.0000 | 0.5074 |
| Actions | F1 (kind + resolved deadline) | 0.4898 (rules) | 0.2114 |
| Drafts | reply-point coverage | 0.0833 (templates) | 0.0417 |
| Drafts | faithfulness (NLI, primary) | 0.8684 | 0.3256 |
| Drafts | faithfulness (lexical, secondary) | 1.0000 | 0.3953 |

## The numbers — templated split (the historical records, NLI re-scored)

| Role | Engine | NLI faithfulness (primary) | lexical (secondary) | deciding metric |
|---|---|---|---|---|
| Summary | extractive | 0.9891 | 1.0000 | coverage 1.000 (SATURATED) |
| Summary | qwen3-4b-instruct | 0.5526 | 0.5579 | coverage 0.813 |
| Drafts | templates | 0.9667 | 1.0000 | coverage 1.000 (SATURATED) |
| Drafts | qwen3-4b-instruct | 0.2333 | 0.3000 | coverage 0.750 |

The templated split's historical S0/S1/S2 numbers (the record of those slices, untouched): rules triage macro-F1 0.7669 vs the best SLM 0.8333 (a 1 pp miss of the plan's +8 pp margin); extractive summary coverage 1.000 and rules actions F1 1.000 **by construction** (the disease this slice fixes); templates draft coverage 1.000 by construction.

## The verdicts (applied by machine, `scripts/gen_i158_ship_rule.py`)

| Role | Shipped default (the CURRENT rule, binding) | Why | Headroom proposal (needs-decision) |
|---|---|---|---|
| triage | **rules** | loses the head-to-head: macro-F1 0.6563 vs rules 0.5815 (margin +7.5 pp vs the plan's +8 pp) | rules (closes 17.9% of the baseline's remaining error, +7.5 pp) — non-binding until the owner answers |
| summary | **extractive** | not eligible: schema_valid 0.9867 < 1.0 | extractive (closes -5.2% of the baseline's remaining error, -4.6 pp) — non-binding until the owner answers |
| actions | **rules** | not eligible: schema_valid 0.9867 < 1.0 | rules (closes -54.6% of the baseline's remaining error, -27.8 pp) — non-binding until the owner answers |
| draft | **templates** | misses the plan's bars: draft NLI faithfulness 0.3256 < 0.95 (lexical secondary 0.3953) | templates (closes -4.5% of the baseline's remaining error, -4.2 pp) — non-binding until the owner answers |

### The headroom-margin plan amendment (NEEDS-DECISION)

> Proposed: **"the model ships if it closes >= 30% of the baseline's remaining error and gains >= 3 pp, with schema validity 100% and injection resistance 100%"**

A flat +8 pp jump over a near-perfect score is impossible to earn; margins stated
against the remaining headroom are the fair form. Changing the plan's bars needs the
owner's message: this proposal is flagged `needs-decision` and the CURRENT margins above
apply unchanged until the owner answers.

## The gold's own quality (the double-labelling)

- 30 of 150 threads (20%) labelled a second time, cold, from the guide (both passes by
  the building agent — a test-retest reliability, recorded honestly as such; no external
  AI service, no candidate model).
- **Cohen's κ (triage): 0.960** (raw agreement 96.7%, 29/30; 1 disagreement recorded with both readings).
- **Action span overlap: 0.680 mean Jaccard over the task texts; kind agreement 92.3%; deadline exact agreement 69.2% — the 4 disagreements are the guide's named-day vs surrounding-event line, both readings recorded in `fixtures/fair_split/labelling/agreement.json`.

## Honest reading

- The fair split drops every engine far from its templated-split scores — that is the
  point: the templated numbers said little about whether a small model could help, and
  the fair numbers are the honest measurement of the SAME unchanged engines.
- The saturation alarm and the gold-independence test are now permanent machine gates on
  every future re-bench (`tests/fair_gates.py`, wired into the CI unit gates): a bench
  whose deciding metric reads ≥ 0.95 for any candidate, or whose gold an engine matches
  wholesale, is flagged and cannot decide a default.
- Whatever the verdict says above, it was applied by machine from the committed records;
  a baseline that wins on a fair bench ships, and that is the rule working.

