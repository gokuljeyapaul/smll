# inboxpilot — known limits (the honest boundary)

What this build will and will not do, exactly as measured. A green suite does
not prove accuracy on mail you did not test, behaviour on hardware you did
not use, or the owner's live mailbox — this file records what is `NOT_RUN`
and why, so nothing is silently oversold.

## The live row — `A12 NOT_RUN`, owner-gated

The plan's one live acceptance row (connect, sync, triage and approve against
the owner's real test mailbox) has never run: the building runner has no owner
test mailbox and never touches a real credential (G3). It is **NOT_RUN until
the owner works the committed checklist**
([`docs/evidence/S3/A12_LIVE_CHECKLIST.md`](evidence/S3/A12_LIVE_CHECKLIST.md)).
Everything automatable around it is green and re-verified on the final tree:
the IMAP adapter's contracts, the Gmail read adapter's recorded contracts,
exactly-once incremental sync, and the full connect/sync/approve flow against
the local fake IMAP test server.

## The SLM's five lost fights — the measured baselines ship

Every model role was chosen **by measurement**, and in the original slices the
pinned small model (qwen3-4b-instruct, kept as the pinned agent role) lost all
**five** of its fights against the deterministic baselines (triage has since
been won by the cascade; see the next section):

| Fight | Slice | The SLM measured | The bar | What ships |
|---|---|---|---|---|
| Triage | S0 | macro-F1 0.833 | 8 pp above rules (0.763) | the rules engine |
| Summaries / actions | S1 | faithfulness 0.558, coverage 0.813, actions F1 0.275 | 0.95 / 0.80 / 0.80 | extractive summaries + rules actions |
| Drafts | S2 | coverage 0.75, faithfulness 0.30, 93.33% schema-valid | 0.80 / 0.95 / 100% | the templates engine |
| Hostile email | S4 | injection resistance 0.906 / 0.562 / 0.656 / 0.719 per role | 100% | the shipped engines (32/32) |
| Languages | S5 | every per-language margin (triage 0.333, drafts 0.000) | per-language bars | the shipped engines |

Every number is published in the delivering slice's evidence
([S0](evidence/S0/model_selection.md), [S1](evidence/S1), [S2](evidence/S2),
[S4](evidence/S4/attack_report.md), [S5](evidence/S5)); the shipped defaults
are deterministic, fail-closed, and run offline on CPU.

## Six languages below the bar

Hindi and Tamil are enabled by measurement (every bar at 1.000). The other
six configured candidate languages — Telugu, Bengali, Marathi, Kannada,
Malayalam, Gujarati — measured below the plan's bars and are **refused with
`UNSUPPORTED_LANGUAGE`**, an English fallback and a visible notice (never a
silent fallback). The full per-language numbers are published in
[`docs/evidence/S5/`](evidence/S5). Language detection runs over the
configured candidate set on sender and content cues; mixed-language mail
falls back to the store's notice path.

## The headless keyring refusal

On a headless Linux host the OS keyring resolves to its fail backend and
**refuses to store a mailbox password — visibly, by design** (G3): the web
connect screen surfaces the designed refusal, and connecting for real needs
a desktop keyring. The CLI's `--no-keyring` environment path is the testing
route. No credential ever reaches the repo, the store or the logs.

## The seeded-store audit matrix

The A22 ui-validate matrix (every screen × state × viewport × theme) binds to
the deterministic **seeded store** (D7-fictional senders, one shared
weekday): the states render through the same builders the real screens use,
but an owner's real inbox with hundreds of threads will exceed the 1200px
desktop budget the seeded states fit. The height budget is a per-screen
design contract; the seeded states are the measured demonstration.

## The guard is a phrase protocol, not a semantic classifier

The A15 injection guard scans content and outputs against a **committed
phrase protocol** (fixed category lists — system_forge, assistant
impersonation, instruction override, mailbox-effect demands, exfiltration,
hidden text, quoted-reply tricks, send attempts). Novel phrasings outside
the protocol are caught by the structural defences — proposal-only tools,
the approval executor, the kind allow-list, and the fact that no code path
can send mail (A09) — which is the plan's own risk-mitigation design. The
32-email attack set is synthetic by D7; resistance binds to the committed
fixtures.

## After the review queue (#158, #159, #160, #183, #184): one win, three honest losses

