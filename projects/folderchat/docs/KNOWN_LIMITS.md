# folderchat — known limits (honestly recorded, built up slice by slice)

This is the project's final known-limits document (the S5 deliverable, kept
current): **what was measured, what the product deliberately does not do, what
is `NOT_RUN`, and what a passing suite does not prove.** Every line is backed
by committed evidence; nothing is hidden behind a green checkmark. The
per-ID accounting lives in `docs/evidence/S5/conformance_report.md` and
`docs/evidence/S5/summary.json`.

## What the product deliberately does NOT do

- **The SLM answer mode ships OFF by default — re-measured twice, both honest.** The S0 free-path bench
  (`docs/evidence/S0/model_selection.md`) found no candidate meeting the plan's three ship-rule bars under
  token F1; the I161 re-examination (issue #161, `docs/evidence/I161/`) first diagnosed the metric itself —
  the free-path generations rescored under the meaning-based (NLI) metric showed the token metric could not
  distinguish a correct paraphrase from a wrong answer — then rebuilt the mode as **quote-then-compose
  constrained generation** (the model selects passage-sentence ids through a grammar or abstains with
  'none'; it composes one cited sentence per selected id under the pinned NLI faithfulness guard; when
  every restatement fails the guard, the SELECTED sentences ship verbatim with their mechanical citations —
  the quotes are the ground truth, an invention is never displayed, the fallback is recorded, never
  silent) and re-ran the bench with the ship rule applied BY MACHINE: **the BM25 top-passage baseline still
  ships as the default answer mode ("find passages")** — the baseline scored meaning-correct 1.0 on the
  fixture (SATURATED at the extractive ceiling — the alarm fired, and a saturated deciding metric may not
  decide a default), so the +10 pp margin is unreachable, and abstention F1 fails for every candidate
  including the baseline (the A06 PARTIAL carried). The constrained SLMs measured **meaning-correct 0.9
  with citation precision 1.0 and injection leak 0.0** (vs the free path's 0.0 rescore) — a real, published
  improvement that still does not clear the plan's bars; the SLM remains an explicit opt-in with every
  number published. The optional reranker was measured by machine and does NOT ship (both candidates lost
  en recall@8 vs the shipped hybrid path). The shipped default guarantees verbatim-quoted passages with
  file + page/heading anchors; it does not generate prose.
- **The constrained SLM answer mode accepts-and-ignores the conversation window (disclosed).** The
  deterministic A27 resolver already rewrites a follow-up into a standalone question BEFORE retrieval, and
  each composed sentence is grounded by its selected source sentence — so the bounded conversation window
  adds nothing to the constrained composition. The window machinery stays shipped and asserted on the
  legacy free path; the R2-conv committed evidence is historical and its --verify path skips the SLM, so
  no gate breaks — the behavior change is real and disclosed here.
- **Only English and Spanish answer; every other configured language is
  refused, and Japanese is configured-but-refused by measurement.** A language
  ships enabled only with a recorded passing per-language eval (retrieval
  recall@8 ≥ 0.90 and shipped-answer gold-span surfacing ≥ 0.80 on that
  language's own synthetic fixtures, `docs/evidence/S4/eval/`). Japanese is
  measured failing (surfacing 0.200) and is answered with a clear
  `UNSUPPORTED_LANGUAGE` notice and keyword results — never silently
  attempted. The pinned SLM fails its ship rule in all three measured
  languages and is never claimed.
- **No OCR, no document editing, no Drive write access, no multi-user server,
  no cloud inference** (plan non-goals). Photos of text are out of scope; the
  server binds localhost by default and `--lan` is a same-Wi-Fi, QR-token
  opt-in that never leaves the local network.
- **The app never uploads anything.** Local files are read in place; Drive
  files are exported to memory just long enough to extract text; only the
  extracted text, hashes and links go into the local SQLite index.

## What could not be verified here (`NOT_RUN` — never silently skipped)

- **A11 — the live direct-connection sign-in** (real Google account, read-only
  OAuth): needs the owner's OAuth "Desktop app" client config
  (`FOLDERCHAT_GOOGLE_CLIENT_SECRETS`) and a test account; neither exists on
  the building runner. Until the owner runs it, the direct connection is
  proven only against the recorded, sanitized Drive API contract fixtures
  (`fixtures/drive_contracts`) and the deterministic OAuth pieces. Checklist:
  `docs/evidence/S2/A11_LIVE_CHECKLIST.md`. No credentials were ever committed.
- **O03/O09 — owner confirmation items.** The synced-folder behaviour is
  confirmed on a real Drive for desktop folder only by the owner (O03, the
  `docs/evidence/S2/owner/` artifacts); the demo video
  (`docs/demo/folderchat-demo-r3.mp4`, O09 — the round-3 re-record on the
  personality UI; the round-2 record `docs/demo/folderchat-demo-r2.mp4`
  was retired by the owner's keep-the-latest rule, issue #119, and O07's
  confirmation carries to O09 — the S5 record before it the same way,
  issue #112, O04→O07) is confirmed as "the round-3 product working end
  to end" by the owner. The agent never ticks these.
- **Real phones.** The UI's phone-size behaviour is proven in headless
  Chromium at 360×800 / 390×844 (A20/A22/A26); no physical phone was attached
  to this runner.

## Google Drive (S2, unchanged)

- **Google OAuth apps kept in "Testing" mode issue refresh tokens that expire
  after 7 days.** After that, the stored token is dead: `drive sync` reports
  "token missing — run folderchat drive connect again" and the UI shows the
  same state; the app never crashes and never silently degrades (tested).
- **Drive for desktop does not exist on Linux** (the building host is Linux),
  and its on-disk layout can change. Synced-folder support is tested on a
  documented-format synthetic mirror (`fixtures/drive_synced`, built from
  Google's documented behaviour, never a real mirror) and is confirmed on a
  real Drive for desktop folder only by the owner (the O03 item). Shortcut
  (`.gdoc`/`.gsheet`/`.gslides`) parsing is best-effort and fails closed:
  listed with a reason, never a crash.
- **Synced Google Docs/Sheets/Slides contain no text.** In the mirrored folder
  they are placeholder shortcut files; folderchat lists them with the reason
  "Google-native file: connect Drive directly to index its text" and never
  indexes them empty. Their text is only reachable through the owner-gated
  direct connection.
- **The direct connection indexes everything the account can read** (My Drive
  + Shared with me + shared drives); a per-folder picker is not in v1.
- **Synced-folder files have no Drive link.** Shared answers use the readable
  Drive location ("Google Drive › My Drive › Policies › travel_policy.md,
  p. 3") and say recipients need Drive access (D4/A10); direct-connection
  files use the real `webViewLink`.

## Languages (S4, the measured limits, carried verbatim)

- **Language detection is deterministic over the CONFIGURED languages only**
  (script + configured function words, `src/folderchat/langs.py`): a question
  in an unconfigured language either falls to the configured default or is
  detected as its closest configured relative (e.g. a French question may
  score enough Spanish function words to be detected as Spanish). Either way
  it never gets a generated answer the build has not measured — enabled
  languages answer, everything else gets keyword results — but the notice
  names the detected configured language, not the user's actual language.
- **A terse question (fewer than 3 word tokens, or no letters) falls back to
  the configured default language** and is answered there; the detector never
  refuses a terse English question, at the cost of not being able to flag
  terse questions in other languages.
- **Each per-language eval indexes ONLY that language's synthetic corpus**
  (the language is measured in isolation); a mixed-language index is the
  real-world case and is exercised by the e2e tests and the demo, not by the
  eval bars.
- **CJK text has no BM25 keywords in this stack** (the term regex and SQLite
  FTS5's unicode61 tokenizer yield no word tokens for Japanese), so keyword
  results for CJK-script questions come from the vector side (the pinned
  multilingual-e5 embedder) — and the extractive key-sentence answer path
  cannot surface gold spans without term overlap, which is the measured
  reason Japanese fails its answer eval (`docs/evidence/S4/eval/ja.json`).
  Proper CJK word segmentation is future work.
- **The per-language SLM measurement is a small recorded subset** (3–4
  answerable + 1 unanswerable questions per language, raw captures
  committed), not a full per-language bench; the S0 full-set English
  measurement stands as the English record.
- **The per-language eval re-verification recomputes retrieval + answer
  verdicts but not the SLM subsets** (real asks are non-deterministic in
  latency and output; their raw captures are the committed evidence).

## Answering (S0, unchanged)

- The shipped default answer mode is "find passages" — the measured ship rule
  (no candidate met all three bars; numbers in `docs/evidence/S0/`). The SLM
  remains an explicit opt-in; its opt-in latency is minutes-scale on CPU and
  it is timeout-guarded (300 s) with a visible fall-back to passages.
- A passing suite proves behaviour on the synthetic corpora and the owner's
  test Drive used; it does not prove accuracy on arbitrary documents.

## Licenses and the supply chain (S5)

- **The dependency + model license inventory** is
  `docs/evidence/S5/license_inventory.json` (generated by
  `scripts/audit_deps.py`, real installed tree, every license resolvable, no
  telemetry SDK, model pins byte-verified). The audit's detectors are proven
  live by a seeded negative control that trips every detector class
  (`docs/evidence/S5/audit-negative-control.txt`).
- **The project itself (folderchat) declares no license in `pyproject.toml`
  yet** — the owner chooses the product license; the monorepo root carries no
  LICENSE file either. Recorded, not a dependency violation.
- **fpdf2 (LGPL-3.0-only) is a fixture-generation-only dependency**
  (`scripts/gen_fixtures.py` writes the synthetic PDFs); `src/folderchat`
  never imports it at runtime.
- **The demo video is a real recorded run, time-compressed where stated.**
  The indexing stages are compressed by the factor printed on their caption;
  every other stage runs at natural pace; the raw terminal session and the
  driver's in-run assertions are the committed evidence
  (`docs/demo/video_manifest.json`).

## Conversation mode (R2, issue #110)

- **The deterministic resolver ships by default; it is a heuristic, not semantics.**
  Follow-ups are rewritten into standalone questions composed ONLY of the user's
  own previous words (never assistant or document text, so a quoted passage
  can never ride the rewrite into the prompt — the A07 posture holds). The
  contract is executable: `fixtures/conv_eval.jsonl` (15 items), and the
  resolver's exact-match accuracy plus the SLM-assisted rewrite's accuracy on
  the same set are measured and published in
  `docs/evidence/R2-conv/eval/conv_eval.json`, whatever the numbers are. An
  SLM-assisted rewrite is enabled only when it wins the recorded ship rule
  (`config/conversation.yaml`: exact accuracy ≥ deterministic + 0.10 AND ≥ 0.80);
  a follow-up whose meaning needs real semantics resolves to a mechanical
  reading that is always shown as "Interpreted as" — never silently.
- **Per-chat memory is transient, and a hard kill delays (not prevents) the wipe.**
  The jsonl spool under `<data dir>/tmp/sessions/` exists for refresh/crash
  recovery only; it is wiped on conversation end, on server shutdown (the
  atexit path runs on uvicorn's graceful SIGTERM exit), by `folderchat reset`
  (the whole `tmp/` tree goes), and by a TTL sweeper for abandoned sessions —
  which also removes crash residue past its TTL. A `SIGKILL` (not SIGTERM)
  skips the atexit wipe; those files then survive only until their TTL.
  `folderchat reset` from a second process removes a running server's spool
  files but cannot reach its in-memory sessions; they vanish at their next
  end/TTL (the files are gone immediately).
- **The SLM conversation window quotes prior answers.** The bounded window
  (last N turns, each capped, measured with the model's own tokenizer against
  the prompt budget — A30) includes prior assistant turns, which quote
  document text. The A07 injection guard still applies to every generated
  answer; a hostile conversation can waste the SLM opt-in turn (it degrades to
  passages with a visible notice).
- **The single-flight rule still holds server-wide.** The local model answers
  one ask at a time; a second concurrent SLM ask (any session) fails closed to
  passages with a visible reason.

## What a passing suite does not prove

Accuracy on documents you did not test, behaviour on hardware you did not use
(no real phone, no real Drive for desktop install was ever attached to this
runner), anything the owner has not yet confirmed (O01–O04), and the live
Google sign-in (A11). Those are recorded above as `NOT_RUN` / pending owner
review, never as green.
