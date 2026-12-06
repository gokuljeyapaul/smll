# inboxpilot

Local email triage, summaries and approved drafts — never sends. **SLM showcase:** Safe tool-calling agent over untrusted input.

A local email assistant that fetches mail over IMAP/Gmail/.mbox and uses a small tool-calling model on CPU to triage, summarise, extract deadlines and draft replies in the sender's language; every mailbox effect waits for approval and it can never send email.

**Status:** `BUILDING` — S0 delivered the CLI triage core; see [`docs/status.md`](docs/status.md).

| What | Where |
|---|---|
| Full plan (use cases, model candidates, acceptance IDs, slices) | [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) |
| Operating rules for the building agent | [AGENTS.md](AGENTS.md) |
| Ledger | [docs/status.md](docs/status.md) |
| Runner mechanics | [docs/runners/](docs/runners/) |
| Measured model selection (S0) | [docs/evidence/S0/model_selection.md](docs/evidence/S0/model_selection.md) |

## Commands

```bash
bash scripts/setup.sh                          # venv (Python 3.11) + pinned deps + pinned model (sha256-verified)
bash scripts/preflight.sh build                # prerequisite check
bash scripts/test.sh                           # ruff + mypy + pytest fast/slow (JUnit to docs/evidence/S0/junit/)
bash scripts/demo.sh                           # the slice's observable result on fixtures
bash scripts/verify.sh                        # plan lint + evidence integrity
bash scripts/run_s0_final_evidence.sh          # the staged full evidence run (idempotent; bench on the building host)
```

## The S0 observable result

```bash
.venv/bin/python -m inboxpilot import fixtures/mailboxes/demo.mbox
.venv/bin/python -m inboxpilot triage
```

prints each thread's bucket (`needs_reply | action | waiting | fyi | newsletter | promotion`) and a one-line reason from the engine the S0 bench measured to be the best choice (`docs/evidence/S0/model_selection.md`); a `doctor` command verifies the pinned model byte-for-byte offline. Invalid model output, a missing model or a per-thread timeout falls back to the rules baseline with a visible flag — never silently dropped.
