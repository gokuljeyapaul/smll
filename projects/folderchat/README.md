# folderchat

Cited answers from your folders and Google Drive. **SLM showcase:** Grounded Q&A with verifiable citations.

Ask questions of local folders and Google Drive (incl. shared files and shared drives, read-only) and get answers that quote and cite the exact passage or say "not found"; share answers as text with links to the source docs. A citation-native small model runs locally on CPU.

**Status:** `BUILDING` — S0–S1 delivered, S2 (Google Drive) in flight (see [`docs/status.md`](docs/status.md)).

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
`docs/KNOWN_LIMITS.md` records the honest boundary; the demo video is
`docs/demo/folderchat-demo.mp4` (with `video_manifest.json`).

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
