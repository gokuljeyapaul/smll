# Interactive / local AI coding-agent harnesses — architecture & distinctive features (as of Dec 2026)

Method note: 17 tool calls. WebFetch was blocked by the sandbox network allowlist for openai.com, infoq.com, tessl.io (only code.claude.com fetched in full), so most findings come from search-result snippets of the cited pages. Where a source is third-party or secondary this is flagged. Items marked (older) date from 2023–2025.

## Q1. What is each harness's distinctive architectural idea?

### Takeaway
Every major harness now runs the same basic loop: model → tool calls → results appended → repeat until a final assistant message. They differ in where they put **context control** (Aider's repo map, Augment's semantic index, Amp's handoff instead of compaction, Claude Code's progressive-disclosure skills and isolated subagents), **safety** (Codex's OS-level sandbox kept separate from approval policy), **process structure** (Kiro's spec → design → tasks, plan/act modes, Aider's architect/editor split) and **topology** (OpenCode's client/server, Claude Code's subagents and dynamic workflows, Roo's orchestrator, worktree-parallel panes).

### Cited Findings

**Claude Code (Anthropic)**
- The official docs describe extensions layered onto the agent loop: CLAUDE.md (persistent context every session), output styles, Skills (reusable knowledge/workflows; invoked by `/name` or auto-loaded when relevant), code intelligence via LSP, MCP, subagents ("run their own loops in isolated context, returning summaries"), **dynamic workflows** ("run many subagents from a script Claude writes, returning one result"), cross-session messaging, hooks, and plugins/marketplaces — [Claude Code docs: Extend Claude Code](https://code.claude.com/docs/en/features-overview.md)
- Hooks can run "your script, HTTP request, MCP tool call, prompt, or subagent" at lifecycle events (e.g. `PreToolUse`, `PostToolUse`, `SessionStart`, permission requests, compaction). The docs' design principle: "An instruction like 'never edit .env' in CLAUDE.md or a skill is a request, not a guarantee. A PreToolUse hook that blocks the edit is enforcement." — [same](https://code.claude.com/docs/en/features-overview.md)
- Context-cost model: CLAUDE.md loads in full every request ("keep CLAUDE.md under 200 lines"); skills load only name+description until used; MCP loads tool names only, with "full JSON schemas deferred" (tool search on by default); subagents get a fresh isolated context; hooks cost zero context unless they return output. `.claude/rules/` files can be path-scoped and load only when matching files are touched — [same](https://code.claude.com/docs/en/features-overview.md)
- Subagents load their own system prompt, preloaded skills, CLAUDE.md and git status (the built-in Explore and Plan agents start without them). A "fork" subagent instead inherits the parent conversation. Named subagents can message each other. Skills can run in a forked context (`context: fork`) — [same](https://code.claude.com/docs/en/features-overview.md)
- Plugins bundle skills, hooks, subagents and MCP servers into one installable, namespaced unit (`/plugin:skill`), distributed via marketplaces. Precedence: managed (org) > personal/project, and the rules differ per feature type — [same](https://code.claude.com/docs/en/features-overview.md)
- A third-party source says the hook system gained PreCompact/PostCompact events in March 2026. The official overview confirms hooks fire on compaction but not the exact event names or date — [Substack, secondary](https://theneildave.substack.com/p/5-claude-code-features-shipped-in)

**OpenAI Codex CLI**
- OpenAI published "Unrolling the Codex agent loop" (Michael Bolin, ~Jan 2026). The Codex "harness" provides the core loop shared by all Codex surfaces. The CLI calls the Responses API, and each turn ends with an assistant message signalling termination. Sandbox instructions are injected as a developer message and apply only to the built-in shell tool; MCP-provided tools are **not** sandboxed — [OpenAI](https://openai.com/index/unrolling-the-codex-agent-loop); [InfoQ summary](https://www.infoq.com/news/2026/02/codex-agent-loop)
- Sandboxing and approvals are deliberately separate controls: "The sandbox defines technical boundaries. The approval policy decides when Codex must stop and ask before crossing them." Modes are read-only, workspace-write and full access. The common setup is `--sandbox workspace-write --ask-for-approval on-request`, and `/permissions` switches mid-session — [OpenAI Codex docs: sandboxing](https://developers.openai.com/codex/concepts/sandboxing); [approvals & security](https://developers.openai.com/codex/agent-approvals-security)
- OS enforcement: macOS uses Seatbelt (`sandbox-exec -p <profile>`); Linux uses Landlock + seccomp by default per official docs. A third-party page describes a Bubblewrap path behind a feature flag (conflict noted). Network is off by default in workspace-write. `.codex/` and `.agents/` stay read-only even inside writable roots (prevents self-modification of config). `codex sandbox macos|linux` lets you test commands under the sandbox — [OpenAI docs](https://developers.openai.com/codex/concepts/sandboxing.md); [Mintlify mirror, secondary](https://www.mintlify.com/openai/codex/architecture/sandboxing)

**Gemini CLI (Google)**
- Open source; context is hierarchical GEMINI.md (global → project → subdirectory, more specific wins, `@file.md` imports, `/memory show` displays merged context) — [Phil Schmid cheatsheet](https://www.philschmid.de/gemini-cli-cheatsheet); [README](https://cdn.jsdelivr.net/gh/google-gemini/gemini-cli@main/README.md)
- **Checkpointing**: snapshots project state before file-modifying tools run, with restore. The README cites a 1M-token context (Gemini 3; earlier Gemini 2.5 Pro) — [README](https://cdn.jsdelivr.net/gh/google-gemini/gemini-cli@main/README.md)
- **Extensions** package MCP servers + context files (GEMINI.md) + custom commands into an installable unit (Gemini's analogue of plugins) — [Google blog](https://blog.google/technology/developers/gemini-cli-extensions/)
- "ReAct loop" framing appears only in a DEV article; not confirmed officially — [DEV, secondary](https://dev.to/tech_croc_f32fbb6ea8ed4/beyond-the-chatbox-the-hidden-intelligence-of-gemini-cli-if0)

**Cursor**
- Subagents defined in `.cursor/agents/` (project; works in editor, CLI and Cloud Agents) or `~/.cursor/agents/` (user; editor/self-hosted only) — [Cursor docs](https://cursor.com/docs/subagents)
- Cursor 2.5 made subagents **asynchronous** (parent keeps working) and **recursive** (subagents can spawn subagents) — [Cursor forum announcement](https://forum.cursor.com/t/cursor-2-5-async-subagents/152125)
- Plan mode (`/plan`, `--mode=plan`) asks clarifying questions. Cursor 2.0 allowed planning with one model and building with another — [Cursor changelog](https://cursor.com/en/changelog); [2.0 changelog](https://cursor.com/changelog/2-0)
- Builder-acknowledged failure modes: Composer 2 "can sometimes ignore plan mode and start editing files" (staff reply). Rules and subagent calls misbehave when the model is "Auto"/Composer 1 — [forum](https://forum.cursor.com/t/composer-2-feedback/155663/4.md); [forum bug](https://forum.cursor.com/t/cursor-rules-and-sub-agent-calls-do-not-work-when-agent-model-is-set-to-auto-or-composer-1/151134)
- Background/Cloud agents are asynchronous and cloud-hosted, billed on metered usage — [DeployHQ guide, secondary](https://www.deployhq.com/guides/cursor)

**Amp (Sourcegraph spin-off)**
- **Oracle**: a read-only subagent backed by a stronger reasoning model (originally o3, later GPT-5.x per secondary sources) in its own context window, used for deep analysis "without consuming your main thread's tokens" — [ampcode.com/news/oracle](https://ampcode.com/news/oracle); [hamel.dev notes](https://hamel.dev/notes/coding-agents/amp.html)
- **Handoff replaced compaction** (Nov 2025, older): instead of summarising in place, Amp creates a new linked thread with curated context and an explicit goal the user can review — [Tessl](https://tessl.io/blog/amp-retires-compaction-for-a-cleaner-handoff-in-the-coding-agent-context-race)
- **Thread Map** visualises threads linked by references, continuations and handoffs as a graph — [Tessl](https://tessl.io/blog/amp-launches-thread-map-to-help-navigate-ai-coding-agent-work/)

**Aider** (older but influential)
- **Repo map**: a tree-sitter-based map of symbols across the repo (replaced the earlier ctags map). It gives the model a compact view of the whole codebase within a token budget — [aider.chat repomap](https://aider.chat/docs/repomap.html); [2023 post](https://aider.chat/2023/10/22/repomap.html). A PageRank-ranked graph cached in SQLite is described only by a secondary source — [DEV](https://dev.to/masihmoafi/how-aider-works-under-the-hood-3ik7)
- **Architect/editor split** (Sep 2024): "An Architect model describes how to solve the coding problem, and an Editor model translates that into file edits". o1-preview architect + DeepSeek/o1-mini editor scored SOTA 85% on Aider's edit benchmark at the time — [aider.chat](https://aider.chat/2024/09/26/architect.html)
- Git-native: auto-commits each edit (widely documented) — [Aider review 2026, secondary](https://dev.to/jovan_chan_9500711396d4e6/aider-review-2026-the-terminal-ai-coding-agent-that-actually-commits-tested-2jdn)

**Cline / Roo Code / Kilo Code**
- Cline: binary **Plan/Act** toggle. Plan gathers information without modifying files; Act executes with per-step human approval. **Memory Bank** is a documented convention (structured markdown files the agent reads at task start), not core code — [Cline docs](https://docs.cline.bot/features/memory-bank.md)
- Roo Code: custom **modes** (Code, Architect, Ask, Debug, user-defined with tool-group restrictions) plus **Orchestrator ("Boomerang")** mode, which decomposes tasks and delegates to specialised modes as subtasks whose results return to the parent — [Roo docs](https://docs.roocode.com/basic-usage/using-modes)
- Kilo Code (fork) added Orchestrator, Memory Bank, JetBrains and a CLI — [Morph comparison, secondary](https://www.morphllm.com/comparisons/kilo-code-vs-cline)

**Goose (Block, now under AAIF)**
- MCP-native: all extensions are MCP servers (stdio or Streamable HTTP) — [Goose docs](https://block.github.io/goose/docs/guides/recipes)
- **Recipes**: YAML packaging "instructions, extensions, parameters, and prompts" into shareable configs. Sub-recipes compose them. A recipe's explicit extension list restricts available tools — [recipe reference](https://block.github.io/goose/docs/guides/recipes/recipe-reference)
- Subagents inherit the parent's extensions by default (can be restricted) and cannot add new extensions — [Goose subagents guide](https://block.github.io/goose/pr-preview/pr-5490/docs/guides/subagents); [Block blog](https://dev.to/blockopensource/how-to-choose-between-subagents-and-subrecipes-in-goose-553h)

**OpenCode (sst/anomaly)**
- **Client/server split**: the server holds all state, LLM communication and tool execution. Clients (TUI, desktop, web, VS Code) connect over HTTP REST + SSE, and `opencode serve` runs headless — [Mintlify architecture, secondary](https://www.mintlify.com/opencode-ai/opencode/core-concepts/architecture); [review](https://www.heyuan110.com/posts/ai/2026-03-13-opencode-ai-coding-agent-review)
- Built-in LSP clients (one per language, JSON-RPC over stdio) feed diagnostics to the agent. Built-in agents are build, plan, explore, general, compaction and title (compaction is itself an agent). Tab switches primary agents; subagents are called via a task tool. Config lives in `opencode.json` — [same, secondary](https://www.heyuan110.com/posts/ai/2026-03-13-opencode-ai-coding-agent-review)

**Kiro (AWS)**
- **Spec-driven**: a feature becomes `requirements.md` (user stories + acceptance criteria) → `design.md` (generated from codebase analysis + approved requirements) → `tasks.md` (discrete tracked tasks), with human review gates between stages — [Kiro blog](https://kiro.dev/blog/introducing-kiro/); [AWS Builder](https://builder.aws.com/content/3DbBI7LQgNIcs6UUj7IPPvqFHOp/aws-kiro-the-agentic-ide-that-makes-specs-the-unit-of-work)
- **Steering** files hold persistent conventions. **Agent hooks** (`.kiro/hooks/`) are triggered by IDE events such as file save/create (e.g. run tests, update docs) — [DEV walkthrough, secondary](https://dev.to/alizgheib/kiro-from-steering-docs-to-specs-to-hooks-an-agentic-ide-walkthrough-3nbf)

**Augment Code**
- **Context Engine**: a hosted semantic index that "maps your code, understanding relationships between hundreds of thousands of files". Since 6 Feb 2026 it ships as an MCP server usable by Cursor, Claude Code, Zed, Roo, etc. (local via Auggie CLI or hosted for cross-repo) — [Augment](https://www.augmentcode.com/context-engine); [changelog](https://www.augmentcode.com/changelog/context-engine-mcp-in-ga); [SiliconANGLE](https://siliconangle.com/?p=730231)
- Claimed 30–80% quality improvement for other agents on Augment's own test (300 Elasticsearch PRs, 900 attempts). This is a vendor benchmark — [Augment blog](https://augmentcode.com/blog/context-engine-mcp-now-live)

**Windsurf (now Cognition)**
- Cascade agent harness. Cognition trained **SWE-1.5** with end-to-end RL "on real task environments using our custom Cascade agent harness", served on Cerebras at up to 950 tok/s. It is used in a **Fast Context subagent** (SWE-grep) for rapid parallel retrieval — [Cognition](https://cognition.ai/blog/swe-1-5)
- Wave 13 added git worktrees and side-by-side Cascade panes for parallel agents — [Windsurf Wave 13](https://devin.ai/blog/windsurf-wave-13). Workflows are stored in `.windsurf/workflows` — [changelog](https://windsurf.com/changelog/jetbrains)

### Inferences
- Distinctive ideas worth combining in a new harness: Codex's **OS sandbox kept separate from approval policy**, Claude Code's **progressive disclosure** (descriptions, then bodies; tool names, then schemas) plus **hooks as enforcement**, Amp's **handoff-not-compaction** and **oracle** second-opinion subagent, Aider's **repo map** and **architect/editor** split, Kiro's **spec artifacts as the unit of work**, OpenCode's **headless server + many clients**, Goose's **declarative recipes**, Augment's **semantic index exposed over MCP**, Windsurf's **fast RL-trained retrieval subagent**, and Claude Code's **script-orchestrated subagent fan-out with verification**.
- Harness–model co-design is now explicit (Cognition RL-trains in Cascade; Cursor's Composer; Codex harness + OpenAI models), so a model-agnostic harness gives up some tuning advantage.

### Gaps
- Could not fetch full text of the Codex loop post (prompt caching, `/responses/compact` details, token numbers) — openai.com blocked.
- No primary 2026 detail found on Windsurf "Memories", Cursor rules file formats (.mdc) or Cursor's Composer model internals.
- Amp's current product state (post-2025) was not verified beyond secondary sources.

## Q2. Which features are converging into a de-facto standard?

### Takeaway
By late 2026 the de-facto stack is **AGENTS.md** (instructions), **MCP** (tools/data), **Agent Skills / SKILL.md** (on-demand procedural knowledge), all governed by the Linux Foundation's Agentic AI Foundation. Subagents, hooks, plan mode and plugin bundles are universal *patterns* but not yet formal standards.

### Cited Findings
- The Agentic AI Foundation (AAIF) was formed under the Linux Foundation on 9 Dec 2025, co-founded by OpenAI, Anthropic and Block, with support from Google, Microsoft, AWS, Bloomberg and Cloudflare. Founding projects: MCP (Anthropic), AGENTS.md (OpenAI) and goose (Block) — [Linux Foundation](https://www.linuxfoundation.org/press/linux-foundation-announces-the-formation-of-the-agentic-ai-foundation); [OpenAI](https://openai.com/blog/agentic-ai-foundation)
- AGENTS.md (released by OpenAI Aug 2025) had been adopted by 60,000+ open-source projects and frameworks, including Amp, Codex, Cursor, Devin, Gemini CLI, GitHub Copilot and VS Code — [Linux Foundation](https://www.linuxfoundation.org/press/linux-foundation-announces-the-formation-of-the-agentic-ai-foundation)
- Anthropic donated **Agent Skills** (spec at agentskills.io) to the AAIF. Codex, Cursor, Gemini CLI, VS Code/Copilot and others implement the same SKILL.md format — [Anthropic](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation); [Simon Willison, Dec 2025](https://simonwillison.net/2025/Dec/19/agent-skills); [Daniel Vaughan, May 2026](https://codex.danielvaughan.com/2026/05/05/agent-skills-open-standard-portable-skills-codex-cli-cross-agent/)
- Adopter counts conflict: "16+" (Mar 2026), "26+", ">70 platforms" — [DEV](https://dev.to/serenitiesai/ai-agent-skills-guide-2026-build-skills-for-16-ai-tools-1jea); [Anthropic](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation)
- TheNextWeb reports OpenAI "and four rivals" agreeing on an agent-plugins open standard built on skills + MCP (details not verified) — [TNW](https://thenextweb.com/news/openai-agent-plugins-open-standard-skills-mcp)
- Pattern convergence (each with its own format):
  - Plugin/extension bundles: Claude Code plugins, Gemini extensions, Goose recipes — [CC](https://code.claude.com/docs/en/features-overview.md); [Gemini](https://blog.google/technology/developers/gemini-cli-extensions/); [Goose](https://block.github.io/goose/docs/guides/recipes)
  - Subagents: Claude Code, Cursor, OpenCode, Goose, Amp, Roo — sources above
  - Plan mode: Claude Code, Cursor, Cline, OpenCode — sources above
  - Event hooks: Claude Code, Kiro — sources above
  - Worktree parallelism: Windsurf, Cursor — sources above
  - Hierarchical instruction files: CLAUDE.md, GEMINI.md, AGENTS.md, steering — sources above

### Inferences
- A new harness should natively read AGENTS.md (and probably CLAUDE.md/GEMINI.md as aliases), load SKILL.md skills with progressive disclosure, and be an MCP client (and ideally an MCP server). Hooks/subagent/plugin formats are still vendor-specific, so a harness must pick or adapt one.

### Gaps
- No formal cross-vendor spec found for hooks or subagent definitions as of Dec 2026.
- The TNW "agent plugins standard" claim was not verified against primary sources.

## Q3. What do builders publicly say worked or didn't?

### Takeaway
The most-repeated lessons are: (1) compaction alone is insufficient for long tasks, and structured handoff artifacts plus fresh contexts work better (Anthropic, Amp); (2) prompt-level rules are not guarantees, so enforcement must be deterministic (hooks, sandboxes); (3) context should be loaded lazily; (4) splitting reasoning from editing, or generation from evaluation, improves results.

### Cited Findings
- Anthropic (effective harnesses for long-running agents): with only a high-level prompt, Opus 4.5 in a multi-context loop ran out of context mid-implementation, "leaving the next session to start with a feature half-implemented and undocumented". The fix was an initializer agent plus a `claude-progress.txt` progress file and git history, so every new session can quickly recover state — [Anthropic Engineering](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents)
- Anthropic (harness design for long-running apps): compaction "doesn't give the agent a clean slate", so "context anxiety" persists. Sonnet 4.5 showed it strongly enough that "context resets became essential". Later designs use a three-agent harness (planner / generator / separate evaluator) with handoff artifacts — [Anthropic Engineering](https://anthropic.com/engineering/harness-design-long-running-apps); [InfoQ Apr 2026](https://www.infoq.com/news/2026/04/anthropic-three-agent-harness-ai)
- Amp retired compaction in favour of handoff to new threads (same rationale: a clean, goal-directed context) — [Tessl](https://tessl.io/blog/amp-retires-compaction-for-a-cleaner-handoff-in-the-coding-agent-context-race)
- Claude Code docs: "Put guardrails in hooks". Too many extensions add noise ("skills may not trigger correctly, or Claude may lose track of your conventions"). Vague or overlapping skill descriptions cause wrong or missed skill loads — [Claude Code docs](https://code.claude.com/docs/en/features-overview.md)
- Codex: MCP tools sit outside the shell sandbox, a known gap in sandbox coverage — [OpenAI](https://openai.com/index/unrolling-the-codex-agent-loop)
- Cursor: model-dependent harness failures (plan mode ignored by Composer 2; rules/subagents broken with Auto) — [Cursor forum](https://forum.cursor.com/t/composer-2-feedback/155663/4.md)
- Aider: the architect/editor split set SOTA (85%) in 2024 — [aider.chat](https://aider.chat/2024/09/26/architect.html) (older)
- Plugins can carry executable code (hooks, skill scripts), which makes them a supply-chain risk — [Substack, secondary](https://boringbot.substack.com/p/claude-code-skills-subagents-hooks)

### Inferences
- Design for **context resets with durable state on disk** (progress file, spec/tasks files, git) rather than relying on ever-longer windows. Give every capability a lazy-load path. Put invariants in code, not prompts. Use a separate verifier/evaluator agent.

### Gaps
- Few quantitative postmortems with numbers (e.g. success rates with vs. without handoff) were retrievable.

## Q4. Concrete numbers

### Takeaway
Hard numbers are sparse and mostly vendor-reported.

### Cited Findings
- AGENTS.md: 60k+ adopting projects (Dec 2025) — [Linux Foundation](https://www.linuxfoundation.org/press/linux-foundation-announces-the-formation-of-the-agentic-ai-foundation)
- Gemini CLI: 1M-token context — [README](https://cdn.jsdelivr.net/gh/google-gemini/gemini-cli@main/README.md)
- SWE-1.5: up to 950 tok/s on Cerebras — [Cognition](https://cognition.ai/blog/swe-1-5)
- Aider architect mode: 85% on the Aider edit benchmark (2024) — [aider.chat](https://aider.chat/2024/09/26/architect.html)
- Augment Context Engine MCP: +30–80% quality (vendor test, 300 PRs / 900 attempts) — [Augment](https://augmentcode.com/blog/context-engine-mcp-now-live). Auggie 51.8% on SWE-bench Pro vs ~34.8% for Claude Code, per a third party; unverified — [Morph](https://www.morphllm.com/comparisons/augment-code-vs-claude-code)
- Claude Code guidance: CLAUDE.md under 200 lines — [docs](https://code.claude.com/docs/en/features-overview.md)
- Goose: 70+ documented extensions — [goose-docs.ai](https://goose-docs.ai/)

### Inferences
- Benchmarks are mostly harness+model combinations reported by vendors, so treat them as unreliable for comparing harness design alone.

### Gaps
- No verified adoption or user numbers for Claude Code, Codex CLI, Cursor, Gemini CLI or OpenCode were retrieved in this pass. No Terminal-Bench / SWE-bench comparisons across harnesses with a fixed model were found.
