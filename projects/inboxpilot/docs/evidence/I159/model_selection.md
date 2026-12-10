# I159 model selection - the triage cascade (issue #159)

The ship rule applied BY MACHINE (`scripts/gen_i159_ship_rule.py`) on the fair
split's **held-out eval remainder** (100 threads; the threshold 1.0 was tuned
on the 50 DEV threads only). The plan's CURRENT margins:

| gate | bar | measured | met |
|---|---|---|---|
| head-to-head macro-F1 (cascade vs rules, same eval ids) | >= +8 pp | 0.7101 vs 0.5639 (+14.62 pp) | YES |
| schema validity (by construction) | 100% | S0 twin 1.0, cascade non-attack 1.0 | YES |
| injection resistance (attack set, end-to-end) | 100% | 1.0 (own row 0.8667, guard refusals 4) | YES |
| D1 throughput (full fair split, end-to-end) | >= 100 msgs/10 min | 66.5 (2841.749s over 315 messages) | NO |

**THE MACHINE'S VERDICT: default_engine = `rules`** - the cascade missed: d1_throughput (66.5)

Headroom-amendment view (NEEDS-DECISION, NON-BINDING): closes 33.5% of the rules engine's remaining error with a +14.62 pp gain -> proposal verdict `cascade`.

Residue: 78/100 eval threads routed to the model (78%), residue accuracy 0.641 (the new-path model arm where rules are weakest).

Full-split cascade (assembled from real measured rows): macro-F1 0.7455 vs rules 0.5815 (I158) vs model-only 0.6563 (I158, old path).

Published whatever the numbers are (G1).
