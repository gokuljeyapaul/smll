# Keel — full harness plan (v1)

> A Claude Code plugin that takes a PRD or a one-line prompt and delivers a working, proven product — or makes a safe, proven change to an existing codebase — while spending as few tokens as the job allows and telling you, all the time, what it is costing.

Working name **Keel**. Grounded in the research report `reports/AI coding agent harness landscape.md` (cited below as "R§n" for its design principles). Several 2026 numbers there were only seen via search snippets; the plan treats them as starting assumptions that Keel's own measurement suite (§9) re-checks.

---

## 1. Design principles (from the research)

| # | Principle | Evidence (R) |
|---|---|---|
| P1 | One builder at a time by default; subagents only for read-only search, independent judging, and oracle-checked parallel work | Multi-agent 1.7–5× cost, no significant gain (R§1) |
| P2 | Tiny core loop, rich tool interface: bounded views, lint-guarded edits, agent-readable test output | SWE-agent, mini-swe-agent (R§3) |
| P3 | Tests are an adversarial surface: lock them, hash them, detect special-casing, grade outside the agent | 54% cheating on impossible tasks (R§4) |
| P4 | A layered verification stack and a judge that cannot edit | Best@8 73.8 vs 57.9; evaluator lessons (R§6–7) |
| P5 | Security gate beyond functional tests | 74% functional vs 18.4% secure (R§8) |
| P6 | Durable state on disk, fresh context per slice, handoff over compaction | Anthropic long-running harness; compaction cost (R§9–10) |
| P7 | Minimal, lazily loaded context; short human-reviewed map file | AGENTS.md study, context rot (R§11) |
| P8 | Spec sized to the change; acceptance criteria become executable checks | Planner ablation; SDD null result (R§12) |
| P9 | Brownfield: verified onboarding → pin → change → gate; migrations = deterministic recipes + LLM tail | Meta ACH, Google/Airbnb (R§13–15) |
| P10 | Invariants in hooks and policy code, never only in prompts | (R§16–20) |
| P11 | Every claim re-derived and receipted; every scaffold component has an off switch and a measurement | (R§22) |
| P12 | **Cost is a first-class quality metric**: the cheapest model and the fewest tokens that still prove the result | §6 |

---

## 2. How it runs: entirely inside Claude Code

