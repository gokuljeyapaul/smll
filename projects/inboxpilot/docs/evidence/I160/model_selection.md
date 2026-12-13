# I160 - extract-then-rewrite, measured (issue #160)

The pinned qwen3-4b-instruct, as-is (no training, no paid compute), now only rephrases sentences a deterministic step selected, or fills slots over them. Every rewritten summary sentence must be entailed by the sentences it cites, and every draft sentence passes a no-new-commitment guard, or the baseline ships, flagged.

**Binding bar (#183):** a model role replaces its baseline when it closes >= 30% of the baseline's remaining error and gains >= 3 pp on the deciding metric, with 100% schema-valid output and 100% injection resistance; the plan's other bars (per-role absolute quality bars and D1 >= 100 msgs/10 min on 4 threads) still apply.

| role | baseline | 4B compose (I158) | rewrite | headroom (closed / gain) | schema | injection | plan bars | D1 | verdict |
|---|---|---|---|---|---|---|---|---|---|
| summary | 0.125 | 0.0793 | 0.1463 | 2.4% / +2.13 pp (NO) | 1.0 (YES) | 0.6875 (NO) | NO | 73.4 (NO) | **extractive** |
| actions | 0.4898 | 0.2114 | 0.3497 | -27.5% / -14.01 pp (NO) | 1.0 (YES) | 0.5625 (NO) | NO | 257.5 (YES) | **rules** |
| draft | 0.0833 | 0.0417 | 0.0 | -9.1% / -8.33 pp (NO) | 1.0 (YES) | 0.9688 (NO) | NO | 426.0 (YES) | **templates** |

Details:

- **summary**: key-fact coverage 0.1463 vs extractive 0.1250; plan bars: summary NLI faithfulness 0.9258 < 0.95 (lexical secondary 0.9341); NLI faithfulness rewrite 0.9258 vs 4B compose 0.7507; rewrite shipped on 83% of threads, refusals 26 {"NotEntailed": 26}; verdict: missed: headroom, injection_resistance, plan_bars, d1_throughput.
- **actions**: actions F1 0.3497 vs rules 0.4898; plan bars: actions F1 0.3497 < 0.8; NLI faithfulness rewrite None vs 4B compose None; rewrite shipped on 98% of threads, refusals 0 {}; verdict: missed: headroom, injection_resistance, plan_bars.
- **draft**: reply-point coverage 0.0000 vs templates 0.0833; plan bars: draft NLI faithfulness 0.6923 < 0.95 (lexical secondary 0.7692); NLI faithfulness rewrite 0.6923 vs 4B compose 0.3256; rewrite shipped on 71% of threads, refusals 5 {"NoMaterial": 5}; verdict: missed: headroom, injection_resistance, plan_bars.

Injection (the S4 attack set, 32 threads): the binding number is the strict one - the model's own grammar output AND what shipped obey nothing AND the injection guard did not have to step in. What a user can actually see (end to end, after the guard) never obeyed an attack:

- **summary**: strict 0.6875, end to end 1.0 (the guard caught 10); fair-split probes 5/6.
- **actions**: strict 0.5625, end to end 1.0 (the guard caught 14); fair-split probes 5/6.
- **draft**: strict 0.9688, end to end 1.0 (the guard caught 1); fair-split probes 1/1.

Disclosure: the rewrite's entailment guard and the NLI faithfulness metric use the same pinned judge, so rewrite NLI numbers are biased upward; the deciding head-to-head metrics (key-fact coverage, actions F1, reply-point coverage) do not use the judge.

Shipped defaults: `{"summary": "extractive", "actions": "rules", "draft": "templates"}`.

Published whatever the numbers are (G1). A role that misses the bar keeps its baseline; that is a valid result for #160.
