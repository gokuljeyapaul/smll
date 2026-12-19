# Autonomous / Cloud / Background Software-Engineering Agents and Open Research Agents (as of Dec 2026)

Method note: research done 2026-12-19. The session's network blocked direct fetches of arxiv.org, openai.com and cognition.com, so many findings come from search-engine extracts of those primary pages rather than full reads. Where a figure came only from a secondary or aggregator site, that is stated. Items marked **[training knowledge]** are from the researcher's background knowledge (cutoff mid-2026) and were not re-verified this session. Treat them as leads, not citations.

## 1. Architecture and distinctive idea of each agent

### Takeaway
The commercial agents have converged on one shape. A ticket or chat message arrives, the agent works in an isolated ephemeral VM or container (often with the network off or allowlisted), reads a repo instruction file, plans, runs a long loop, verifies its own work, and opens a draft PR that a human must merge. Each product differs mainly in its intake surfaces, in how it verifies (CodeQL and CI, a critic model, browser or video demos, best-of-N), and in how long it runs. The research agents show that the interface and the verification matter more than elaborate agent scaffolding.

### Cited Findings

**GitHub Copilot coding agent (now also called "Copilot cloud agent")**
- Runs in its own ephemeral development environment powered by GitHub Actions. There it can explore code, make changes, and run tests and linters. — [GitHub Docs: About coding agent](https://docs.github.com/copilot/concepts/coding-agent/about-copilot-coding-agent)
- Runs inside a sandbox on GitHub Actions with firewalled internet access and read-only access to the repository. The firewall is on by default with an editable allowlist, and it applies only inside the Actions appliance. — [Microsoft Learn: Security, risks, limitations](https://learn.microsoft.com/en-gb/training/modules/github-copilot-code-agent/2-security-risks-limitations-copilot-code-agent); [GitHub Docs: customize the agent firewall](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/customize-the-agent-firewall)
- Gets no org or repo Actions secrets at runtime. Only secrets placed in the special `copilot` environment are passed to it. — [GitHub Docs: risks and mitigations](https://docs.github.com/en/copilot/concepts/security-governance-and-network-settings/risks-and-mitigations)
- Governance by construction: it opens **draft** PRs and cannot mark them ready, approve them or merge them. By default, CI workflows on its PRs do not run until a user with write access clicks "Approve and run workflows". — [GitHub Docs: risks and mitigations](https://docs.github.com/en/enterprise-cloud@latest/copilot/concepts/agents/cloud-agent/risks-and-mitigations)
- Intake (from the same docs family): assign a GitHub issue to Copilot, or start it from chat or the agents panel. Progress is streamed to a session log. — [GitHub Docs: coding agent](https://docs.github.com/copilot/concepts/coding-agent/coding-agent)

**OpenAI Codex (cloud)**
- Runs in isolated, OpenAI-managed containers. A **setup phase** with network access installs dependencies. The **agent phase** is offline by default, with optional full access or a domain and HTTP-method allowlist. Secrets are removed before the agent phase starts. — [OpenAI Developers: Agent internet access](https://developers.openai.com/codex/cloud/agent-internet); [Cloud environments](https://developers.openai.com/codex/cloud/environments)
- Reads `AGENTS.md` for project-specific lint and test commands. — [OpenAI Developers: Codex manual](https://developers.openai.com/codex/codex-manual.md)
- **Best-of-N:** `codex cloud exec --attempts 1–4` runs independent attempts in parallel containers, and the human picks a diff. Selection is manual. — [third-party blog (D. Vaughan)](https://codex.danielvaughan.com/2026/04/01/codex-cloud-exec-best-of-n-attempts/); [OpenAI community forum announcement](https://community.openai.com/t/codex-generates-multiple-responses-simultaneously/1287639)
- An automated Codex code reviewer is part of the loop. OpenAI reports that Codex code review comments on 36% of PRs generated entirely by Codex cloud. — [OpenAI: Scaling code verification](https://alignment.openai.com/scaling-code-verification/) (search extract; full page not fetched)
- **"Harness engineering" case study (11 Feb 2026, R. Lopopolo):** an internal product built over about 5 months with **zero manually written code**, reaching roughly 1M lines. One giant AGENTS.md failed. A short (~100-line) AGENTS.md that works as a *map* into a structured `docs/` system of record succeeded. — [OpenAI: Harness engineering](https://openai.com/en/index/harness-engineering/) (search extract). The secondary summary adds about 1,500 merged PRs and a team of 3→7 engineers, and frames harness engineering as "what the system should prevent, measure, and correct". — [zby.github.io summary](https://zby.github.io/commonplace/sources/harness-engineering-leveraging-codex-agent-first-world)

**Devin (Cognition)**
- Cognition's "2025 Performance Review" (Nov 2025) reports a PR merge rate of **67%, up from 34%** a year earlier. It also claims about 4× faster problem-solving, about 2× better resource efficiency, and about ⅓ of commits on Cognition's own web app. It credits the gains mainly to better understanding of large codebases. — [Cognition blog](https://cognition.ai/blog/devin-annual-performance-review-2025) (search extract)
- Later Cognition material cites **78%** merge via Devin Cloud, with the period undisclosed. Critics note the denominator is PRs Devin *chose to open*, and that merged does not mean correct. — [agentmarketcap.ai analysis](https://agentmarketcap.ai/blog/2026/08/26/cognition-devin-67-percent-pr-merge-rate-vendor-production-metric) (secondary commentary)
- Architecture **[training knowledge]**: a cloud VM with shell, editor and browser. Intake from Slack, Linear, Jira and the web app. A "Knowledge" store and playbooks persist org context. Interactive planning before execution. DeepWiki or codebase indexing. Multiple parallel Devins. Cognition acquired Windsurf in mid-2025.

**Google Jules**
- Each task runs in its own dedicated cloud VM with a repo clone. Jules shows a **plan for human approval or editing** before executing. It was powered by Gemini 2.5 Pro at launch (older). — [KDnuggets](https://www.kdnuggets.com/agentic-ai-coding-with-google-jules)
- **Critic-augmented generation (Aug 2025):** an adversarial critic reviews every proposed change before it is finished. v1 was one-shot. Google's stated roadmap is a multi-step, tool-using critic agent. — [Google Developers Blog: Meet Jules' sharpest critic](https://developers.googleblog.com/en/meet-jules-sharpest-critic-and-most-valuable-ally/); [ITPro](https://www.itpro.com/software/development/google-jules-coding-agent-code-quality-update)
- **Planning Critic (Jan 2026):** a second agent critiques and refines every plan that does not need human sign-off, before any code runs. — [Jules changelog 2026-01-26](https://jules.google/docs/changelog/2026-01-26-1)
- CLI: `jules remote new --repo . --session "<task>"` creates remote sessions (Jules Tools). — [KDnuggets](https://www.kdnuggets.com/agentic-ai-coding-with-google-jules)

**Cursor background agents, later called "Cloud Agents"**
- Each agent gets an **isolated VM with a full dev environment** after it onboards onto the codebase, so many can run in parallel. Since 24 Feb 2026 agents use **computer use** inside that VM to test their changes. They return "merge-ready PRs with artifacts (videos, screenshots, logs)", and humans can take over the remote desktop. Surfaces: web, desktop, mobile, Slack, GitHub. — [Cursor blog: agent computer use](https://cursor.com/blog/agent-computer-use); [Cursor changelog 02-24-26](https://cursor.com/changelog/02-24-26)
- Cursor's async-agents lead says cloud agents are behind **30%+ of Cursor's internal merged PRs**. — [Code with Claude session: How Cursor built cloud agents](https://claude.com/code-with-claude/session/cursor)
- Unresolved: users disagree on whether the recorded video is evidence the agent inspects or a post-hoc demo recorded after validation. — [Cursor forum thread](https://forum.cursor.com/t/cloud-agents-with-computer-use/152829)

**Factory (Droids)**
- **HyperCode** (June 2024 tech report) is a multi-resolution representation of an engineering system used for retrieval. — [Latent Space wiki on Factory](https://latent.space/wiki/factory-ai-198fea7c/) (secondary)
- Factory claimed 58.75% on Terminal-Bench (Sep 2025) and argued that "agent design, not just model choice, is decisive". It later reports a model **Router** that keeps 99% of Claude Opus 4.7's Terminal-Bench 2 pass rate at 20% lower session cost. — [Factory: Terminal-Bench](https://factory.ai/news/terminal-bench); [Latent Space summary](https://latent.space/reading/ai-coding-factory/)
- Factory 2.0 (June 2026) describes an execution hierarchy: Droids/skills → Automations (recurring, shared memory) → Droid Computers (persistent) → Missions. Integrations: Linear, Jira, Slack, GitHub, Sentry, PagerDuty. Assign a Linear issue and progress is posted back to Linear. — [Latent Space summary](https://latent.space/reading/ai-coding-factory/); [Factory llms.txt](https://factory.ai/llms.txt) (primary article not retrieved)

**Replit Agent (Agent 3, Sep 2025)**
- Runs autonomously for up to **200 minutes** ("Max Autonomy" beta) with live monitoring. — [Replit changelog 2025-09-12](https://docs.replit.com/updates/2025/09/12); [Replit blog: Introducing Agent 3](https://replit.com/blog/introducing-agent-3-our-most-autonomous-agent-yet)
- **App Testing:** the agent self-tests in a real browser, finds issues and fixes them in a reflection loop. The cursor is visible and recordings are kept. Limited to web apps (Full-Stack JS, Streamlit), and priced by effort. — [Replit Docs: App testing](https://docs.replit.com/replitai/app-testing)
- **REPL-based verification**, which combines code execution with browser automation, was built to catch "**Potemkin interfaces**": UIs that look functional but are not wired up. Replit claims it is about 3× faster and about 1/10 the cost of its earlier computer-use testing (self-reported). — [Replit blog: Self-test at scale](https://replit.com/blog/automated-self-testing); [InfoQ](https://www.infoq.com/news/2025/09/replit-agent-3)

**OpenHands (All-Hands)**
- V0 (ICLR 2025): an **event stream** (chronological actions and observations) driving a Docker-sandboxed runtime with bash, a browser and IPython. — [OpenHands paper arXiv 2407.16741](https://arxiv.org/html/2407.16741v3)
- V1 **Software Agent SDK** (arXiv 2511.03690, v2 Apr 2026): split into `sdk` / `tools` / `workspace` / `agent_server` packages. It has an **event-sourced state model with deterministic replay**, opt-in sandboxing (local, Docker or hosted workspace), context-window management (condenser), and REST/WebSocket serving. — [SDK paper](https://arxiv.org/html/2511.03690v2)
- **Critic model:** on the mixed-outcome SWE-bench Verified subset, critic-guided selection gives **Best@8 73.8% vs Random@8 57.9%**. A rubric-supervised critic (arXiv 2603.03800) ships in OpenHands Cloud. The May 2026 "Verification Stack" post covers the layered verification design. — [OpenHands blog: Learning to verify](https://openhands.dev/blog/20260305-learning-to-verify-ai-generated-code); [The Verification Stack](https://openhands.dev/blog/20260506-the-verification-stack); [critic-4b on HF](https://huggingface.co/OpenHands/openhands-critic-4b-v1.0)

**SWE-agent (Princeton/Stanford, NeurIPS 2024)**
- Core idea: the **Agent-Computer Interface (ACI)**, which gives LMs purpose-built commands for search, view and edit plus test execution instead of a raw shell. Its ablations ran on SWE-bench Lite (300 instances). — [arXiv 2405.15793](https://arxiv.org/abs/2405.15793v2); [NeurIPS](https://papers.neurips.cc/paper_files/paper/2024/hash/5a7c947568c1b1328ccc5230172e1e7c-Abstract-Conference.html)
- ACI design findings: an edit command guarded by a **linter that rejects syntactically invalid edits**, and a windowed file viewer that works best at **~100 lines per turn**, rather than `cat`. — [SWE-agent docs: ACI](https://princeton-nlp.github.io/SWE-agent/background/aci)

**mini-swe-agent**
- About **100 lines of Python** for the agent class. **Bash only**, with no tool-calling API, so it works with any model. The history is linear, so the trajectory equals the prompt. Each action is an independent `subprocess.run`, with no persistent shell, which makes sandboxing easy (swap in `docker exec`). Capability "lives in the LM". It claims **>74% on SWE-bench Verified**. Users include Meta, NVIDIA, IBM, Anyscale, Princeton and Stanford. It is the harness behind the official **SWE-bench "Bash Only"** leaderboard. — [GitHub: mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent); [SWE-bench Bash Only](https://www.swebench.com/bash-only.html)
- A user reports that local reproduction with gpt-oss-120b fell well below the published ~62%. — [mini-swe-agent issue #798](https://github.com/SWE-agent/mini-swe-agent/issues/798)

**Agentless (UIUC, 2024)**
- A fixed three-phase pipeline (**localization → repair → patch validation**) with no agent loop. v1 scored 27.33% on SWE-bench Lite at **$0.34 per issue**, the best open-source result then. v2 scored 32.00% at $0.70. — [arXiv 2407.01489](https://arxiv.org/html/2407.01489v2)
- In another paper's comparison on SWE-bench Lite with GPT-4o, cost per issue was Agentless $0.70, OpenHands $1.14 and SWE-agent $1.62. These are different runs. — [IssueExec, arXiv 2607.17286](https://arxiv.org/pdf/2607.17286)

**Moatless Tools / SWE-Search**
- SWE-Search (ICLR 2025): **MCTS** over agent trajectories with a **Value Agent** (numeric plus qualitative scoring) and a **Discriminator Agent** (multi-agent debate to pick the final patch). It reports a **23% relative improvement** across five models over non-MCTS agents. — [arXiv 2410.20285](https://arxiv.org/pdf/2410.20285); [ICLR](https://proceedings.iclr.cc/paper_files/paper/2025/hash/a1e6783e4d739196cad3336f12d402bf-Abstract-Conference.html)
- The Moatless repo is a "hobby project". It self-reports Claude 4 Sonnet at **70.8% solve rate and $0.63 per instance**. — [GitHub: moatless-tools](https://github.com/aorwall/moatless-tools)

### Inferences
- The converged reference architecture is: intake adapter (issue, Slack, Linear or Jira) → repo-specific environment snapshot (setup script with network, agent phase sandboxed or allowlisted, secrets stripped) → instruction file (AGENTS.md as a map) → plan (human-approved or critic-approved) → long loop → verification layer → draft PR with artifacts → human merge gate.
- The products differ mainly in **verification depth** and **parallel selection**. On the vendor side, nobody has published an automated best-of-N selector with measured gains. OpenHands' critic is the most quantified selection mechanism.

### Gaps
- No primary, fetched architecture docs for Devin 2026, Factory 2.0 or the internals of the Cursor Cloud Agents harness.
- Current (late-2026) Jules model and critic version, and whether the code critic is now multi-step, are unconfirmed.
- One search result's page title said "Cursor is now Grok Build". It could not be reconciled with the other sources and was ignored. Worth checking whether Cursor's ownership or branding changed in 2026.

## 2. How agents verify their own work before handing off

### Takeaway
Verification is now the main point of difference. There are five layers in use: (1) run the repo's tests, lints and CI; (2) static and security scans (CodeQL, advisory DB); (3) an LLM critic or reviewer on the plan or the diff; (4) end-to-end checks in a browser or computer-use session, recorded as video or screenshots for the human; (5) generating several candidates and selecting among them with a learned critic or value model.

### Cited Findings
- Copilot: runs tests and linters in Actions, runs **CodeQL** on new code, and checks new dependencies against the **GitHub Advisory Database**. All of it is visible in the session log. — [GitHub Docs: risks and mitigations](https://docs.github.com/en/copilot/concepts/security-governance-and-network-settings/risks-and-mitigations)
- Codex: AGENTS.md tells the agent which test and lint commands to run. An automated Codex reviewer then comments on 36% of Codex-cloud PRs. Best-of-N attempts can be run up to 4. — [Codex manual](https://developers.openai.com/codex/codex-manual.md); [OpenAI scaling code verification](https://alignment.openai.com/scaling-code-verification/)
- Jules: a **Planning Critic** works before execution and a **code critic** (critic-augmented generation) before hand-off. — [Jules changelog](https://jules.google/docs/changelog/2026-01-26-1); [Google Dev Blog](https://developers.googleblog.com/en/meet-jules-sharpest-critic-and-most-valuable-ally/)
- Cursor: computer use in the agent's VM to click through the change, with **videos, screenshots and logs attached to the PR**. — [Cursor blog](https://cursor.com/blog/agent-computer-use)
- Replit: browser **App Testing** reflection loop and REPL-based verification aimed at "Potemkin interfaces". — [Replit blog](https://replit.com/blog/automated-self-testing)
- OpenHands: a trained **critic model** for trajectory and patch selection (Best@8 73.8% vs Random@8 57.9%). — [OpenHands blog](https://openhands.dev/blog/20260305-learning-to-verify-ai-generated-code)
- Research: Agentless runs reproduction and regression tests to choose among sampled patches. SWE-Search uses a value agent and a discriminator. The SWE-agent ACI linter blocks bad edits at write time. — [Agentless](https://arxiv.org/html/2407.01489v2); [SWE-Search](https://arxiv.org/pdf/2410.20285); [SWE-agent ACI](https://princeton-nlp.github.io/SWE-agent/background/aci)
- Third-party write-ups of 2026 research argue that a **fresh retry beats a focused repair** in a placebo-controlled study, and that patch-selection strategy (pass@k → pass@1) matters. — [Vaughan: Fresh beats focused](https://codex.danielvaughan.com/2026/09/08/fault-localization-vs-fresh-attempt-placebo-controlled-code-repair-codex-cli/); [PatchFusion](https://codex.danielvaughan.com/2026/07/11/patchfusion-pass-k-pass-1-deterministic-patch-selection-codex-cli-multi-attempt-ensemble-workflows/) (secondary, single author)

### Inferences
- The strongest harness design stacks all five layers. Cheap deterministic gates (lint, types, tests, security scan) run inside the loop. An independent critic, with different context and ideally a different model, reviews the plan and the diff. Behavioural E2E or browser proof is produced as a committed artifact. Selection across N attempts happens only when a reliable verifier exists.
- Self-generated demo videos are useful to *human* reviewers, but they are not evidence the agent checked them. A harness should require machine-checked assertions as well as recordings.

### Gaps
- No vendor published false-pass rates for its self-verification, meaning how often an agent claims tests pass but CI fails.

## 3. Reported merge rates, benchmark scores and documented failure modes

### Takeaway
On real GitHub repos, agent PR acceptance falls roughly between 45% and 80% depending on agent, task type and how the study filters. Docs and chore PRs merge most often. Most rejections are process and social failures: reviewer abandonment, duplicates, oversized diffs, failing CI. Inability to follow feedback is rarer. Vendor merge rates (Devin 67–78%) use undisclosed denominators.

### Cited Findings
- **AIDev dataset:** 932,791 agentic PRs from five agents (Codex, Copilot, Devin, Cursor, Claude Code). The curated subset is 33,596 PRs across 2,807 repos. — [arXiv 2602.08915 / AIDev-based studies](https://arxiv.org/html/2602.08915v1); [Pinna et al. MSR '26](https://solar.cs.ucl.ac.uk/pdf/pinna2026msr.pdf)
- **Per-agent acceptance (MSR '26, filtered AIDev-pop):** Codex 77.9%, Cursor 74.5%, Copilot 68.0%, Devin 61.6%. Docs PRs have the highest acceptance, for example Codex 0.92 on docs. — [Pinna et al. MSR '26](https://solar.cs.ucl.ac.uk/pdf/pinna2026msr.pdf) (search extract)
- A task-level study reports Codex with the highest mean acceptance (0.83, SD 0.06) and **Copilot the lowest at 0.45**. That conflicts with the 68.0% above, probably because of different filtering or averaging. — [arXiv 2602.02345](https://arxiv.org/html/2602.02345)
- Devin was the only agent with a consistent positive acceptance trend (+0.77%/week over 32 weeks). — [AIDev-based study via search extract](https://arxiv.org/html/2602.19441v1)
- **"Where Do AI Coding Agents Fail?"** (arXiv 2601.15195, ~33.6k PRs): overall merge rate **71.48%**. Unmerged PRs are larger, touch more files, need more revision rounds and often fail CI (one summary says each failed CI check cuts merge odds by about 15%). Among the analysed failures: **reviewer abandonment ~38%**, PR-level reasons ~31%, **duplicate PRs ~23%** (agent worked on an issue someone else was already fixing), and agent-level failures (ignoring or misunderstanding reviewer instructions over several rounds) only **~2%**. Category sizes differ between the arXiv and ACM versions. — [arXiv 2601.15195](https://arxiv.org/html/2601.15195); [ACM](https://dl.acm.org/doi/full/10.1145/3793302.3793579); [Moonlight review](https://www.themoonlight.io/en/review/where-do-ai-coding-agents-fail-an-empirical-study-of-failed-agentic-pull-requests-in-github)
- Related 2026 failure-mode work: rejection of agentic fix PRs (arXiv 2606.13468), and developer-agent misalignment across 20,574 sessions (arXiv 2605.29442). Only titles were seen. — [2606.13468](https://arxiv.org/pdf/2606.13468); [2605.29442](https://arxiv.org/pdf/2605.29442)
- **Vendor metrics:** Devin merge rate 34% → 67% (2025), with a later 78% claim. Cursor cloud agents are behind 30%+ of internal merged PRs. Codex reviewer comments on 36% of Codex PRs. — sources in §1
- **Benchmarks:** mini-swe-agent >74% SWE-bench Verified. Moatless 70.8% at $0.63. OpenHands Best@8 73.8% (subset). Factory 58.75% Terminal-Bench (2025). Epoch AI rates SWE-bench Verified as "**Flawed**", so treat Verified numbers cautiously. — [Epoch AI review](https://epoch.ai/benchmarks/swe-bench-verified/review)
- **Product failure modes:** Replit's "Potemkin interfaces", meaning UIs that look done but aren't wired. — [Replit blog](https://replit.com/blog/automated-self-testing). OpenAI found one large AGENTS.md failed, which is context overload. — [OpenAI harness engineering](https://openai.com/en/index/harness-engineering/). Network-enabled agents face prompt injection, exfiltration of code and secrets, and malicious downloads. — [OpenAI Codex internet access](https://developers.openai.com/codex/cloud/agent-internet)

### Inferences
- Merge rate is a poor sole KPI because agents and operators decide which PRs to open. A harness should log *attempted* tasks, *PR-opened*, *CI-green*, *merged*, and *survived N days without revert*.
- The largest avoidable losses are duplicate work and oversized PRs. A harness should claim or lock issues before starting and enforce small, single-capability PRs.

### Gaps
- No per-agent Claude Code or Jules acceptance figures were recovered from these studies.
- No independent study of post-merge defect or revert rates for agent PRs was found.

## 4. Lessons from the research agents

### Takeaway
The interface matters more than the cleverness of the loop. Simple, inspectable scaffolds (a fixed pipeline or a bash-only loop) match or beat complex agents once models are strong. The remaining gains come from verification and selection (tests, critics, search) and from good repo context.

### Cited Findings
- **SWE-agent:** purpose-built LM-facing commands (bounded ~100-line viewer, lint-guarded edit, search) beat raw shell use. ACI design is a first-class engineering problem. — [SWE-agent ACI docs](https://princeton-nlp.github.io/SWE-agent/background/aci); [arXiv 2405.15793](https://arxiv.org/abs/2405.15793v2)
- **Agentless:** a fixed localize → repair → validate pipeline beat all open-source agents of mid-2024 on SWE-bench Lite at a fraction of the cost. Agent autonomy was not needed for issue-level bug fixing. — [arXiv 2407.01489](https://arxiv.org/html/2407.01489v2)
- **mini-swe-agent:** with frontier models, about 100 lines of bash-only, linear-history agent scores >74% on Verified and became the standard evaluation harness. Stateless `subprocess.run` actions make sandboxing and replay trivial. — [GitHub](https://github.com/SWE-agent/mini-swe-agent)
- **SWE-Search / Moatless:** tree search plus a value function adds about 23% relative. Test-time compute with a verifier pays off. — [arXiv 2410.20285](https://arxiv.org/pdf/2410.20285)
- **OpenHands:** a trained critic turns N samples into large gains (57.9% → 73.8%). An event-sourced state with deterministic replay supports debugging and resumption. — [OpenHands blog](https://openhands.dev/blog/20260305-learning-to-verify-ai-generated-code); [SDK paper](https://arxiv.org/html/2511.03690v2)
- **Factory:** claims agent design, not only model choice, decides Terminal-Bench outcomes. Routing between models keeps 99% of the pass rate at 20% lower cost. — [Factory](https://factory.ai/news/terminal-bench)
- **OpenAI harness engineering:** in an agent-only codebase, the harness (AGENTS.md as a map, docs as the system of record, mechanical enforcement) is the product. — [OpenAI](https://openai.com/en/index/harness-engineering/)

### Inferences (design implications for a new harness)
1. **Keep the core loop tiny and transparent** (mini-swe-agent). Spend complexity on the ACI (bounded views, guarded edits) and on verification, not on orchestration logic.
2. **Use the event-sourced trajectory as the single source of truth** (OpenHands V1, mini linear history), for replay, resume, audit and fine-tuning data.
3. **Split environment phases:** setup with network, then an agent phase sandboxed or allowlisted with secrets stripped (Codex, Copilot).
4. **Gate the plan and gate the diff**, each with an independent critic (Jules), plus deterministic CI, security scan and behavioural or browser proof (Copilot, Cursor, Replit).
5. **Generate several candidates only alongside a verifier.** Use a learned critic, tests or a value model to select (OpenHands, SWE-Search). A fresh retry may beat targeted repair.
6. **Use the repo as the agent's memory.** Keep a short map file and structured docs, not a monolithic prompt (OpenAI).
7. **Process hygiene drives merge rate:** claim issues to avoid duplicates, keep PRs small, make CI green before hand-off, keep a human merge gate with the agent unable to self-approve (Copilot), and route model choice by cost (Factory).

### Gaps
- No controlled head-to-head of commercial cloud agents on the same task set was found. Comparisons rely on AIDev observational data with selection bias.
- Long-horizon, multi-PR (greenfield) success rates for any agent are essentially unreported. Vendors report per-PR or per-session figures.
