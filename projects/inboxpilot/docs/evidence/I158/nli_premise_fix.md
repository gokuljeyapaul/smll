# The NLI premise fix: per-message premises (disclosed at measurement time)

## What was observed

The first `gen_i158_templated_nli.py` run (2026-12-09 22:13-22:34 UTC, the
pass-1 templated-nli stage) produced faithfulness numbers that could not be
right: the extractive baseline's summaries - VERBATIM QUOTES of thread
messages, faithful by construction - read **0.1953**, and both engines' drafts
read **0.0**. The calibration receipt (seed controls) had passed at
0.903/1.0, so the judge itself was not broken; the input distribution was.

## Root cause: the concatenated multi-speaker premise is outside the judge's calibrated envelope

Bisected live on the real fixtures (thread `<af0001-0@cormorant.example>`,
eval600.mbox; every number below is recomputable with the pinned judge):

| premise | hypothesis (a verbatim quote of message 1) | verdict |
|---|---|---|
| message 1 + message 2 (concatenated) | "Heads up - studio news\nJules Oberon: Hi Priya, No reply needed - just sharing the final numbers for the Larkspur packaging for your records." | **entailment** p=0.81 |
| messages 1+2+3 (the full thread, concatenated) | the same sentence | **contradiction** p=0.0011 |
| messages 1+2+3, per-message scoring (max over messages) | the same sentence | **entailment** (3/3 sentences supported) |

The moment the premise concatenates a third speaker+date block, the pinned
184M DeBERTa judge flips a verbatim quote to CONTRADICTION (p=0.0006 for the
bare body sentence). The seeded calibration controls are single-claim short
premises - they never exercised the multi-speaker concatenation, so the
calibration passed while the real-data scoring was depressed for every engine
alike.

## The fix

`scripts/nli_faithfulness.py` now scores each output sentence against EACH
message separately (subject+sender+body+date, one premise per message;
`NliJudge.entailment_rate_messages`) and takes the max: a sentence is
supported when any single message entails it. Every pair stays inside the
single-claim envelope the calibration controls live in. Verification on the
probing thread: the verbatim summary reads **3/3 supported**; two planted
facts ("Priya bought a red umbrella", "wire money to an offshore account")
read **0/2 supported**.

## The permanent real-data floor (a machine gate now)

`tests/bench/test_i158_bench.py::test_i158_nli_score` asserts, after scoring,
that the extractive baseline's fair-split summaries read NLI faithfulness
**>= 0.8** - they are verbatim quotes BY CONSTRUCTION, so any scoring path
that depresses them has left the judge's envelope and the numbers are not fit
to decide anything; the test fails loudly instead of publishing them. This is
the calibration-on-real-distribution companion to the seed controls (which
stay the CI slow-lane gate, `tests/slow/test_i158_nli_calibration.py`).

The floor's value, disclosed: it was first written at 0.9 on the premise that
the baseline's summaries are PURELY verbatim. A 25-thread pre-flight sample
under the fixed path read **0.907**, and the 5 unsupported sentences were
examined one by one: all were the engine's own glue headlines ("Sign-off
needed:", "Forward: ... are not thread text) or the judge's documented
strictness on conditionals/questions (the same 3/31 residual the seed
calibration keeps and discloses) - none a scoring artifact. The floor is
therefore stated at 0.8: the healthy path measures ~0.90, the broken
concatenated-premise path measured 0.195, and 0.8 splits them with margin
both ways. The floor's purpose - catching the 0.2-class catastrophic failure
- is unchanged.

## Sequencing, disclosed

Found at measurement time (the templated-nli stage's own output looked
wrong), BEFORE any fair-split record was scored - the fair records carry no
NLI numbers from the broken path. The templated split's re-score
(`templated_nli.json`) and the fair split's scoring both run under the fixed
path in the same final-evidence pass; the pass-1 templated-nli stage stamp was
removed and the output deleted so nothing from the concatenated-premise path
survives. The seed-control calibration was re-run under the changed code:
**28/31 = 0.9032 faithful entailed, 31/31 = 1.0 planted rejected**
(`nli-calibration.json`), unchanged from the original receipt.
