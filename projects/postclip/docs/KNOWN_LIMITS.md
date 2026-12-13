# postclip — known limits (honestly recorded)

This is the project's known-limits document (the S6 deliverable, kept current
through round 2): **what was measured, what is `NOT_RUN`, and what a browser
simply cannot do here.** Every line is backed by committed evidence; nothing
is hidden behind a green checkmark. Round 1's per-ID accounting lives in
`docs/evidence/S6/conformance_report.md` and `docs/evidence/S6/summary.json`
(A01–A31: 29 `PASS` on the final tree, 2 `NOT_RUN`); round 2's IDs (A32–A46,
delivered by R2-1/R2-2/R2-3) are re-affirmed on the cleaned final tree in
`docs/evidence/R2-4/summary.json`, with the delivery proofs and per-flow
detail in the R2-1/R2-2/R2-3 summaries.

## What the product deliberately does NOT do

- **LLM cleanup ships disabled by default** (measured, A19; re-measured on
  #162). Since #162 the opt-in cleanup is a *rules-first keep/drop
  classifier*: the deterministic rules decide every line they can (they
  already remove the author/@handle header, counts and action rows), and the
  pinned Qwen3-0.6B is asked only about the few kept lines that look like app
  chrome (short, no sentence ending, no hashtag, not a list item, not the
  wrapped tail of a sentence). It may only *drop* those lines, so the
  @handle header the old rewrite kept can never come back, and content lines
  (including any part of an injected instruction) are never offered to it.
  **There is no time limit any more** (the old 60 s budget and 240 s cut-off
  are gone, owner decision on #162): the screen shows elapsed time and a
  working **Cancel**, which stops the model and keeps the rules result.
  Measured on the A19 standard set in Chromium
  ([`docs/evidence/I162/llm-eval-chromium.json`](evidence/I162/llm-eval-chromium.json)):
  the model was asked about **1 line across 17 fixtures** and its one drop
  was wrong, so its mean body F1 is **0.990 vs the rules' 0.997**; the
  slowest cleanup took **35 s** (it was 65–240 s). The model does not beat
  the rules, so the rules stay the default and no proposal to change that
  was opened. The opt-in toggle stays for anyone who wants it.
- **English only, by design.** The language gate rejects non-English
  screenshots with a clear message and runs no cleanup/LLM on them (A06;
  30 English + 5 German/Spanish fixtures, confusion matrix committed).
  Adding languages is future work, not a defect.
- **No storage, no accounts, no cloud, no telemetry.** The only persistence is
  the app-shell cache and the model cache. No post text ever reaches
  localStorage, IndexedDB, Cache Storage, OPFS, cookies, URLs, history,
  console output or any network request (A15, audited after every flow, with
  a seeded-leak negative control that proves the detector trips).

## What could not be verified here (`NOT_RUN` — not skipped silently)

- **A27 — real-device checks** (Web Share sheet + Telegram delivery, the
  installed-PWA share target on Android Chrome, clipboard on real iOS
  Safari): the plan's optional ~30-minute device pass by the owner (D12).
  No real phone is attached to this runner. Everything automatable is green:
  `navigator.share` is spied with its payload asserted, the share-target POST
  is simulated through the real service worker, and clipboard permission
  granted/denied states are exercised in Chromium.
- **A30 — real-phone LLM speed/RAM and WebGPU.** WebGPU is `NOT_RUN` on this
  Linux host by plan decision D8 (headless Chromium exposes `navigator.gpu`
  only via a software adapter; WebKit does not expose it). No WebGPU-path
  claim is made anywhere. Real-device numbers await the optional device pass.
- **WebKit on Linux cannot run the model cleanup** (S4 measurement): the
  397 MB wasm load fails with an engine-bug-family error. The app treats it
  as `unavailable` and shows the designed visible fallback; all real-model
  proofs (download, cleanup, guards) are Chromium-only on this host. Real
  Safari behavior is `NOT_RUN`.
- **WebKit memory numbers are `NOT_RUN`:** this WebKit build exposes no
  `performance.memory` (engine limitation, recorded — Chromium numbers only).
- **Playwright's WebKit on Linux grants no clipboard permissions** (S2
  record); the paste-event channel works for real WebKit users and is what
  the paste flow exercises there.

## Measured limits (over budget or imperfect, disclosed)

- **A ~20 MB adversarial-noise image** processes end to end — no crash, hang
  or tab failure (A28) — but its OCR stage takes ~30 s (Chromium) / ~45–49 s
  (WebKit), over the 5 s per-fixture OCR budget. Mitigations were measured
  and rejected: PSM SINGLE_BLOCK for downscaled inputs (no effect — the LSTM
  pass over noise glyphs is the cost) and a lower OCR pixel cap (degrades
  real large screenshots). The 4000 px plan fixture stays within budget
  (~0.6–2 s).
- **The OS share sheet, the Telegram app handoff and the native install
  prompt are browser/OS chrome** — not automatable. A08's service-worker POST
  is the plan's specified simulation of the Android share sheet; A11's
  installability is checked structurally (manifest + SW + offline reload).
- **The strict CSP ships as a `<meta>` policy** (the static build's own
  artifact). `frame-ancestors` cannot be enforced in a meta policy (CSP spec)
  and belongs to the hosting layer (plan D10 keeps hosting out of scope).

## Model persistence and storage (delivered in R2-3) — measured and disclosed

- **In-session, a wiped/private model store is NOT distinguishable from a
  first visit on this engine matrix** (MEASURED before any change:
  `docs/evidence/R2-3/env-probe.json`): headless Chromium reports
  `navigator.storage.persist() === false` in EVERY context — a persistent
  profile, an incognito window and an ephemeral context alike — and the
  SAME 10 GiB quota in incognito as in a normal profile; WebKit reports
  `persist() === false` with a 1 GiB quota. A write/read probe succeeds
  everywhere in-session. Consequences, all honest:
  - `persist()` IS requested at the user's download opt-in (never silently
    at load, issue #78's rule) and the result is recorded — but it never
    gates the offer, because on this matrix it would block every legitimate
    download while detecting nothing.
  - The no-room refusal is REAL (the estimate is measured at the download;
    the bar is the pinned size × 2, the promote's temp+final peak).
  - The volatile refusal (the kind explanation, no download offered) is
    wired to the storage provider's signal; its deterministic coverage is
    the test-only `?testStorage=volatile` override (A29: absent from the
    production bundle). A real private window on the owner's devices may
    look different — A27's optional real-device pass would measure it.
- **The fresh-start cache check trusts size + the recorded sha256 marker**
  (`model-<sha>.verified.json` in the model cache): a marker that dies with
  a partially-evicted cache costs one 397 MB re-hash (by design,
  fail-closed). Corruption AFTER the marker was written is not re-detected
  at launch — the same trust model as every browser cache; the download
  itself always verifies before caching (A12/A13 unchanged).
- **The existing download-flow specs open the Advanced section before the
  download click** (a12/a13/a14/a21/eval/uc13/demo/a29, changed with the
  UI in the R2-3 PR): the flows and their assertions are otherwise
  unchanged and unloosened — the download is an opt-in inside a collapsed
  section now (A40).

## Nested-image text and the share-first screen (delivered in R2-1) — measured and disclosed

- **Text inside pictures within the screenshot (A35, nested-image text).**
  Measured on the three synthetic nested-text fixtures (a quoted card, a
  launch banner and an event poster — each rendered as a REAL rasterized
  picture embedded in the card, ground truth committed as
  `nested_image_text`): nested-token recall **100.0% per fixture in both
  Chromium and WebKit** (multiset token recall, raw pre-cleanup OCR vs the
  ground truth; bar stated at ≥ 75%; per-engine JSON:
  `docs/evidence/R2-1/nested-text-recall-*.json`). That number is honest for
  this fixture set — flat synthetic pictures at screenshot resolution. It is
  NOT a promise about arbitrary photos: text in photos of physical scenes,
  heavily stylized logos, extreme perspective or very small print will read
  worse, exactly like the plan's honesty statement says about arbitrary real
  screenshots.
- **Which words came from INSIDE a picture is not labelled.** The R2-1 design
  intent showed the nested text labelled ("Text found inside the pictures:
  …"); the shipped app includes the text in one flow but does not label its
  origin, because OCR returns text without image-region segmentation and no
  segmentation model ships. Disclosed rather than faked.
- **The share-target POST route (A32/A36) is Chromium-only** (as A08):
  WebKit-on-Linux does not serve the service-worker share route, so the
  WebKit proof of the result-first screen is the pick path (A33); the share
  path itself is proven in Chromium, the platform the plan assigns it to.
- **Real installed-PWA sharing (Android) and the real iOS share sheet stay
  `NOT_RUN`** (A27, the plan's optional real-device pass; the automation
  simulates the exact service-worker POST the Android share sheet makes).
- **iPhone cannot receive shares in a plain web app** — a platform limit,
  honestly documented with the supported host-app route in
  `docs/INTEGRATION.md` (the host messaging contract is R2-2, issue #79).

## LLM and pipeline behavior (S4–S6 measurements) — disclosed

- **CSP enforcement: everything else ships and is asserted enforced.**
- **Suggestion summaries are accepted only when every word is traceable to
  the OCR text** (paraphrases with new words are dropped — fail closed), so
  the summary suggestion is often absent by design.
- **The real model obeyed an injection once** in the S4 measurement (into its
  tags array, under JSON-schema constrained decoding — probe-log.md). The
  deterministic demotion guard defuses this class on the applied path; the
  fixtures prove the guarded behavior on the real model. This is not a
  general prompt-injection impossibility result.
- **Offline model download UX**: the model download needs the network
  exactly once (first use, ~397 MB, with visible progress and a resumable
  Range request). Before that, offline users get the deterministic pipeline
  with a clear banner explaining what the model would add. After caching,
  processing makes zero network requests (A14) and works fully offline.
- **Service-worker UPDATE behavior** is not exercised (each Playwright
  context is fresh); the SW keeps `postclip-model-*` caches alive across
  activates.

## Optional real-device pass (A27/A30) — checklist for the owner

If you spend ~30 minutes with a real phone (the plan's D12), record the
results in issue #59:

1. **Share sheet + Telegram (Android Chrome or iOS Safari):** open
   `https://<host>/` (any static host serving `dist/`), pick a fixture
   screenshot, review, tap **Share** — the OS share sheet should offer
   Telegram; the shared text should equal the review text. (Automated here:
   payload asserted via `navigator.share` spy.)
2. **Installed-PWA share target (Android Chrome):** install the PWA, then
   from the gallery share a screenshot *to* PostClip — the app should open
   on the review screen with that image processed. (Automated here: the
   multipart POST through the real service worker.)
3. **Clipboard on real iOS Safari:** Copy, then paste into Notes — the text
   should match. (Automated here: real clipboard round-trip in Chromium.)
4. **Real-phone LLM speed/RAM (optional):** opt in to the model cleanup and
   note how long a cleanup takes on the phone's SoC and whether WebGPU is
   usable. (Automated here: WASM-path numbers, Chromium only.)

## Where the numbers live

Latency/memory budgets: `docs/evidence/S5/` (delivered) and the S6 re-run in
`docs/evidence/S6/e2e.log` (headless-Linux, single-threaded WASM, 16 vCPU /
62 GiB container — real-device behavior differs and is `NOT_RUN`). OCR
accuracy: `docs/evidence/S0/` + every later re-run. LLM measurements:
`docs/evidence/S4/`. License/dependency audit:
`docs/evidence/S6/license_inventory.json`. Videos:
`docs/evidence/video_manifest.json` + the committed demo
`docs/demo/postclip-full-demo.mp4` (the former S6 compilation tour was
removed from the tree by the owner's instruction, 2026-11-26).
