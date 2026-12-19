# Methodologies and frameworks for structuring AI-agent software development (as of Dec 2026)

Scope: the workflow and methodology layer above the agent loop. It covers how work is specified, decomposed, sequenced, kept in context across sessions, and verified. Research date: 2026-12-19.

**Access notes:** martinfowler.com, kiro.dev, ghuntley.com and drops.dagstuhl.de could not be reached from this session (DNS blocked by the session network policy). Claims about those sources come from search-result snippets and secondary coverage, and are flagged where it matters. Three Anthropic posts are marked **[from prior knowledge, not re-fetched]**: "Building effective agents", "Effective context engineering", and the multi-agent research system post. Their URLs and dates are confirmed by the Anthropic engineering index, but their figures were not re-read in this session.

## 1. Spec-driven development (SDD): Spec Kit, Kiro, BMAD, Tessl, Agent OS, and critiques

### Takeaway
SDD is now the dominant packaged methodology (Spec Kit has about 156k stars, BMAD about 57k). By late 2026 every major framework has moved away from rigid mandatory phases toward scale-adaptive, opt-in tracks, partly in response to the "waterfall / too much markdown" critique. No vendor has published outcome evidence. The one independent empirical study found (ESEM 2026) reports a null result for spec artifacts reducing defects.

### Cited Findings

