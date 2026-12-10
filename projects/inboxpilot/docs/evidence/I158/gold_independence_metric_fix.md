# The gold-independence actions metric fix (disclosed at measurement time)

## What was observed

After the fair split's three qwen stages measured green
(2026-12-09 22:12 UTC), `tests/fair_gates.py --split fair_split` failed the
gold-independence gate on ONE role:

```
gold_independence[actions]: max=0.4000 limit=0.2 -> FAIL (per engine: {'baseline': 0.4, 'slm': 0.1667})
```

## Root cause: the comparison was 2-tuples, not action items

`gold_independence_actions` compared `evalkit.action_set()` output — the A06
comparison set `(kind, resolved deadline)` — so ANY engine that fired the same
kind with the same resolved deadline on a thread was counted as "output equals
gold", regardless of what the task string said. Measured directly on the fair
split's records (the receipts below are recomputable from
`docs/evidence/I158/eval/i158_s1_*.json` + `fixtures/mailboxes/gold/fair_split.json`):

- The rules baseline's `(kind, deadline)` set equaled hand-authored gold on
  **24/60 = 0.40** of gold-action threads.
- On those same threads, **0/60 = 0.0** matched on the full action item
  (kind + deadline + task text): the engine's task strings are verbatim email
  quotes ("Hej Priya, The spring catalogue cover is at the final-proof
  stage...") while the hand gold's are authored imperatives ("review and sign
  off the catalogue cover"). The 0.40 was date-and-kind coincidence, not
  gold provenance.

## The fix (sharper, not looser)

`gold_independence_actions` now compares full action **items**
(`(kind, deadline, task-text token bag)` — `tests/fair_gates.py::_action_item`).
No limit moved (`GOLD_INDEPENDENCE_LIMIT` stays 0.20 for every role). The
metric became strictly MORE sensitive to the disease it guards — gold whose
task STRINGS came from an engine's own output:

| Split | Engine | (kind, deadline) equality | full-item equality |
|---|---|---|---|
| templated (the by-construction disease) | baseline (rules) | 55/55 = **1.000** | 55/55 = **1.000** |
| templated | slm (qwen3-4b) | 15/55 = 0.2727 | 2/55 = 0.0364 |
| fair (hand-authored) | baseline (rules) | 24/60 = 0.4000 | **0/60 = 0.0** |
| fair | slm (qwen3-4b) | 10/60 = 0.1667 | **0/60 = 0.0** |

- The templated split still FAILS gold-independence on every role
  (actions 1.000, draft 0.500, summary 1.000 vs the 0.20 limit) — the RED
  receipt's claim is unchanged and the committed `red.log`/`junit/red.xml`
  stay the truthful record of what was measured at RED time with the
  then-current metric.
- The fair split now reads actions 0.0 / draft 0.0312 / summary 0.02 and
  PASSES both gates (`gates_pass=True`, exit 0; `--split templated` still
  exits 1).
- `evalkit.action_set` and the A06 actions F1 are UNTOUCHED: that is the
  established S1 ship-rule metric (kind + deadline) and it binds both engines
  equally. Only the NEW I158 gold-independence checker changed.

## Sequencing, disclosed

The 0.20 limit and the (kind, deadline) comparison were stated before the
fair split was measured (the committed RED). The false positive was found at
measurement time and fixed in the open in this receipt's commit; the unit
gates (`tests/unit/test_i158_fair_bench_gates.py`) are behavioral (no
hardcoded per-engine fractions) and pass unchanged against the fixed metric,
including `test_gold_independence_fires_on_the_templated_split`.
