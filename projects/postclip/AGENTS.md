# AGENTS.md — postclip

## Mission

Build **postclip**: an installable single-page web app (React + TypeScript + Vite, PWA) that reads a screenshot of a social post in the browser (OCR), tidies the text with a small local language model where the browser can run one, lets the user review/edit it, and shares, copies or exports it. No cloud, no accounts, no stored posts, English only. The complete, linted specification is `docs/BUILD_PLAN.md`; follow it. This project lives at `projects/postclip/` inside the single smll monorepo: do not run `git init`, do not touch other projects.

**Autonomy.** You are expected to run without asking the owner questions. Decide, record the decision in the ledger or the slice issue, and continue. Stop and report only under the stop conditions below. A one-line instruction such as "continue postclip" is the whole launch message: everything else you need is in these files and in the issue queue.

**Skills (optional).** If your runner has the `atina-skills` installed, they describe *how to work* (testing, evidence, queue etiquette), never *what to build*. This file and the plan always win over a skill.

**Runners.** This file and the plan are runner-neutral. Mechanics that differ per environment (how to create and merge a PR, which hosts must be reachable, what may be installed, command time limits) live in `docs/runners/`; read the one for the environment you are in (`hermes.md` or `claude-code-web.md`). A runner doc never relaxes a rule here: on any conflict, this file and the plan win — stop and report.

## Read first (in this order)

1. Monorepo-root `AGENTS.md` (branch / PR / evidence rules).
2. This file, `README.md`, `docs/BUILD_PLAN.md` **in full**, `docs/status.md`, `milestone-status.json`, `docs/evidence/`.
3. Run `bash scripts/verify.sh` and `bash scripts/preflight.sh`; resume from the ledger and the issue queue, not from chat history.
4. First session only (no `docs/evidence/S0/runner-smoke.md` yet): run the smoke test in your runner doc and record its real results there.
5. Check that `main`'s latest CI run is green before starting a slice; if it is red, find out why first.

## Hard rules