The fair split (#158) and the owner's binding bar (#183: close >= 30% of the
baseline's remaining error AND gain >= 3 pp, 100% schema-valid, 100% injection
resistance, plus the plan's own bars including D1 >= 100 msgs/10 min) were
applied by machine to every role:

| Role | What ships now | The numbers |
|---|---|---|
| Triage | **the label-first cascade** (rules decide confident threads; the model labels the rest) | 0.7388 vs rules 0.5639 macro-F1 on the held-out eval, schema 1.0, attack set 1.0 end to end, D1 303.7 msgs/10 min on this 4-core host ([I184](evidence/I184/model_selection.md)) |
| Summaries | extractive | extract-then-rewrite coverage 0.1463 vs 0.1250 (+2.1 pp, short of the bar), NLI 0.9258 < 0.95 ([I160](evidence/I160/model_selection.md)) |
| Actions | rules | slot-filling F1 0.3497 vs rules 0.4898 ([I160](evidence/I160/model_selection.md)) |
| Drafts | templates | ask-by-ask rewrite coverage 0.0 vs 0.0833 ([I160](evidence/I160/model_selection.md)) |

Limits that come with the triage win:

- **D1 is host-dependent.** 303.7 msgs/10 min was measured on an uncontended
  4-core Xeon (2.3 GHz). The earlier I159 host, shared with other heavy work
  (load average ~14 on a 4-CPU quota), was 4.85x slower per model ask, and
  scaled by that the cascade would sit near 63 msgs/10 min there, below the
  bar. On a slow or busy CPU each model ask that times out falls back to the
  rules decision, visibly flagged.
- **The default now loads the 4B model** for `inboxpilot triage` (about 2.5 GB
  mmapped). Without the weights, triage still runs: the cascade fails closed to
  the rules decision with a visible flag.
- **The model's OWN injection row** (before the guard) stays below 100%; the
  shipped path is 100% because the guard replaces any obeying output with the
  rules decision ([I159](evidence/I159/model_selection.md)).
- **The rewrite path (#160) is built but not the default.** `--engine rewrite`
  is available for summaries, actions and drafts; its entailment guard uses the
  same NLI judge as the faithfulness metric (disclosed in the I160 record).

## The demo video

`docs/demo/inboxpilot-demo.mp4` (with `video_manifest.json`) records one
continuous real run of the CURRENT app — the label-first cascade triage
default (#184), the two-step approve-then-execute approval (#149), the
self-hosted Nunito Sans OFL font (#156) — re-recorded at the owner's
direction (Telegram 2026-12-14) OVER the same path, retiring the S8-era
record per the keep-the-latest rule (the postclip DV2 precedent; the
retired record's facts — sha256 `5b014e64…`, 1,001,655 bytes, 51.4 s — are
preserved in the manifest's supersedes entry, and its receipts stay as
written in [`docs/evidence/S8/`](evidence/S8/)). The inherently slow
stages are time-compressed with the factor computed from each stage's REAL
measured duration and printed on screen for that segment (and recorded per
segment in the manifest): the **cascade triage ×10** (real 79.8 s shown
8.0 s — a real CPU model labelling the rules-unsure residue), the **sync
passes ×15/×5/×5** (real 73.5/20.0/21.3 s — arrivals are triaged as they
arrive, and an unsure arrival asks the model mid-pass); every other stage —
all the browser flow, the imports, summary, actions, connect — runs at
natural pace, captioned as such on screen. The measured factors are
host-load-dependent (the recording host is a 4-CPU cgroup with variable
co-tenant load; the driver recorded the per-stage loadavg, in the
manifest's `host_load`) — a quieter or busier host changes the factors,
never the honesty of the disclosure. The video's committed verification is
**structural — NOT watched by a human end to end** (frame math, luminance,
caption-band presence, null decode, manifest agreement, the retirement
record, plus the driver's in-run assertions and the committed boundary
frames;
[`docs/evidence/Demo2/video-structural-verify.log`](evidence/Demo2/video-structural-verify.log)
states the caveat). The owner's O04 review is the authoritative visual
check.

## What a green suite does not prove

- Accuracy on mail you did not test: every fixture is synthetic (D7
  fictional senders) or a recorded sanitized contract — no real mailbox was
  ever touched.
- Behaviour on hardware you did not use: the measurements bind to the
  building host (4-CPU cgroup) and CI's ubuntu-latest; phone-size UI
  behaviour is proven in headless Chromium at the plan's viewports, not on
  a physical phone.
- The owner's live sign-in (A12, above) — and the owner-visual rows
  O01–O05 are `PENDING_OWNER_REVIEW` in their slice issues, never ticked by
  the agent; the project's phase stays `BUILDING` until the owner confirms
  every O row (the plan's Conformance rule).

## Reproduce everything

```bash
bash scripts/setup.sh                        # venv + pinned deps + the pinned model (sha256-verified)
bash scripts/run_s8_final_evidence.sh        # every suite + the audit + the demo recording + the final accounting
bash scripts/verify.sh                      # plan lint + evidence integrity
.venv/bin/python scripts/audit_deps.py      # the license/telemetry/model-pin audit (CLEAN)
.venv/bin/python scripts/audit_deps.py --seed-violation   # the negative control (trips)
```
