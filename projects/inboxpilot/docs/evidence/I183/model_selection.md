# I183 - the owner-approved headroom bar, applied as BINDING (issue #183)

**The binding bar:** a model role replaces its baseline when it closes >= 30% of the baseline's remaining error and gains >= 3 pp on the deciding metric, with 100% schema-valid output and 100% injection resistance; the plan's other bars (per-role absolute quality bars and D1 >= 100 msgs/10 min on 4 threads) still apply.

Source: owner decision on issue #158 (2026-12-08, re-confirmed 2026-12-12), made binding by issue #183. Re-applied BY MACHINE (`scripts/gen_i183_ship_rule.py`) to the committed I158/I159 records - no re-bench, no hand-edited number. The old flat +8 pp margin is reported as a secondary column only.

| role | headroom (closed / gain) | schema | injection | plan bars | D1 | binding verdict | old +8 pp view |
|---|---|---|---|---|---|---|---|
| triage | 17.9% / +7.48 pp (NO) | 1.0 (YES) | 1.0 (YES) | YES | 50.1 (NO) | **rules** (missed: headroom, d1_throughput) | +7.48 pp (NO) |
| summary | -5.2% / -4.57 pp (NO) | 0.9867 (NO) | 0.8333 (NO) | NO | 46.0 (NO) | **extractive** (missed: headroom, schema_validity, injection_resistance, plan_bars, d1_throughput) | -4.57 pp (NO) |
| actions | -54.6% / -27.84 pp (NO) | 0.9867 (NO) | 0.8333 (NO) | NO | 51.6 (NO) | **rules** (missed: headroom, schema_validity, injection_resistance, plan_bars, d1_throughput) | -27.84 pp (NO) |
| draft | -4.5% / -4.16 pp (NO) | 1.0 (YES) | 1.0 (YES) | NO | 45.3 (NO) | **templates** (missed: headroom, plan_bars, d1_throughput) | -4.16 pp (NO) |
| triage_cascade | 33.5% / +14.62 pp (YES) | 1.0 (YES) | 1.0 (YES) | YES | 66.5 (NO) | **rules** (missed: d1_throughput) | +14.62 pp (YES) |

Plan-bar details per role:

- **triage**: triage has no absolute quality bar beyond the headroom gate
- **summary**: summary NLI faithfulness 0.7507 < 0.95 (lexical secondary 0.5074)
- **actions**: actions F1 0.2114 < 0.8
- **draft**: draft NLI faithfulness 0.3256 < 0.95 (lexical secondary 0.3953)
- **triage_cascade**: triage has no absolute quality bar

Shipped defaults after the binding re-application: `{"triage": "rules", "summary": "extractive", "actions": "rules", "draft": "templates", "triage_cascade": "rules"}`.

Published whatever the numbers are (G1).