- **Honesty over green.** Statuses are `PASS | PARTIAL | NOT_RUN | BLOCKED`. `PASS` is allowed only when a committed JUnit testcase that passed backs it (`scripts/verify_evidence.py` enforces this, per browser engine for `web` IDs). Never invent logs, numbers, hashes, versions, videos or screenshots. A check you did not run is `NOT_RUN` (e.g. real-device checks A27/A30, WebGPU).
- **Real components.** E2E tests drive real Chromium and WebKit through Playwright against the built app, with the real in-browser OCR engine and the real pinned model weights. Vitest may stub pure logic; stubs/mocks never count as evidence for OCR, LLM, offline, storage or share behavior. Spying on `navigator.share` to assert the payload is allowed (the OS share sheet is not automatable); faking the clipboard, permissions or the service worker *inside the app* to make a flow pass is not.
- **No storage, no telemetry, no cloud.** Allowed persistence is only the app-shell cache and the model cache; no post text in any storage, URL, history, console output or network request; no analytics/crash SDKs; a strict CSP; after the model is cached, processing makes zero network requests. See "Privacy and no-storage design".
- **Synthetic data only.** Fixtures are generated fictional posts; no real people, real screenshots, real brand marks or logos. The product does not scrape or call LinkedIn or any service.
- **Fail closed.** Bad/corrupt/unsupported input, a bad model file, invalid LLM output, or a failed guard degrades to the previous safe stage with a visible flag; nothing is silently dropped or invented.
- **Resolve versions at build time** (latest mutually compatible library versions), pin them in the lockfile, and record them in `docs/evidence/<slice>/versions.json`. Do not copy versions from this repo's docs or from web search snippets. Hashes and measurements must come from real downloads/runs and be recorded with the command that produced them.
- Test hooks and the eval runner exist only in dev/test builds and must be absent from the production build (A29).
- Never commit secrets, per-flow videos, model weights, `node_modules`, build output or machine-specific paths. The only committed video is the ≤ 15 MB demo asset in `docs/demo/` (the natural-pace full-working demo, owner-authorized in issue #73, re-recorded in PR #88 and again on the current app by the owner's 2026-12-14 re-record instruction — DV3, the keep-the-latest rule: the record always shows the shipped app; the former S6 compilation was removed from the tree by the owner's instruction, 2026-11-26 — recorded in `docs/evidence/VC1/`).

## Delivery loop (one slice = one PR)

Slices S0–S6 are defined in `docs/BUILD_PLAN.md`. For each slice:

1. `git checkout main && git pull --ff-only`; check the previous slice is `MERGED` on GitHub; run `bash scripts/preflight.sh` (BLOCKED if a required prerequisite is missing — plan D6 lists what you may install).
2. Branch `feature/postclip/S<n>-<short-name>`.
3. **RED first**: write failing behavioral tests (Vitest assertions, a Playwright flow failing on missing behavior, or an eval check failing). A scaffold that builds may be committed first. Build/import errors are not RED. Save real output and exit code to `docs/evidence/S<n>/red.log`.
4. **GREEN**: implement; run typecheck, lint, Vitest, Playwright e2e in Chromium **and** WebKit, the eval runs, negative tests and all prior regression; save `green.log`, `e2e.log`, `negative.log`, JUnit XML under `docs/evidence/S<n>/junit/` named `chromium*.xml`, `webkit*.xml` and `host*.xml`, plus `versions.json`.
5. **Record video** of every passing Playwright flow (Playwright's video recording) to `artifacts/video/` (never committed); append entries with sha256, size, duration and the JUnit testcase to `docs/evidence/video_manifest.json`. In S6 produce the single compressed compilation video and commit it (that S6 asset was later removed from the tree by the owner's instruction, 2026-11-26 — see `docs/evidence/VC1/`; the committed demo since then is the full-working one).
6. Produce the **Owner-visual** artifacts the plan lists for this slice (plan, "Conformance"), viewable from a phone, and post the tick-list in the slice issue (the owner answers `O01 ok` / `O02 no: <why>`; never tick items yourself). Write `docs/evidence/S<n>/summary.json` (schema below), update `docs/status.md`, `milestone-status.json` and README commands. Set phase `BUILDING` in S0 and `COMPLETE` only when S6 is merged.
7. Review the staged diff for secrets/stray files; open **one PR** with `.github/pull_request_template.md`, honestly filled in, then follow the merge policy below.

### `summary.json` schema

```json
{
  "slice": "S0",
  "source_digest": "<output of: python3 scripts/verify_evidence.py --print-digest, run on the final tree>",
  "tested_on": {"os": "", "node": "", "chromium": "", "webkit": "", "host": "runner + cpu/ram/disk"},
  "acceptance": {
    "A02": {
      "status": "PASS",
      "tests": ["junit:docs/evidence/S0/junit/chromium.xml::<testcase>", "junit:docs/evidence/S0/junit/webkit.xml::<testcase>"],
      "videos": ["video:uc01_chromium", "video:uc01_webkit"],
      "notes": ""
    }
  },
  "commands": {"red": {"command": "", "exit_code": 1, "evidence": "docs/evidence/S0/red.log"}},
  "limitations": []
}
```

`PARTIAL`, `NOT_RUN` and `BLOCKED` entries must carry `notes` explaining exactly what was and was not done. `video_manifest.json`: `{"videos":[{"id","path","sha256","size_bytes","duration_s","engine","junit":"junit:<path>::<testcase>"}]}`.

## Work queue (GitHub issues)

postclip follows the monorepo-wide **Work queue** rules in the root `AGENTS.md` (pick, trust by GitHub login, claim, proof-of-done, blocked / needs-decision, owner-visual tick-lists). Project specifics:

- Issues carry the `postclip` label: the epic and one issue per slice `postclip S0 … S6`, generated from this plan by `python3 ../../tools/gen_issues.py --project postclip` (preview by default; `--create --repo owner/name` creates them).
- The plan stays the single source of truth; issues link to it. If there are no issues, work from the ledger.
- Owner-visual items are the `O` rows in the plan's Conformance section; the owner confirms them in the slice issue and they never block the next slice.
- Use the runner doc's REST recipes if `gh issue` is unavailable.

## Merge policy (owner-authorized, guarded)

**Do not wait for the owner.** The owner has chosen autonomous merging: when the conditions below hold, merge and continue to the next slice. Planner review (the `P` rows) and owner-visual confirmation (the `O` rows) are **asynchronous and never block a merge**; the owner and the planner review afterwards, and defects come back as new issues for a later round. `READY_FOR_MERGE` is only for when the platform refuses the merge, not for caution.

`main` is branch-protected (a PR and a passing `monorepo / verify` are required, enforced for admins), and the agent is still the final judge. You may merge your own PR (squash) — using the merge command of your runner doc — only when **all** hold: `monorepo / verify` passed on the PR head; `bash scripts/verify.sh` and the full local suite passed on the same tree with committed evidence whose `source_digest` matches; the diff contains only in-scope files; nothing is BLOCKED. If the runner cannot create or merge PRs (refused by the platform), stop with the slice `READY_FOR_MERGE` and report the exact error; never work around it. Then verify GitHub reports `MERGED`, pull `main`, record the merge SHA in the **next** slice's status update (never in its own PR), and continue automatically.

Never: push to `main`, force-push, bypass checks, change repo/org/runner settings, edit `.github/` (unless the owner explicitly approves the single `setup-node` contingency in plan D1), spend money, tag or release, upload anything, install anything beyond plan D6.

## Stop conditions (report `BLOCKED`; do not improvise)

A missing required prerequisite, or the environment running out of RAM/disk for a required step (report the real numbers; never silently skip required evidence); a build or test you cannot fix honestly within the slice after 3 genuine attempts; CI failing after 3 attempts or for an unattributable reason; anything requiring weakening/skipping/faking a test or inventing a number; the plan's premise contradicted by facts (comment on the PR with evidence first); the runner's Node too old for the toolchain (ask the owner).

## Reporting

After every merged PR: slice, branch, PR URL, each test command with exit code, evidence paths, per-acceptance-ID status table, video manifest entries, merge SHA from GitHub, limitations, next slice. After S6: final conformance summary (proven / partial / not run), the list of videos with paths and hashes, and `docs/KNOWN_LIMITS.md`.