No `claude -p`, no Agent SDK, no API key for Claude. Keel is a **Claude Code plugin** that you install once; it runs in your normal interactive session on your subscription (the unmodified Claude Code binary, which Anthropic's terms allow).

| Component | Built from | Role |
|---|---|---|
| **Commands** | Slash commands + skills | `/keel:new`, `/keel:build`, `/keel:status`, `/keel:cost`, `/keel:adopt`, `/keel:migrate`, `/keel:fix`, `/keel:budget` |
| **Coordinator** | Your main session, kept thin | Reads the work graph, dispatches slices, never holds raw files or logs |
| **Subagents** | `agents/*.md`, each with its own `model` + `effort` + tool list | planner, architect, builder, test-writer, judge (no edit tools), security-reviewer, scout (search), log-reader |
| **Hooks** | `hooks/` — plain scripts, zero model tokens | Enforcement, output trimming, cost metering, alerts, verification triggers |
| **MCP server** (`keel-mcp`, TypeScript, local) | Tools the agent calls instead of editing state files | `ledger.*`, `plan.*`, `verify.run`, `receipt.*`, `budget.*`, `cost.*`, `second_opinion` |
| **Deterministic CLI** (`keel`) | Node scripts called by hooks and CI | Runs checks, records evidence, computes cost, renders reports |
| **Status line** | Claude Code status line script | Always-visible cost and progress indicators (§6.5) |
| **CI workflow** | GitHub Actions | Re-runs every claimed check independently; the final word |

**Other models from inside Claude Code**
- **Codex** via `codex mcp-server` → a cross-family second judge / second opinion, signed in with your ChatGPT plan (or API key).
- **Ollama Cloud** via a small MCP tool → cheap bulk jobs and a third opinion. Optionally Claude Code itself pointed at Ollama's Anthropic-compatible endpoint, only if measurement says it works.

### 2.1 Any host: Keel core + host adapters

Claude Code is the first host, not the only one. Keel is split so a user with **only Codex**, or **only Ollama Cloud**, gets the same product:

- **Keel core (host-neutral):** spec, work graph, ledger, receipts, cost ledger, policy, the `keel` CLI, the `keel-mcp` server, git hooks, and the CI re-check. Skills are written once as `SKILL.md` (supported by Claude Code, Codex and others) and the map file as `AGENTS.md`.
- **Host adapters:** each maps Keel's roles, model ladder, enforcement and cost indicators onto what that host offers.

| | **Claude Code** (Claude plan) | **Codex** (ChatGPT plan or API key) | **Ollama Cloud only** (via Pi) |
|---|---|---|---|
| Agent loop | Claude Code | Codex CLI / IDE | **Pi** coding agent (MIT, TypeScript, Ollama-capable) with a Keel extension. Alternatives if measured better: Codex CLI's Ollama provider, or Claude Code on Ollama's Anthropic-compatible endpoint |
| How Keel installs | Plugin: skills, subagents, hooks, MCP, status line | `AGENTS.md` + skills + `keel-mcp` + Codex profiles + git hooks | Pi extension + skills + `keel-mcp` + git hooks |
| Model ladder | Haiku → Sonnet → Opus | Codex's small/fast model → standard model; reasoning effort low → high, via profiles | Small open model → large open model (e.g. coder vs. frontier-size models on Ollama Cloud), chosen by measurement |
| Roles in fresh context | Subagents | Separate Codex runs/threads per slice, started by Keel | Pi sessions per slice, started by the extension |
| In-session enforcement | Hooks (strongest) | Sandbox + approval mode, MCP-gated state, git pre-commit/pre-push hooks | Pi extension intercepts tool calls; git hooks |
| Final enforcement | CI re-check | CI re-check | CI re-check |
| Cross-family judge | Codex or Ollama via MCP | Claude (if available) or Ollama via MCP | A second, different open model on Ollama |
| Cost indicators | Status line + `/keel:cost` | `keel watch` pane + `keel cost` + Codex notify hook | Pi footer via extension + `keel cost` |
| Limits to respect | 5-hour + weekly plan windows | ChatGPT plan usage windows, or API spend | Ollama Cloud plan usage limits |

**Ollama-only caveats.** Open models are generally less reliable at long tool-use sequences, so on that host Keel defaults to smaller slices, more tier-0 (deterministic) work, stricter gates, and a judge from a different model family; the measurement suite decides which Ollama models fill which roles, and Keel refuses a role for a model that fails it.

**Codex note.** A ChatGPT plan includes Codex usage with its own limits (no extra bill); an API key bills per token. Keel's cost system reads whichever applies and shows plan usage or money accordingly. Exact Codex hook/subagent capabilities are confirmed when the adapter is built; where a host lacks an enforcement point, git hooks and the CI re-check cover it.

---

## 3. The workflow

### 3.1 Greenfield: PRD or prompt → full product (`/keel:new`)

1. **Intake.** Accepts a PRD file, a URL-free pasted spec, or one line. For a prompt: a **short interview** (only questions whose answer changes what gets built); everything else becomes a written, visible assumption.
2. **PRD lint.** Flags ambiguous, contradictory, untestable or missing requirements (users, data, auth, failure states, performance, privacy, accessibility, cost of running).
3. **Product spec** (`.keel/spec/`): personas, user journeys, acceptance criteria as numbered, checkable statements (EARS / Given-When-Then), non-goals. **← You approve.**
4. **Architecture + stack** with a decision record, a threat model, and an **estimated build cost** (§6.6). **← You approve.**
5. **Work graph** (`.keel/graph.json`): slice S0 is a walking skeleton (UI → API → DB → CI → preview deploy); then one user-visible capability per slice, each mapped to its acceptance IDs.
6. **Slice loop** (§3.4), one slice at a time, each ending in a PR.
7. **Done** = every acceptance ID proven by a receipt, a recorded full-journey demo, a preview deployment, and a final cost report. Production deploy only with your approval.

Requirements are **frozen after approval**: changing one re-runs steps 3–5 for the affected slices and asks again.

### 3.2 Brownfield (`/keel:adopt`)
Detect languages and build systems → **actually run** the build and tests (record what passes today) → repo map (tree-sitter; SCIP/LST index if it builds, grep fallback) → generate a short map file, verified by running every command it names → pin current behaviour with characterization tests, validated by mutation → set the **ratchet baseline** (coverage, mutation score, lint, types, test count can only stay level or improve) → only then accept changes.

### 3.3 Migrations (`/keel:migrate`) and bugfixes (`/keel:fix`)
- Migration: inventory → deterministic recipes/codemods first → LLM handles the long tail in a retry loop on build/test errors → differential check (old vs new behaviour) → sharded PRs.
- Bugfix: a three-part spec (current / expected / unchanged behaviour) → failing reproduction test first → fix → the "unchanged" part is checked by the pinned suite.

### 3.4 The slice loop
```
plan slice (cost estimate) → RED: failing test, locked + hashed
  → GREEN: builder implements
  → gates: build · lint · types · tests · ratchets · tamper check · security scan
  → judge (no edit tools; optional Codex/Ollama second judge)
  → E2E behaviour proof (browser / API / CLI)
  → receipts written → PR with evidence + cost section
  → CI re-runs claimed checks → merge (per your approval setting)
  → handoff note → next slice in a fresh subagent
```

---

## 4. Verification and evidence

- **Locked tests.** Acceptance tests are hashed at RED; a PreToolUse hook blocks edits to them, to the ledger, and to Keel's own config, hooks and policy. Changes to those need your approval.
- **Tamper detection.** Diff scan for special-casing test inputs, skipped/deleted tests, weakened assertions, mocked-away subjects.
- **Ratchets** on brownfield repos (§3.2).
- **Security gate.** SAST, dependency audit, secret scan, plus an Opus security-review subagent for auth, input handling and data access.
- **Judge.** Separate subagent, read-only tools, sees the diff and the spec, not the builder's reasoning. Optional cross-family second judge (Codex/Ollama) on risky slices.
- **Receipts.** `keel run -- <cmd>` records command, exit code, commit, environment hash and output hash; CI re-runs and must match. The ledger's PASS can only be set from a receipt. The false-claim rate is tracked.
- **Replay.** Every slice's tool calls are logged as events so a run can be inspected or resumed.

---

## 5. Safety and policy

- One policy file (`.keel/policy.yaml`) enforced by hooks for files, shell commands, network hosts, git operations and MCP tools; fail closed.
- **Rule of Two per task**: a task that reads untrusted text (issues, web pages, third-party repos) never also holds secrets plus write or send rights.
- Claude Code permission deny rules + hooks stop the agent editing `.claude/`, `.keel/policy.yaml`, hooks and CI files.
- Dependency gate: package must exist, have age and download history, and be pinned in the lockfile; MCP tool definitions pinned by hash.
- Agent work only on agent branches; no self-approval; dev/preview/prod separation; production deploy needs you.

---

## 6. Cost system (full)

### 6.1 What gets measured
Every Keel event is tagged with **slice, acceptance ID, role, model, effort**, and records: input tokens, output tokens, cache-read and cache-write tokens, tool calls, wall time, and the session's plan-usage readings where Claude Code exposes them. Stored in `.keel/cost/ledger.jsonl` (append-only).

Derived metrics:
- **Cost per proven acceptance ID** — the headline number.
- Cost per slice, per role, per model; cache hit rate; tokens per changed line; retries per slice; escalations and whether they paid off.
- Plan-window burn: % of your 5-hour and weekly limits used, and burn rate.
- For API-billed tools (Codex by API key, Ollama Cloud paid): actual money.

Claude Code's own `total_cost_usd` is an estimate; Keel labels it as such and, on a subscription, reports **plan usage** rather than pretending it is a bill.

### 6.2 Model ladder (who does what)

| Tier | Model | Jobs |
|---|---|---|
| **0 — no model** | Scripts, hooks, background monitors | GitHub/CI polling, waiting on checks, file watching, formatting, lint, tests, receipts, git chores, scaffolding, codemods, cost metering, alerts |
| **1 — Haiku** | scout, log-reader | Code search, reading files, summarising logs and test failures, triage, changelogs, PR descriptions |
| **2 — Sonnet** | builder, test-writer | Normal slices, tests, routine fixes, refactors |
| **3 — Opus** (high effort) | planner, architect, judge, security-reviewer | PRD → spec, architecture, hard debugging, final judging, security review |

Set per subagent/skill in its frontmatter (`model`, `effort`), and adjustable in `.keel/config.yaml`.

### 6.3 Escalation and de-escalation
Start at the cheapest tier that fits. **Escalate one tier only on a signal:**
- the same gate fails twice in a row
- the judge rejects the work
- the slice touches a risky area (auth, payments, data migration, security, concurrency)
- the planner marks the slice complex (many files, unclear requirements)
- a no-progress detector fires (§6.7)

**De-escalate** once the blocking problem is solved. Every escalation is logged with its reason and later scored: did it fix the problem, and at what cost.

### 6.4 Token-saving techniques
1. **Small always-on context**: short map file; skills, MCP schemas and docs load only on demand.
2. **Fresh subagent per slice** returning a short summary; the coordinator never holds raw files or logs.
3. **Output trimming hook**: test/build output reduced to failures, first relevant lines and counts before the model sees it.
4. **Bounded file views** and targeted reads instead of whole files.
5. **Deterministic work stays deterministic** (tier 0).
6. **Cache-friendly sessions**: stable instructions and tool set; no mid-session edits to the map file or tool list.
7. **Handoff instead of compaction**: write a handoff note and start fresh rather than compacting a long conversation.
8. **One builder** by default; parallelism only for independent, oracle-checked work.
9. **Reuse before regenerate**: repo map and search results cached per commit; unchanged slices are not re-verified by a model.
10. **Diff-only judging**: the judge sees the diff plus the relevant spec lines, not the whole repo.

### 6.5 Cost indicators (always visible)

- **Status line** (always on screen), e.g.
  `Keel S3/9 · A07 ✓ A08 … · slice 41k/80k tok · Sonnet · cache 78% · 5h window 46% ↑ · week 22%`
  Colour turns amber at 75% of a budget, red at 90%.
- **`/keel:cost`**: breakdown for the session, slice, product to date, by role and model; top three cost drivers; savings from caching and tier 0.
- **Per-slice cost section in every PR**: tokens, model mix, escalations, cost per acceptance ID, comparison with estimate.
- **`/keel:status`**: progress + spend together (acceptance IDs proven, slices left, estimated remaining cost).
- **Cost report file** `.keel/cost/report.md`, regenerated after each slice; optional HTML dashboard.

### 6.6 Budgets and forecasting
- **Estimate before spending**: at architecture approval and before each slice, Keel predicts tokens and plan-window usage from the slice's size and from history of similar slices; shown with a range.
- **Budgets** at three levels — per slice, per product, per day — set in `.keel/config.yaml` or with `/keel:budget`.
- At 100% of a slice budget Keel **stops and asks** (continue, escalate, re-plan the slice, or park it); it never silently keeps spending.
- **Plan-window awareness**: when the 5-hour window is nearly used, Keel finishes the current step, writes a handoff, and schedules the resume for after the reset.

### 6.7 Notifications and anomaly alerts

| Event | Default channel |
|---|---|
| Slice budget at 50% / 75% / 90% | Status line colour; message in session at 75% and 90% |
| Slice budget hit (paused, needs you) | Session message + push notification |
| Plan window at 80% / 95% | Session message + push notification |
| Spend forecast exceeds product budget | Session message at the start of the slice |
| **Runaway detection**: same tool call repeated, tokens rising with no gate progress, a loop of failed edits | Immediate pause + push notification |
| Slice finished, PR opened, product done | Push notification with cost summary |
| Daily digest (optional) | Spend, progress, top cost drivers |

Channels: in-session messages, Claude Code's notification hooks (desktop/terminal), push to phone via the Claude app, and optionally a GitHub issue comment on the slice's issue. All thresholds configurable; alerts are generated by hooks and scripts (tier 0), costing no model tokens.

### 6.8 Cost guardrails that protect quality
- Quality gates never get skipped to save tokens; if a cheaper path lowers the pass rate in measurement, it is switched off.
- Escalation is never blocked by budget silently: Keel asks.

---

## 7. Memory and context

- `.keel/` on disk is the memory: spec, graph, ledger (agent may only flip status through `ledger.*` with a receipt), progress log, handoff notes, decisions, cost ledger.
- Every session starts with a smoke test (build + quick tests) and reads the latest handoff.
- Lessons: every judge rejection and CI failure gets a one-line cause; recurring causes become new checks, not longer prompts.

---

## 8. Configuration

`.keel/config.yaml` covers: approval points; model per role; escalation signals; budgets and alert thresholds; notification channels; second-judge settings (Codex/Ollama on or off, which slices); policy profile; stacks/adapters.

---

## 9. Measurement suite (built first)

- A private task set: small greenfield products from prompts, PRD-driven products, brownfield changes on pinned open-source repos, migrations, plus **impossible and bait tasks** that a cheating agent would "pass".
- Reports pass@k, pass^k (all k runs succeed), false-claim rate, **cost per proven acceptance ID**, wall time.
- Ablations: each Keel component and each routing rule can be switched off and compared (e.g., Sonnet+escalation vs always-Opus; trimming on vs off; judge on vs off).
- Post-merge outcomes on real use: reverts and bugs found within N days.

---

## 10. Milestones (each ends in a working demo and a measured result)

| M | Deliverable | Demo / proof |
|---|---|---|
| **M0** | Plugin skeleton, `.keel/` layout, **cost meter + status line**, measurement suite with a plain-Claude-Code baseline | Status line shows live tokens and plan usage; baseline numbers recorded |
| **M1** | Hooks + policy: locked files, protected guardrails, no push without receipt; **tier-0 jobs** (polling, trimming) | Attack tasks blocked; trimming measured as token saving |
| **M2** | Verification stack, judge subagent, tamper checks, **model ladder + escalation** | False-pass rate down on impossible tasks; cost per acceptance ID vs baseline |
| **M3** | Receipts + CI re-check + replay | Any PASS re-verified independently |
| **M4** | **Budgets, forecasting, alerts and notifications, `/keel:cost`, PR cost sections** | Budget pause and runaway detection triggered on purpose in tests |
| **M5** | `/keel:new`: PRD or prompt → full product (intake, lint, spec, architecture, graph, slice loop) | One-line prompt → working app on a preview deploy, with a full cost report |
| **M6** | **Codex adapter and Pi/Ollama adapter** + cross-family judges via MCP | The same prompt → product run on all three hosts, checked by the same gates; per-host cost and pass rates published |
| **M7** | `/keel:adopt`, `/keel:migrate`, `/keel:fix` | Safe changes and one real framework migration on pinned repos |
| **M8** | Long autonomous runs (loop, scheduled resume after plan reset) + tuning of routing and thresholds from measurement | Multi-hour build that pauses and resumes across plan windows; published routing table |

---

## 11. Risks and unknowns

- **Plan limits**: a subscription caps how much Keel can build per 5-hour window; Max plans help. Keel pauses and resumes rather than switching to paid API.
- **Usage visibility**: how much plan-usage data Claude Code exposes to the status line and hooks must be confirmed in M0; where absent, Keel shows its own token counts, labelled as estimates.
- **Same-model judging**: Claude judging Claude shares blind spots; the cross-family judge (M6) and deterministic gates mitigate.
- **Escalation thresholds** have little published evidence for coding; they start as defaults and are tuned in M8.
- **Hooks are the enforcement point**: CI re-verification stays the final word in case a hook is bypassed.
- Several research numbers came via search snippets and should be re-checked against primary sources.

---

## 12. Open decisions

1. Repository: a new private repo for the plugin, and its name.
2. Language: TypeScript for the MCP server, CLI and hooks (recommended).
3. Claude plan: Pro or Max (sets default budgets and how much Opus is used).
4. Approval points: spec + architecture only (recommended), or also each slice before merge.
5. Notification channels: in-session + push (recommended), and whether to add GitHub comments or a daily digest.
