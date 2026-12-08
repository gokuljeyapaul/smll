# I146 — the a21 flake investigation (issue #146: "a flaky test is a bug (G2), not a retry")

The 2026-12-08 review's local run reported **1 flaky**:
`a21_model_cleanup_off_by_default_payload_has_no_suggestions` [chromium] (86 passed /
2 failed — both the a43 IPv6 issue — / 1 flaky). "Flaky" there = failed once, passed on
Playwright's retry (`retries: process.env.CI ? 1 : 0`, playwright.config.ts) — i.e. a
transient failure that a fresh browser context cured.

## What was run here (all real, this host, retries=0 — nothing masked)

Three consecutive full runs of the WHOLE a21 spec (`e2e/a21_model_cleanup_flow.spec.ts`,
chromium, same file order as the suite — the heavy wasm-inference test runs immediately
before the flaky one, as in the review's full-suite run):

    $ npx playwright test e2e/a21_model_cleanup_flow.spec.ts --project=chromium --reporter=list

| attempt | result | flaky test's own time | exit |
|---|---|---|---|
| 1 | 3 passed (3.3m) | 18.7s | 0 |
| 2 | 3 passed (3.3m) | 18.4s | 0 |
| 3 | 3 passed (3.3m) | 18.9s | 0 |

(full logs: a21-attempt1.log, a21-attempt2.log, a21-attempt3.log, a21-loop.log;
per-attempt model-server logs: a21-model-server-attempt{1,2,3}.log — every model test
downloaded the full 396,705,472-byte body from the local server in one GET, the
healthy shape: `GET /model range=- status=200 sent=396705472` at 18:40:39.278, 18:43:56.898,
18:47:18.780 UTC)

The flaky test's budgets: `#model-ready` within **240 s**, the result poll within
**150 s**. Measured healthy runtime here: **18.4–18.9 s** — a >12× margin. Plus the
I146 GREEN runs re-ran the whole r2_2 spec 4× (16/16 testcases), and the full-suite
run on this tree (docs/evidence/I146/regression.log) runs the a21 spec again in both
engines. Historical CI: the last full postclip CI suite (VC1 merge, run 45947163107)
passed this test at 12.4 s [chromium] / 17.8 s [webkit] with ZERO "flaky" lines anywhere
in the run (95 passed, 51.3m) — greppable in that run's logs.

**Not reproducible locally: 0 failures in 3 dedicated attempts (9/9 tests) on this host.**

## Static analysis of the test's own assertions (the deterministic half)

`a21_model_cleanup_off_by_default_payload_has_no_suggestions` (e2e/a21_model_cleanup_flow.spec.ts:115)
asserts, after `modelReady()` and a real OCR pick: `#llm-status` `data-state === 'off'`,
and `#llm-include-tags` / `#llm-include-summary` count 0. With the model cleanup OFF
(the test never checks the toggle), `src/App.tsx` sets the result text, `llmSuggestions=null`
and `llmStatus='off'` in ONE synchronous React batch (step 6 of the pipeline), and the
suggestions UI renders only when `suggestions` is non-null (src/ui/Review.tsx) — which
only the `applied` model path (toggle ON + model ready) can set. `data-state` is 'off'
for this flow's entire lifetime. There is no interleaving in which those assertions can
fail while the test's own polls (`review-text` length > 0) have already succeeded: the
poll observes the same render that sets the status. **The assertions are race-free.**

That leaves only the two timeout paths — `modelReady()` (240 s) and the OCR poll
(150 s) — as failure modes. Both are the documented **Chromium network-stack /
download-stall family**:

- The #58 CI-stall saga (issue #58 comments, PRs #68–#71): rotating a12/a14/a21
  timeouts — bimodal (fast, or hung the full budget) — with the full 397 MB body
  served but never consumed; root-caused in PR #69 (the download read loop awaited
  `requestAnimationFrame` between chunks; loaded headless runners can starve rAF for
  minutes — fixed by racing the paint yield with a 50 ms fallback + a 20 s inactivity
  watchdog; "Local 16-vCPU machines never starve, which is why every local run
  passed").
- The residual documented in playwright.config.ts's own comment: "some CI browser
  contexts never deliver the 397 MB localhost model body (Chromium network-stack
  stall; per-context persistent — every watchdog abort in such a context also
  stalls). This retry re-runs the SAME test fully in a FRESH context whose network
  stack works" — `retries: 1` in CI only.

The review's single flake — on a loaded, IPv6-less review runner during a full 86-test
suite, cured by a fresh context — is exactly that documented residual: a per-context
Chromium stall, not an app bug and not an assertion race. The IPv6-lessness is
INDEPENDENT of a21 (its model server is `http://127.0.0.1:4599`, pure IPv4, both
before and after the I146 fix).

## Disposition: BLOCKED (a fix needs the stall to reproduce) — with numbers

- Attempts here: **3 dedicated full-spec chromium runs (9/9 tests passed, retries=0) +
  4 r2_2-spec runs + the full-suite run in this slice's evidence** — zero failures,
  zero flakes on this host.
- Historical: **0 flaky in the last full CI suite** (run 45947163107).
- Failure-mode analysis: the assertions are race-free (above); the only possible
  failures are the two documented timeout paths of the #58/#69 stall family, whose
  app-side root fix (PR #69: paint-yield race + watchdog) already shipped and whose
  residual (per-context Chromium network-stack roulette) is not fixable from the
  app or the test — the shipped mitigations are #69's watchdog (loud abort, never a
  silent hang) and the config's documented fresh-context retry in CI.
- The review's flake is one instance of that residual on the reviewer's loaded
  IPv6-less runner; it did not occur in any run here. Per issue #146's acceptance
  ("or a blocked note with numbers"), this is that note. Re-opening trigger: a
  RECURRED a21 flake with the stall shape (test at ~full budget, model-server log
  shows the body served, fresh-context retry green) should be attacked with the
  #70 failure-diagnostics artifact (the CI uploads test traces on any red) — the
  data to collect is already in place.