**Taxonomy**
- Birgitta Böckeler (Thoughtworks, on martinfowler.com) defines three levels of SDD: *spec-first*, *spec-anchored* (the spec is kept and evolved with the code), and *spec-as-source* (only the spec is edited by humans; code is generated). She tested Kiro, spec-kit and Tessl in September 2025 and warned that the tools were evolving fast. — [martinfowler.com, Understanding SDD](https://www.martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html) (via search snippets; page blocked); [InfoWorld](https://infoworld.com/article/4171332/four-cutting-edge-tools-for-spec-driven-development.html)
- Böckeler called Kiro "the simplest (or most lightweight)" of the three. InfoWorld's Martin Heller says he is "not at all sure that any current tool implements spec-as-source." — [InfoWorld](https://infoworld.com/article/4171332/four-cutting-edge-tools-for-spec-driven-development.html)
- Thoughtworks Technology Radar (Nov 2025) placed SDD in **Assess** and warned about overhead. — [Thoughtworks Radar: SDD](https://www.thoughtworks.com/radar/techniques/spec-driven-development)
- A widely repeated anecdote: about 2,577 lines of markdown to ship 689 lines of code. This comes from a secondary source and is unverified. — [LevelUp (secondary)](https://levelup.gitconnected.com/sdd-kent-beck-and-martin-fowler-why-spec-anchored-development-wins-a4c838d5be11)

**GitHub Spec Kit**
- The classic flow (2025) is `/constitution` → `/specify` → `/clarify` → `/plan` → `/tasks` → `/analyze` → `/implement`. It produces a constitution (immutable project principles) plus a per-feature spec.md, plan.md and tasks.md. The constitution is Spec Kit's distinctive artifact; the Radar notes "richer orchestration, configurable prompts and a 'constitution' defining immutable principles". The core flow is from my prior knowledge; the Radar description is cited. — [Thoughtworks Radar](https://www.thoughtworks.com/radar/techniques/spec-driven-development)
- As of the late-2026 README:
  - Commands are namespaced: `/speckit-constitution`, `/speckit-specify`, `/speckit-plan`, `/speckit-tasks`, `/speckit-implement`, plus a new `/speckit-converge`.
  - There are bundled extensions for bug fixing (`/speckit-bug-assess|fix|test`, with verdicts `verified/partial/failed`) and idea assessment (`/speckit-assess-intake…decide`, with decisions `go/needs-clarification/kill`).
  - It has *extensions* (commands, quality gates, hooks around commands), *presets* (templates, terminology, regulatory standards), workflows, overlays, bundles and catalogs.
  - Its philosophy is now "independent entry points, not mandatory phases" and "start with the smallest change that meets your needs."
  - Repo stats: 156.2k stars, 14k forks. — [github/spec-kit](https://github.com/github/spec-kit)

**Kiro (AWS)**
- Feature specs live in `requirements.md` (EARS notation: "WHEN … THE SYSTEM SHALL …"), `design.md` and `tasks.md`. — [Kiro docs: specs](https://kiro.dev/docs/specs/) (via search snippets)
- Kiro added newer spec types:
  - **Bugfix specs**: `bugfix.md` records current, expected and *unchanged* behaviour.
  - **Design-first** specs for building on existing apps. — [Kiro blog: new spec types](https://kiro.dev/blog/specs-bugfix-and-design-first/); [Kiro bugfix specs](https://kiro.dev/docs/specs/bugfix-specs/)
- **Correctness / property-based testing**: Kiro extracts properties from the EARS requirements and generates PBTs to check that the code matches the spec. The docs say this is "not formal verification", and that requirements depending on external services or non-determinism may need mocking or example-based tests. The feature is IDE-only. — [Kiro correctness docs](https://kiro.dev/docs/specs/correctness/); [Kiro blog: PBT](https://kiro.dev/blog/property-based-testing/)
- Kiro also uses *steering* files (persistent project context) and *hooks* (event-triggered agent actions). This is from prior knowledge and was not verified this session.

**BMAD Method**
- In 2025 versions (v4–v6), BMAD used agent personas (Analyst, PM, Architect, Scrum Master, Dev, QA) to produce a PRD and an architecture document. These were "sharded" into epics and hyper-detailed story files so the dev agent got self-contained context. This is from prior knowledge and is older material.
- **v7 (2026)** reorganised the method:
  - **Personas:** a "BMad Agent" Chief of Staff entry point; Mary clarifies; John, Sally and Winston plan and design; Sofia slices the work; Amelia builds and verifies.
  - **Tracks:** a **Fast Lane** for small changes and **Full Depth** for complex work ("scale to the work").
  - **Artifacts:** planning artifacts migrate into a **ticket tree**, where each level's ticket is its spec.
  - **Optional modules:** Test Architect (TEA), **BMad Loop** for unattended epic builds, Toolsmith and others.
  - **Philosophy:** "turn an idea … into working software without giving up the thinking." It targets the problem that assistants "convert unstated assumptions into code."
  - v6.12 is frozen; the repo has 57k stars. — [BMAD-METHOD GitHub](https://github.com/bmad-code-org/BMAD-METHOD)

**Tessl**
- Tessl takes the *spec-as-source* position: specs, not code, are the primary artifact, and agents generate code to match them. — [InfoWorld](https://infoworld.com/article/4171332/four-cutting-edge-tools-for-spec-driven-development.html)
- Tessl launched a Framework (closed beta) and a **Spec Registry** (open beta) with more than 10,000 usage specs for OSS libraries, aimed at reducing API hallucination and version mix-ups. The launch post is undated (likely 2025). — [Tessl blog](https://tessl.io/blog/tessl-launches-spec-driven-framework-and-registry/)
- The registry now hosts third-party "tiles". One example is a spec-as-source plugin layered on **OpenSpec** (propose/explore/apply/archive/sync) that enforces file ownership through a `targets` frontmatter field. Its own docs note that OpenSpec "doesn't verify anything by itself." — [Tessl registry: spec-as-source](https://tessl.io/registry/spec-driven-development/spec-as-source/3.1.1/files/rules/spec-as-source.md)

**Agent OS (Builder Methods, Brian Casel)**
- **v3 (Jan 2026)** dropped its own spec-writing and task-orchestration commands (write-spec, create-tasks, implement-tasks, orchestrate-tasks). It now defers to the host agent's **Plan Mode** and adds `/shape-spec`, which asks targeted questions grounded in standards and the product mission. The output is a spec folder with plan.md, shape.md, references.md and standards.md.
- The remaining core is standards work: discover, index and inject. — [agent-os GitHub](https://github.com/buildermethods/agent-os); [Agent OS review (third party)](https://codemyspec.com/blog/agent-os-review)

**Critiques and evidence**
- **ESEM 2026 (Dagstuhl LIPIcs vol. 394):** an independent study of whether specification artifacts in OSS pull requests reduce defects reports a **null result**. It notes that no vendor has published empirical evidence and that prior requirements-quality → defect links are "weak or context-dependent." Only the abstract was seen (via search), not the full methodology. — [ESEM 2026 paper PDF](https://drops.dagstuhl.de/storage/00lipics/lipics-vol394-esem2026/LIPIcs.ESEM.2026.84/LIPIcs.ESEM.2026.84.pdf)
- DZone argues that no major framework has an answer for spec/code drift beyond "discipline." — [DZone](https://dzone.com/articles/spec-driven-development)
- Scrum.org argues that heavy up-front specs recreate waterfall. The author notes that even when the spec was built exactly, outcomes weren't always what was hoped for. — [Scrum.org](https://www.scrum.org/resources/blog/spec-driven-development-isnt-waterfall-unless-youre-using-it-way); [dev.to: "keeps ending up there"](https://dev.to/pacheco/spec-driven-development-isnt-waterfall-but-it-keeps-ending-up-there-4eei)
- Adam Tornhill draws an "illusion of known scope" parallel to past big-design approaches. — [Tornhill](https://adamtornhill.substack.com/p/a-blast-from-the-past-sdd-and-the)
- HackerNoon argues that agents fail at the "seams" between spec, skill, workflow and proof, for example green checks that verify the wrong outcome. — [HackerNoon](https://hackernoon.com/spec-driven-development-has-a-blind-spot-the-seams)
- O'Reilly argues for the counterpoint: agents make it *cheaper* to reach a useful level of specificity. — [O'Reilly Radar](https://oreilly.com/radar/the-right-amount-of-spec-for-agentic-development)
- There is also an arXiv SDD survey/position paper (2602.00180). — [arXiv 2602.00180](https://arxiv.org/html/2602.00180)

### Inferences
- The field has converged on a pattern: a persistent "constitution/standards/steering" layer, a per-change spec, a plan, and a task breakdown, with ceremony scaled by change size (Fast Lane vs Full Depth, "smallest change", Agent OS deferring to plan mode).
- The differentiators in late 2026 are **verification hooks** attached to the spec (Kiro PBTs, Spec Kit bug verdicts, Spec Kit `converge`, OpenSpec ownership enforcement), not the documents themselves.
- Spec-anchored with executable checks is the defensible middle ground. Spec-as-source remains mostly aspirational.
- Bugfix work needs a different spec shape (current/expected/unchanged behaviour) from greenfield features. Both Kiro and Spec Kit added this separately, which suggests a harness should have distinct greenfield and brownfield/bugfix spec templates.

### Gaps
- The full text of Böckeler's article (critique specifics such as review burden or agents ignoring specs) could not be read because the host was blocked.
- The ESEM 2026 null-result methodology and sample size are not verified.
- There is no controlled study comparing SDD frameworks against each other or against plain plan-mode.
- I did not confirm whether Böckeler or Thoughtworks published a 2026 follow-up, or whether the Radar ring changed in 2026.

## 2. Anthropic guidance: long-running harnesses, context engineering, building effective agents, multi-agent, Claude Code practices

### Takeaway
Anthropic's guidance has matured into a concrete recipe:
- externalise state to files (feature list JSON, progress log, git, init.sh);
- do one feature per session;
- verify end-to-end as a user would;
- separate generator from evaluator;
- negotiate "sprint contracts".

Anthropic also says explicitly that each harness component encodes an assumption about model weakness and should be ablated one at a time as models improve.

### Cited Findings

**"Effective harnesses for long-running agents" (Justin Young, Nov 26, 2025)**
- **Problem:** agents start each session with no memory, like shift workers. Even Opus 4.5 in an SDK loop failed to build a production-quality claude.ai clone from a high-level prompt.
- **Two failure modes:** (1) trying to do too much at once, running out of context mid-feature and leaving it half-built and undocumented; (2) later sessions seeing progress and declaring the job done.
- **Initializer agent** (same system prompt and tools; only the first user prompt differs) creates:
  - `init.sh` to start the dev server;
  - `claude-progress.txt`;
  - an initial git commit;
  - a **feature list JSON** with more than 200 features, all `passes: false`, each with `category`, `description`, `steps` and `passes`.
- **Feature list rules:** coding agents may only flip `passes`. The prompt says "It is unacceptable to remove or edit tests…". JSON was chosen because the model is less likely to inappropriately overwrite it than Markdown.
- **Each coding session** reads progress and git log, runs `init.sh` plus a basic E2E smoke test *before* new work, implements **one feature**, commits with a descriptive message and updates progress. The goal is a "clean state" mergeable to main.
- **Verification:** Claude marked features done after only unit tests or `curl`. Prompting it to use browser automation (Puppeteer MCP) and to test "as a human user would" markedly improved results.
- **Known limit:** native browser alert modals are invisible to Puppeteer MCP, so features using them were buggier.
- **Open questions:** single agent vs specialised QA/cleanup agents; generalisation beyond web apps. — [Anthropic: Effective harnesses](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)

**"Harness design for long-running application development" (Prithvi Rajasekaran, Mar 24, 2026)**
- **Three agents:**
  - **Planner:** expands a 1–4 sentence prompt into a product spec, kept high-level "so spec errors don't cascade".
  - **Generator:** works in sprints, one feature at a time, using git.
  - **Evaluator:** uses Playwright to click through the app and check UI, API and DB state, with hard per-criterion thresholds.
- **Sprint contracts:** before each sprint the generator proposes what it will build and how success is verified. The evaluator reviews it and they iterate to agreement. Sprint 3 had 27 criteria. All communication is via files.
- **Self-evaluation leniency:** "Separating the agent doing the work from the agent judging it proves to be a strong lever." Also, out of the box "Claude is a poor QA agent": it finds issues and then talks itself into approving them. The QA prompt needed several rounds of log-reading and tuning.
- **Context anxiety:** Sonnet 4.5 wrapped up early near its perceived limit. Compaction kept the anxiety, so **context resets** with handoff artifacts were essential. With Opus 4.5 and later, a continuous session with SDK auto-compaction worked.
- **Costs:**
  - Retro game maker: solo run 20 min / $9 (broken); full harness 6 h / $200 (working).
  - DAW on Opus 4.6: 3 h 50 min / $124.70 over 3 build/QA rounds. QA cost about $3–4 per round and caught stubbed features.
- **Ablation when moving to Opus 4.6:**
  - sprints removed;
  - evaluator moved to a single end-of-run pass and made *conditional* ("worth the cost when the task sits beyond what the current model does reliably solo");
  - planner kept, because without it the generator under-scopes.
  - A radical all-at-once simplification failed. Removing one component at a time worked.
- **Principles:** "each [component] encodes an assumption about what the model can't do on its own"; "the space of interesting harness combinations doesn't shrink as models improve" — it moves. — [Anthropic: Harness design](https://www.anthropic.com/engineering/harness-design-long-running-apps); [InfoQ coverage](https://www.infoq.com/news/2026/04/anthropic-three-agent-harness-ai)

**"Building a C compiler with a team of parallel Claudes" (Feb 5, 2026)**
- **Scale:** 16 parallel agents, about 2,000 sessions over about 2 weeks, just under $20k, producing a roughly 100k-line Rust C compiler that builds Linux 6.9 on x86, ARM and RISC-V.
- **Coordination:** no orchestrator. Agents claim tasks with lock files in `current_tasks/` in a shared bare git repo, and git conflicts arbitrate.
- **Verification lessons:**
  - The verifier must be "nearly perfect" or Claude solves the wrong problem.
  - GCC was used as a **known-good oracle**: compile random kernel files with GCC and the rest with Claude's compiler, so agents can fix different bugs in parallel.
  - Test output was designed for the agent: few lines printed, details logged to files, `ERROR` on the same line for grep, precomputed summaries.
  - A deterministic `--fast` 1–10% sample addressed "time blindness".
  - New features kept breaking old ones until stricter CI was added. — [Anthropic: C compiler](https://www.anthropic.com/engineering/building-c-compiler)

**Other Anthropic posts (index confirmed)**
- 2026 posts relevant to methodology: "Demystifying evals for AI agents" (Jan 9, 2026), "Quantifying infrastructure noise in agentic coding evals" (Feb 5, 2026), "How we built Claude Code auto mode" (Mar 25, 2026), "Scaling Managed Agents: decoupling the brain from the hands" (Apr 8, 2026), "The components of agent memory" (Nov 6, 2026). These were listed but not read in this session. — [Anthropic engineering index](https://www.anthropic.com/engineering)
- **"Effective context engineering for AI agents" (Sep 29, 2025)** [from prior knowledge, not re-fetched]:
  - context is a finite resource subject to "context rot";
  - aim for the smallest set of high-signal tokens;
  - use just-in-time retrieval via tools rather than pre-loading;
  - long-horizon techniques: compaction, structured note-taking (agentic memory files) and sub-agent architectures that return condensed summaries. — [Anthropic engineering index](https://www.anthropic.com/engineering)
- **"Building effective agents" (Dec 2024; older)** [from prior knowledge]:
  - distinguishes workflows from agents;
  - patterns: prompt chaining, routing, parallelisation, orchestrator-workers, evaluator-optimizer;
  - core advice: start with the simplest solution and add agentic complexity only when it demonstrably helps. — https://www.anthropic.com/engineering/building-effective-agents
- **Multi-agent research system (Jun 2025; older)** [from prior knowledge, figures not re-verified]:
  - an orchestrator plus parallel subagents beat single-agent Opus by about 90% on an internal research eval;
  - token usage explained most of the performance variance;
  - multi-agent used about 15× chat tokens;
  - poorly suited to tightly interdependent tasks such as most coding. — https://www.anthropic.com/engineering/multi-agent-research-system

### Inferences
- The minimal durable-state kit for a long-running coding harness is: an immutable acceptance list in JSON (agent may only flip pass/fail), an append-only progress log, git as checkpoint/rollback, and an `init.sh`/smoke test run at the start of every session.
- Verification is the load-bearing component across all three 2025–26 Anthropic case studies: browser E2E, a skeptical separate evaluator, and a near-perfect oracle.
- Harness components should be feature-flagged and ablatable per model generation (sprints, resets and the per-sprint evaluator all became optional with Opus 4.6).
- Multi-agent pays for parallelisable, well-oracled work (compiler tests, research). For interdependent coding, a single generator plus a separate evaluator is the evidenced pattern.

### Gaps
- The 2026 posts "Demystifying evals", "Components of agent memory" and "Scaling Managed Agents" were not read. They may contain further methodology guidance.
- The current "Claude Code best practices" page was not fetched in this session. Known older advice (explore → plan → code → commit, write tests first, CLAUDE.md, subagents for investigation) is from prior knowledge (2025).

## 3. AGENTS.md, 12-factor agents, Ralph loop, research-plan-implement / intentional compaction, TDD and Kent Beck

### Takeaway
The practitioner canon converges on the same few principles:
- own and minimise the context window;
- reset context often and carry state in files;
- put human attention on research and plans, not code;
- use tests and type checks as "backpressure".

The best evidence on AGENTS.md cuts against long, auto-generated context files.

### Cited Findings

**AGENTS.md evidence**
- **Gloaguen et al., arXiv:2602.11988 (Feb 2026), "Evaluating AGENTS.md":**
  - across several agents and LLMs, context files tended to **reduce task success** compared with no repository context, while raising inference cost by **more than 20%**;
  - developer-written files slightly improve success, while LLM-generated ones hurt;
  - recommendation: human-written files should state only **minimal requirements**, because unnecessary requirements make tasks harder. — [arXiv 2602.11988](https://arxiv.org/abs/2602.11988)
- **arXiv:2601.20404 (Jan 2026)**, on Codex PRs, reports AGENTS.md lowering runtime and token use with comparable task completion. This conflicts on cost with the study above, so the evidence is mixed. — [arXiv 2601.20404](https://arxiv.org/html/2601.20404)

**12-factor agents (HumanLayer, Dex Horthy)**
- Thesis: reliable LLM software comes from ordinary engineering discipline, not from "prompt + bag of tools + loop."
- The factors include: own your prompts, own your context window, tools are structured outputs, unify execution and business state, launch/pause/resume APIs, contact humans with tool calls, own your control flow, compact errors into context, small focused agents, trigger from anywhere, and the agent as a stateless reducer.
- Factor 13: pre-fetch context. — [12-factor-agents](https://github.com/humanlayer/12-factor-agents)

**Advanced Context Engineering / Frequent Intentional Compaction (HumanLayer, about Aug 2025; older)**
- **Workflow:** Research → Plan → Implement, compacting state into markdown artifacts between phases and after each verified implementation phase.
- **Context target:** keep utilisation around **40–60%**.
- **Subagents:** used for context control, "not to role-play".
- **Leverage hierarchy:** a bad line of research can produce thousands of bad lines of code; a bad line of plan, hundreds. So human review should focus on research and plans.
- **Claimed results:**
  - a BAML (300k LOC Rust) bug fixed in about 1 h by a newcomer;
  - about 35k LOC shipped in about 7 h (3 h research/plan, 4 h implementation) for features estimated at 3–5 senior-days;
  - the team spends about $12k/month on Opus.
- **Documented failure:** removing Hadoop from parquet-java failed because the research was too shallow on the dependency tree. Needs at least one codebase expert.
- These are self-reported anecdotes, not controlled results. — [ACE-FCA](https://github.com/humanlayer/advanced-context-engineering-for-coding-agents/blob/main/ace-fca.md)

**Ralph loop (Geoffrey Huntley, Jul 14, 2025)**
- `while :; do cat PROMPT.md | claude-code ; done` gives a fresh context each iteration, with memory only in files (specs, fix/plan list, git).
- Huntley calls it "deterministically bad in an undeterministic world."
- Anthropic shipped an official Ralph Wiggum plugin (Dec 2025) that uses Stop hooks.
- The Register (Jan 2026) reported Ralph loops cloning commercial software for about $10/hour.
- Practitioner playbooks emphasise one item per loop and tests/type checks as backpressure. — [ghuntley.com/ralph](https://ghuntley.com/ralph/) (blocked; via snippets); [The Register](https://www.theregister.com/2026/01/27/ralph_wiggum_claude_loops/); [Ralph Playbook](https://claytonfarr.github.io/ralph-playbook); [DreamHost explainer](https://www.dreamhost.com/blog/ralph-wiggum/)

**Kent Beck, "augmented coding" (2025; older)**
- Beck distinguishes augmented from vibe coding: "you care about the code, its complexity, the tests, & their coverage."
- His system prompt enforced **TDD + Tidy First**, keeping structural and behavioural changes separate.
- **B+ tree project (BPlusTree3, Rust/Python):** the first two attempts "accumulated so much complexity that the genie completely stalled". He then intervened more on design and stopped the genie "coding ahead".
- The genie's performance claims were "wildly inconsistent and misleading". He used a separate read-only **auditor genie** to evaluate them. — [Beck: Augmented Coding Beyond the Vibes](https://tidyfirst.substack.com/p/augmented-coding-beyond-the-vibes); [kentbeck.com summary](https://www.kentbeck.com/summaries/augmented-coding-beyond-the-vibes/)

### Inferences
- Ralph, ACE-FCA, Anthropic's harness and BMAD Loop all solve one problem the same way: **fresh context per unit of work, with state in files on disk**. The disagreement is only about how much structure those files carry.
- Beck's auditor genie and Anthropic's separate evaluator independently arrive at the same result: **the judge must not be able to edit the code**.
- AGENTS.md should be short, human-written and limited to non-inferable requirements (commands, invariants). Auto-generated "repo overview" files are evidenced to hurt.

### Gaps
- There are no controlled studies of Ralph or ACE-FCA. All results are practitioner reports.
- Huntley's original post (exact PROMPT.md/specs/fix_plan structure) could not be read directly.

## 4. Which practices are evidenced to help vs folklore?

### Takeaway
The evidence base is thin and mostly case studies. The strongest support goes to:
- **verification-first loops** (oracles, E2E, a separate evaluator);
- **externalised state with fresh or compacted context**;
- **minimal human-written context files**.

The weakest support goes to heavy SDD document ceremony and persona role-play. Aggregate productivity evidence is still unresolved.

### Cited Findings
- **METR's July 2025 RCT** (older): experienced OSS developers were about 19% *slower* with AI tools, despite believing they were faster.
- **METR's Feb 24, 2026 update:** a new experiment started Aug 2025. METR thinks speedup is "likely" higher in early 2026, but selection effects (developers refusing to work without AI) make the central estimate hard to interpret. A redesign, possibly with developer-level randomisation, is under way. No newer result was found as of Dec 2026. — [METR 2026 uplift update](https://metr.org/blog/2026-02-24-uplift-update/); [TechCrunch on 2025 study](https://techcrunch.com/2025/07/11/ai-coding-tools-may-not-speed-up-every-developer-study-shows)
- **Evidence by practice:**
  - **Separate evaluator / E2E user-level testing:** repeated qualitative evidence across Anthropic case studies (Nov 2025, Mar 2026) and Beck's auditor. The solo vs harness comparison was broken vs working. — [Anthropic harness design](https://www.anthropic.com/engineering/harness-design-long-running-apps)
  - **Near-perfect oracle / test suite:** described as the decisive factor in the 100k-LOC compiler. — [Anthropic C compiler](https://www.anthropic.com/engineering/building-c-compiler)
  - **Context files:** a controlled benchmark shows auto-generated ones hurt and minimal human-written ones help slightly. — [arXiv 2602.11988](https://arxiv.org/abs/2602.11988)
  - **SDD artifacts reducing defects:** a null result in independent ESEM 2026 work, and no vendor evidence. — [ESEM 2026](https://drops.dagstuhl.de/storage/00lipics/lipics-vol394-esem2026/LIPIcs.ESEM.2026.84/LIPIcs.ESEM.2026.84.pdf)
  - **Planner expanding a prompt into a spec:** an ablation shows the generator under-scopes without it, so a light product-level spec is load-bearing. — [Anthropic harness design](https://www.anthropic.com/engineering/harness-design-long-running-apps)
  - **Sprint decomposition and context resets:** model-dependent; they became unnecessary with Opus 4.5/4.6. — same source
  - **JSON over Markdown for agent-mutable state, and one feature per session:** practitioner and vendor observation, not controlled. — [Anthropic effective harnesses](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
  - **Research/plan review leverage, 40–60% context target:** plausible but anecdotal. — [ACE-FCA](https://github.com/humanlayer/advanced-context-engineering-for-coding-agents/blob/main/ace-fca.md)
  - **Persona role-play (BMAD-style named agents):** no evidence found. HumanLayer explicitly frames subagents as context control "not to role-play". — [ACE-FCA](https://github.com/humanlayer/advanced-context-engineering-for-coding-agents/blob/main/ace-fca.md)
  - **Eval measurement:** infrastructure noise in agentic coding evals is large enough for Anthropic to write a dedicated post (Feb 2026), so harness A/B comparisons need repeated runs. Title only; not read. — [Anthropic engineering index](https://www.anthropic.com/engineering)

### Inferences
**Evidence-ranked practices for a new harness:**
- **Strong** (case-study plus mechanism):
  - executable acceptance criteria as an immutable pass/fail ledger;
  - a non-editing, skeptical evaluator with calibrated rubrics and real E2E tools;
  - agent-readable test output;
  - fresh or compacted context with file-based state;
  - git checkpoints;
  - a start-of-session smoke test.
- **Moderate:**
  - a lightweight planner/spec scaled to change size;
  - separate spec templates for bugfix vs feature (current/expected/unchanged behaviour);
  - property-based tests derived from requirements;
  - a minimal human-written AGENTS.md.
- **Weak or folklore:**
  - large up-front document sets;
  - named persona role-play;
  - fixed context-percentage rules;
  - auto-generated context files.
- Because components are model-dependent, a harness should support per-component ablation and an internal eval suite with repeated runs to decide what stays on.

### Gaps
- No RCT isolates any single methodology (SDD vs plan-mode vs Ralph) on outcome quality or speed.
- No independent replication of Anthropic's harness cost/quality numbers was found.
- METR's redesigned 2026 study results, if any were published after Feb 2026, were not found.
