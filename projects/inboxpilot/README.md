# inboxpilot

Local email triage, summaries and approved drafts — never sends. **SLM showcase:** Safe tool-calling agent over untrusted input.

A local email assistant that fetches mail over IMAP/Gmail/.mbox and uses a small tool-calling model on CPU to triage, summarise, extract deadlines and draft replies in the sender's language; every mailbox effect waits for approval and it can never send email.

**Status:** all nine slices delivered and merged (S0–S8; the final conformance accounting is in [`docs/evidence/S8/conformance_report.md`](docs/evidence/S8/conformance_report.md) — 22 PASS + A12 the owner's live mailbox, honestly `NOT_RUN` with its [committed checklist](docs/evidence/S3/A12_LIVE_CHECKLIST.md)). **Watch it:** [demo 🎬](docs/demo/inboxpilot-demo.mp4) (71 s, one continuous real run of the **current app** — the cascade-default triage and the two-step approve-then-execute approval on camera; only the inherently slow stages are time-compressed, each with its factor printed on screen, [manifest](docs/demo/video_manifest.json)). Honest scorecard: the pinned small model (qwen3-4b-instruct) lost **all five** of its original ship-rule fights to deterministic baselines. After the fair-bench review it won one: **triage now ships the label-first cascade** (rules decide confident threads, the model labels the rest; 0.7388 vs rules 0.5639 macro-F1, 303.7 msgs/10 min on a 4-core CPU, [I184](docs/evidence/I184/model_selection.md)). Summaries, actions and drafts still ship extractive/rules/templates: the extract-then-rewrite path lost on the fair bench ([I160](docs/evidence/I160/model_selection.md)). Every number is published. Hindi and Tamil passed the language bars by measurement; six Indian languages were honestly refused with their numbers. The UI ships the owner-approved personality, machine-validated (0 violations across 80 cells); see [`docs/PERSONALITY.md`](docs/PERSONALITY.md) and the [`docs/status.md`](docs/status.md) ledger.

| What | Where |
|---|---|
| Full plan (use cases, model candidates, acceptance IDs, slices) | [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) |
| Operating rules for the building agent | [AGENTS.md](AGENTS.md) |
| Ledger | [docs/status.md](docs/status.md) |
| Runner mechanics | [docs/runners/](docs/runners/) |
| The final accounting (every acceptance ID) | [docs/evidence/S8/conformance_report.md](docs/evidence/S8/conformance_report.md) |
| Known limits (the honest boundary) | [docs/KNOWN_LIMITS.md](docs/KNOWN_LIMITS.md) |
| The personality (owner-approved) | [docs/PERSONALITY.md](docs/PERSONALITY.md) |
| Demo video + manifest | [docs/demo/](docs/demo/) |
| Measured model selection, per round | [S0 triage](docs/evidence/S0/model_selection.md) · [I184 triage cascade](docs/evidence/I184/model_selection.md) · [I160 rewrite](docs/evidence/I160/model_selection.md) · [I156 font](docs/evidence/I156/font_choice.md) · [S1 summaries/actions](docs/evidence/S1/model_selection.md) · [S2 drafts](docs/evidence/S2/model_selection.md) · [S4 hostile email](docs/evidence/S4/attack_report.md) · [S5 languages](docs/evidence/S5/) |

## Commands

```bash
bash scripts/setup.sh                          # venv (Python 3.11) + pinned deps + pinned model (sha256-verified) + Playwright Chromium
bash scripts/preflight.sh build                # prerequisite check
bash scripts/test.sh                           # ruff + mypy + pytest fast/slow
bash scripts/demo.sh                           # the observable result on fixtures
bash scripts/verify.sh                         # plan lint + evidence integrity
bash scripts/run_s0_final_evidence.sh           # S0 staged full evidence run (idempotent; bench on the building host)
bash scripts/run_s1_final_evidence.sh           # S1 staged full evidence run (idempotent)
bash scripts/run_s2_final_evidence.sh           # S2 staged full evidence run (idempotent)
bash scripts/run_s3_final_evidence.sh           # S3 staged full evidence run (idempotent)
bash scripts/run_s4_final_evidence.sh           # S4 staged full evidence run (idempotent)
bash scripts/run_s5_final_evidence.sh           # S5 staged full evidence run (idempotent)
bash scripts/run_s6_final_evidence.sh           # S6 staged full evidence run (idempotent)
bash scripts/run_s7_final_evidence.sh           # S7 staged full evidence run (idempotent)
bash scripts/run_s8_final_evidence.sh           # S8 staged full evidence run (idempotent)
```

## The S0 observable result

```bash
.venv/bin/python -m inboxpilot import fixtures/mailboxes/demo.mbox
.venv/bin/python -m inboxpilot triage
```

prints each thread's bucket (`needs_reply | action | waiting | fyi | newsletter | promotion`) and a one-line reason from the engine the benches measured to be the best choice (since #184 the label-first cascade, [`docs/evidence/I184/model_selection.md`](docs/evidence/I184/model_selection.md); `--engine rules` runs the rules alone); a `doctor` command verifies the pinned model byte-for-byte offline. Invalid model output, a missing model or a per-thread timeout falls back to the rules baseline with a visible flag — never silently dropped.

## The S1 observable result

```bash
.venv/bin/python -m inboxpilot import fixtures/mailboxes/demo.mbox
.venv/bin/python -m inboxpilot triage
.venv/bin/python -m inboxpilot thread 7          # a faithful summary + the thread's open actions with resolved dates
.venv/bin/python -m inboxpilot summary            # batch summaries (the manifest's measured default engine)
.venv/bin/python -m inboxpilot actions            # batch open actions/deadlines, absolute ISO dates
.venv/bin/python -m inboxpilot correct 1 --bucket newsletter   # your correction changes later triage for that sender
.venv/bin/python -m inboxpilot triage             # thread 1 now follows the correction (engine=corrections)
```

`thread <id>` shows the summary and extracted actions of one thread; relative deadlines ("by Thursday") resolve to absolute dates against the message's sent time and timezone; a bucket correction for a sender/topic pre-empts both triage engines, visibly. The engines are the ones the S1 bench measured ([`docs/evidence/S1/model_selection.md`](docs/evidence/S1/model_selection.md)) — invalid model output, a missing model or a timeout falls back to the extractive/rules baseline with a visible flag, never silently dropped.

## The S6 observable result

```bash
.venv/bin/python -m inboxpilot import fixtures/mailboxes/demo.mbox
.venv/bin/python -m inboxpilot triage
.venv/bin/python -m inboxpilot actions
.venv/bin/python -m inboxpilot briefing   # the daily briefing: needs-reply, deadlines, waiting-on (read-only)
.venv/bin/python -m inboxpilot serve --port 8765   # then open /briefing: every entry links to its thread; Share copies the plain text
```

`briefing` is the morning read ([UC13](docs/BUILD_PLAN.md), A18): the three sections (Needs your reply, Deadlines sorted by resolved date, Waiting on others), each entry linked to its thread (`inboxpilot thread <id>`; `/thread/<id>` in the UI), every visible flag carried (hostile threads, `UNSUPPORTED_LANGUAGE` notices, the untriaged-threads notice), and the corrections feeding the buckets — a corrected thread moves sections with its reason citing the correction. It proposes and executes nothing ([D4](docs/BUILD_PLAN.md)): open drafts surface only as "waiting for your approval", and the UI's Share button copies the plain text (read back from the clipboard in the tests). Processing after `sync` runs with the network fully cut — the offline proof is a socket guard that fails on ANY connection attempt, in-process and at the CLI level, plus the log audit: no mail content in the store's audit table, stderr or the doctor's lines, and no telemetry anywhere in the tree (A19).

## The S2 observable result

```bash
.venv/bin/python -m inboxpilot import fixtures/mailboxes/demo.mbox
.venv/bin/python -m inboxpilot triage
.venv/bin/python -m inboxpilot draft              # propose draft replies for the needs-reply threads
.venv/bin/python -m inboxpilot approvals          # every proposed action with its EXACT IMAP operation
.venv/bin/python -m inboxpilot approve --all --dry-run   # the exact APPEND, touching nothing
.venv/bin/python -m inboxpilot approve 1          # with INBOXPILOT_IMAP_* set: APPEND to the Drafts folder, once
.venv/bin/python -m inboxpilot serve --port 8765  # the approval UI (edit the draft, approve, no send button)
```

`draft` proposes a reply for each thread the shipped triage labels needs-reply (the measured default engine, [`docs/evidence/S2/model_selection.md`](docs/evidence/S2/model_selection.md)); every mailbox effect is a proposed action ([D4](docs/BUILD_PLAN.md)): `approvals` shows the exact IMAP `APPEND` first, approving saves the draft to the Drafts folder via `IMAP APPEND` (the local fake IMAP test server in tests; no real credentials), executes exactly once, and a tampered payload is refused. There is no send code and no send button anywhere (A09's audit enforces it with seeded violations); label/archive proposals preview exactly and stay fail-closed until the S3/S4 mailbox executor. Invalid model output, a missing model or a timeout falls back to the templates baseline with a visible flag — never silently dropped.

### S3 — connect a mailbox, stay in sync ([A13](docs/BUILD_PLAN.md), [A14](docs/BUILD_PLAN.md); A12 live row owner-gated)

```bash
# against a test mailbox's IMAP (app password; the local fake IMAP test server in tests):
export INBOXPILOT_IMAP_HOST=imap.example.com INBOXPILOT_IMAP_PORT=993
export INBOXPILOT_IMAP_USER=you@example.com
export INBOXPILOT_IMAP_PASSWORD='…app password…'   # or let `connect` store it in the OS keyring
.venv/bin/python -m inboxpilot connect --folders INBOX,Archive   # verified (LIST), settings recorded
.venv/bin/python -m inboxpilot sync --folders INBOX --folders Archive
#   reads use BODY.PEEK (nothing is ever marked read); arrivals are triaged as they
#   arrive; a second sync picks up exactly the new mail (moves/vanishes/edits
#   recorded; a UIDVALIDITY change forces a deduped full resync - A14)
```

The approved **label** executes the exact `UID STORE +FLAGS` and the approved **archive** the exact `UID MOVE` on the synced message — once, only through the executor; a thread that did not come from a connected mailbox (an `.mbox` import) refuses visibly. The optional Gmail API read adapter ([D3](docs/BUILD_PLAN.md)) is proven against recorded sanitized contracts but ships **disabled** (`config/gmail.yaml`; `sync --source gmail` refuses visibly); the password lives in the OS keyring or the environment, never in git (G3); on a headless host `connect` refuses to store it visibly (`--no-keyring` chooses the env path). A12 (the owner's live test mailbox) is NOT_RUN owner-gated: [`docs/evidence/S3/A12_LIVE_CHECKLIST.md`](docs/evidence/S3/A12_LIVE_CHECKLIST.md).

