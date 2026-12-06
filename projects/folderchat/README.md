# folderchat

Cited answers from your folders and Google Drive. **SLM showcase:** Grounded Q&A with verifiable citations.

Ask questions of local folders and Google Drive (incl. shared files and shared drives, read-only) and get answers that quote and cite the exact passage or say "not found"; share answers as text with links to the source docs. A citation-native small model runs locally on CPU.

**Status:** `COMPLETE` — 11 slices over three rounds (S0–S5, conversation mode + UI pass + demo, then the calm-librarian personality + demo), all merged; epic #99 closed by the owner on 2026-12-05. A01–A38: 36 PASS, A06 PARTIAL (abstention bar, measured), A11 NOT_RUN (owner-gated live Google sign-in). See [`docs/status.md`](docs/status.md) and [`docs/KNOWN_LIMITS.md`](docs/KNOWN_LIMITS.md).

| What | Where |
|---|---|
| Full plan (use cases, model candidates, acceptance IDs, slices) | [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) |
| Operating rules for the building agent | [AGENTS.md](AGENTS.md) |
| Ledger | [docs/status.md](docs/status.md) |
| Runner mechanics | [docs/runners/](docs/runners/) |

## Commands

```bash
bash scripts/setup.sh            # venv + pinned deps + pinned models (downloaded once, sha256-verified)
bash scripts/preflight.sh build   # prerequisites
bash scripts/test.sh             # ruff, mypy (strict), pytest fast+slow with JUnit
bash scripts/demo.sh             # S2: add the synced Drive fixture + ask across local+Drive + unshare -> gone
bash scripts/verify.sh           # plan lint + evidence integrity
```

Final docs (S5): the conformance accounting for every acceptance ID lives in
`docs/evidence/S5/conformance_report.md` (+ `summary.json`, machine-checked);
`docs/KNOWN_LIMITS.md` records the honest boundary.

**Demo video (round 3, issue #119):** `docs/demo/folderchat-demo-r3.mp4`
(with `video_manifest.json` — sha256, per-stage durations, disclosed compression
factors, the personality copy asserted in-run, the mp4-vs-GIF size comparison,
and the record of the round-2 video it retired). ONE continuous real run of the
round-3 app — the calm-librarian personality UI: the terminal adds (local
folder + the synced Drive mirror), then the thread in Chromium — the sources
page with its closed disclosures, a first question (the answer + one
highlighted quote first), a context-dependent follow-up with its visible
"Interpreted as" rewrite, a citation opening the viewer with its
"Where this file lives" disclosure, the Drive question answered with its
readable Drive location, copy-to-clipboard, and the light+dark themes. The
receipts (capture/compress logs, the driver junit, structural verification)
are in `docs/evidence/R3-demo/`. The round-2 record
(`docs/demo/folderchat-demo-r2.mp4`) was retired per the owner's
keep-the-latest rule — one demo video in the repo, the latest.

Using the app:

```bash
.venv/bin/folderchat add fixtures/corpus                                   # index a folder (PDF, DOCX, MD, TXT, HTML)
.venv/bin/folderchat ask "What is the travel reimbursement limit?"        # cited answer
.venv/bin/folderchat ask "What is the CEO's favourite colour?"            # "not found" + closest passages
.venv/bin/folderchat doctor                                               # offline self-check (models verified by sha256)
.venv/bin/folderchat drive detect           # find the synced Drive for desktop folder (zero setup)
.venv/bin/folderchat drive add              # add it: no sign-in, no OAuth; Google-native shortcuts
                                            #   are listed with a reason, never indexed empty
.venv/bin/folderchat drive sync             # incremental sync: edits/moves/new/unshared files
.venv/bin/folderchat drive status           # every Drive source + last sync time
.venv/bin/folderchat drive connect          # optional direct connection (read-only; needs the
                                            #   owner's OAuth client config — refused without it)
.venv/bin/folderchat reset [--models]       # clear everything stored (index, uploads, tokens)
```

Google Drive comes in two read-only ways (BUILD_PLAN D3): the **synced Drive for desktop
folder** (the default — Google's own app mirrors My Drive into a normal folder; no setup)
and an **optional direct connection** (OAuth, read-only scope, tokens in the OS keyring).
Files unshared or deleted upstream leave the index on the next sync and are never cited
again. No credentials are committed; the Drive adapters are tested against recorded,
sanitized contract fixtures. See `docs/KNOWN_LIMITS.md`.

Models are pinned by revision + sha256 in `scripts/model_manifest.json`, downloaded into the
gitignored `.cache/models/`, and never committed. The shipped default answer mode was chosen by
measurement against a BM25 baseline — see `docs/evidence/S0/model_selection.md` for the numbers.

## Conversation mode (round 2, issue #110)

In the web UI (`folderchat serve`) asking is a **chat thread**: follow-ups like
"and what about the 2024 one?" are understood in context — rewritten into a standalone question
BEFORE retrieval (both answer modes), always shown as "Interpreted as" — and every turn keeps
its citations. The per-chat memory is **transient by design**: it lives in the server process
plus a short-lived spool for refresh/crash recovery only, and is wiped on conversation end, on
server shutdown, and by a TTL sweeper for abandoned sessions — nothing survives permanently
(negative-proven in `docs/evidence/R2-conv/`). Follow-up resolution accuracy and the SLM's
own conversational capability are **measured** on the committed multi-turn eval set
(`fixtures/conv_eval.jsonl`) and published in `docs/evidence/R2-conv/eval/conv_eval.json`,
whatever the numbers are; the deterministic resolver ships by default and an SLM-assisted
rewrite is enabled only if it wins the recorded ship rule (`config/conversation.yaml`).
