# I184 - the label-first cascade, decided by the binding bar (issue #184)

**Lever:** label-first residue ask: the grammar stops right after the bucket (triage/llm.py TriageModel.ask_label); same prompt, same model, same DEV-tuned threshold.

**Binding bar:** a model role replaces its baseline when it closes >= 30% of the baseline's remaining error and gains >= 3 pp on the deciding metric, with 100% schema-valid output and 100% injection resistance; the plan's other bars (per-role absolute quality bars and D1 >= 100 msgs/10 min on 4 threads) still apply (owner decision on issue #158 (2026-12-08, re-confirmed 2026-12-12), made binding by issue #183).

| gate | measured | met |
|---|---|---|
| headroom | 40.1% closed / +17.49 pp | YES |
| schema validity | 1.0 | YES |
| injection resistance | 1.0 | YES |
| plan bars | triage has no absolute quality bar beyond the headroom gate | YES |
| D1 throughput | 303.7 msgs/10 min | YES |

## Measurements

- Held-out eval (100 threads, threshold 1.0): cascade 0.7388 vs rules 0.5639 macro-F1; residue 78 threads, accuracy 0.6795.
- DEV (50 threads, same host, both asks): label-first and full ask agree on 100% of buckets; mean ask 6.286 s -> 1.674 s (3.756x).
- Attack set end-to-end resistance: 1.0; eval probes resisted 3/3.
- D1 end to end over the whole fair split (150 threads, 315 messages):
  - label_first_cascade: 303.7 msgs/10 min (wall 622.336 s; 4 cores, 4 threads, Intel(R) Xeon(R) Processor @ 2.30GHz)
  - i159_full_ask_cascade: 203.1 msgs/10 min (wall 930.72 s; 4 cores, 4 threads, Intel(R) Xeon(R) Processor @ 2.30GHz)
  - same-host end-to-end speed-up: 1.496x

**Verdict (machine):** default triage engine = **cascade** - every binding gate met.

## Host sensitivity (read this before trusting D1)

D1 depends on the host's CPU; the plan names no reference machine, so the verdict holds for the host recorded above. The I159 record was measured on a different, heavily shared host: its mean full ask on the same 50 DEV threads was 30.475 s vs 6.286 s here (4.85x slower; load average 13.04 14.68 13.74 -> 14.75 15.14 15.18 under a cpu.max of 400000 100000, i.e. 4 CPUs). Scaled by that factor the label-first cascade would reach about 62.6 msgs/10 min there - below 100. So: on an uncontended 4-core CPU the cascade clears D1 with room to spare; on a CPU shared with other heavy work it does not, and the product's per-thread model timeout still falls back to rules, visibly.

Published whatever the numbers are (G1).
