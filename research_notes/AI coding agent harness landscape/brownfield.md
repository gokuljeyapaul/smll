# AI agents on brownfield / existing / legacy codebases (as of Dec 2026)

> Method note: these notes come from web search result summaries. Direct page fetches to arxiv.org, aws.amazon.com and engineering.fb.com were **blocked by this session's network allowlist**, so numbers below are as reported in search abstracts and secondary coverage, not re-read from the primary PDFs. Items dated 2023–early 2025 are marked **[older]**.

## 1. Codebase understanding: repo maps, code graphs, auto-docs, retrieval vs agentic search

### Takeaway
The field has settled on a **layered** approach: live agentic search (grep/glob/read) is the default because it is never stale and code queries are mostly exact identifiers. Cheap structural summaries (tree-sitter repo maps) sit on top of it. Precise semantic indexes (SCIP/LST/code graphs) or embedding context engines pay off mainly on very large or multi-repo estates. Auto-generated wikis help human onboarding but carry trust caveats. Repository context files (AGENTS.md) have **weak or negative measured benefit** unless they are minimal.

### Cited Findings
- **Aider repo map [older, 2023 design, still the reference pattern]:** tree-sitter extracts symbol definitions and references via per-language `tags.scm` queries. Files are nodes and references are edges, ranked with NetworkX PageRank personalised to the files in the chat. Only the top-ranked portion is sent, sized to a dynamic token budget. The map is cached by file mtime — [Aider blog 2023](https://aider.chat/2023/10/22/repomap.html); [DeepWiki on Aider repo mapping](https://deepwiki.com/Aider-AI/aider/4.1-repository-mapping). Many reimplementations exist (RepoMapper, pyrepomap, grepmap, ripmap) — [RepoMapper](https://github.com/Cryect/RepoMapper); [ripmap](https://docs.rs/crate/ripmap/0.1.0/source/README.md).
- **Grep vs embeddings:**
  - Practitioner reports say Claude Code's early versions used RAG with a local vector DB. The team moved to agentic search because it retrieved better and avoided index staleness. This is not confirmed from a primary Anthropic source — [dev.to "RAG is not always the answer" 2026](https://dev.to/nimay_04/rag-is-not-always-the-answer-anymore-how-ai-agents-search-code-in-2026-43m3); [Medium: Grep, RAG, or Both](https://medium.com/@jhanavibehl/code-retrieval-grep-rag-or-both-706cdefd0b70).
  - Augment's SWE-bench lessons: agent+grep gives excellent quality but struggles on speed, cost and scale; agent+embeddings combines the strengths but is slower and more expensive — [jxnl.co, Sep 2025](https://jxnl.co/writing/2025/09/11/why-grep-beat-embeddings-in-our-swe-bench-agent-lessons-from-augment/).
  - "Is Grep All You Need?" (arXiv 2605.15184, 2026) found grep generally more accurate than vector retrieval, and argued that the harness wiring decides outcomes. Caveat: it was evaluated on LongMemEval fact recovery, **not code** — [arXiv 2605.15184](https://arxiv.org/abs/2605.15184).
  - Cursor reportedly blends semantic results with grep (hybrid) — [dev.to summary](https://dev.to/pueding/is-grep-all-you-need-grep-vs-vector-retrieval-for-agentic-search-534k).
- **Augment Context Engine (MCP, GA 2026):**
  - Vendor-reported results: 70%+ agent quality improvement across Claude Code, Cursor and Codex on 300 Elasticsearch PRs (900 attempts). By agent: Claude Code + Opus 4.5 +80%, Cursor + Opus 4.5 +71%. A later post gives a 30–80% range — [Augment blog](https://augmentcode.com/blog/context-engine-mcp-now-live); [changelog](https://www.augmentcode.com/changelog/context-engine-mcp-in-ga).
  - Augment's agent scored 51.80% on SWE-Bench Pro (vendor-run, baseline from a different source) — [Augment](https://www.augmentcode.com/blog/auggie-tops-swe-bench-pro).
  - Independent reviewer: the difference is "barely measurable" under ~10k files. Context queries cost 40–70 credits each — [Morph comparison](https://www.morphllm.com/comparisons/augment-code-vs-claude-code); [dev.to review](https://dev.to/jovan_chan_9500711396d4e6/augment-code-review-2026-worth-switching-from-cursor-383l).
- **Sourcegraph / SCIP:** a code graph kept current by SCIP indexing (language-agnostic, the LSIF successor) powers go-to-definition, find-references and cross-repo dependency resolution. SCIP is moving to independent open governance with Uber, Meta and Sourcegraph on the steering committee (vendor statement). Amp is Sourcegraph's agent with live access to the graph — [Sourcegraph context compare](https://sourcegraph.com/resources/context-compare); [cross-repo navigation](https://sourcegraph.com/blog/cross-repository-code-navigation).
- **Greptile:** builds a graph of every code element at index time and queries it during review. It is marketed for monorepos and microservices, and some describe multi-hop investigation through git history (vendor docs) — [Greptile docs](https://www.greptile.com/docs/how-greptile-works/graph-based-codebase-context.md).
- **OpenRewrite / Moderne LST as agent context:** the Lossless Semantic Tree keeps syntax, types and formatting. It gives agents precomputed context, type-aware search and deterministic recipes as tool calls (Prethink, Trigrep, local MCP server) — [OpenRewrite README](https://cdn.jsdelivr.net/gh/openrewrite/rewrite@main/README.md).
- **Auto-generated architecture docs:**
  - Google Code Wiki (public preview Nov 2025, codewiki.google) covers public repos only. It regenerates docs after code changes, produces architecture, class and sequence diagrams, and offers Gemini chat, with the disclaimer "Gemini can make mistakes, so double-check it" — [Google Developers Blog](https://developers.googleblog.com/en/introducing-code-wiki-accelerating-your-code-understanding/); [InfoQ](https://infoq.com/news/2025/11/google-code-wiki/).
  - The Register questioned its trustworthiness and noted it is "not a wiki" because it is not collaborative — [The Register](https://www.theregister.com/2025/11/17/google_previews_code_wiki/).
  - DeepWiki (Cognition) offers a similar service; the open-source DeepWiki-Open generates docs, Mermaid diagrams and code walkthroughs — [DeepWiki-Open](https://docsearch.algolia.com/mcp/docs/repo/asyncfuncai/deepwiki-open).
  - Academic CodeWiki (arXiv 2510.24428) does repository-level documentation across 7 languages — [arXiv 2510.24428](https://arxiv.org/html/2510.24428v1).
- **AGENTS.md / context files:**
  - The ETH Zurich study (Gloaguen et al., arXiv 2602.11988, ICLR 2026) used AGENTbench: 138 issues across 12 Python repos. arXiv v1 found context files *reduced* success versus no context; the ICLR version says *no improvement*. Both found inference cost up by more than 20% and agents exploring more.
  - The same study found unnecessary requirements make tasks harder, so human-written files should state only minimal requirements. Per secondary coverage, LLM-generated files helped only when normal docs were missing — [arXiv 2602.11988](https://arxiv.org/abs/2602.11988); [ICLR 2026](https://iclr.cc/virtual/2026/10018749).
  - A separate efficiency study exists (arXiv 2601.20404); its results were not retrieved — [arXiv 2601.20404](https://arxiv.org/html/2601.20404v2).

### Inferences
- A harness should default to agentic search over live files, add a cheap tree-sitter/PageRank repo map for orientation, and **optionally** plug in a precise index (SCIP, LST or a code graph via MCP) for monorepos or multi-repo estates. Embedding indexes are an add-on for scale and conceptual queries, not the foundation.
- Onboarding docs (AGENTS.md, auto-wikis) should be short, generated or verified against the code, and limited to non-inferable facts: build, test and run commands, invariants, and forbidden areas. Long rule files cost tokens and can hurt.

### Gaps
- No independent, code-specific benchmark compares grep vs embeddings vs code graph on large (>1M LOC) polyglot repos. Augment's large-repo claims are vendor-run.
- No accuracy evaluation of Code Wiki or DeepWiki output was found.

## 2. Safe change: characterization tests, mutation testing, differential testing, ratchets, flags

### Takeaway
The strongest empirical evidence is Meta's mutation-guided test generation (ACH): LLMs produce plausible faults (mutants), then tests that kill them. Engineers accept these at high rates, and they catch more than coverage-driven tests. Characterization / golden-master testing is the consensus practitioner method for agent work on legacy code. Its key rule is to record behaviour on the *untouched* code and lock the golden files so the agent cannot edit them. Peer-reviewed evidence specific to that combination is thin.

### Cited Findings
- **Meta ACH (FSE Companion 2025; deployed Oct 28 – Dec 31 2024) [older but foundational]:**
  - From 10,795 classes, ACH generated 4,660 mutants and 571 tests. Engineers accepted 73% of tests in the Messenger/WhatsApp test-a-thons, and judged 36% privacy-relevant.
  - Of the tests, 277 (~49%) would have been discarded under a line-coverage-only goal.
  - Mutant kill rate was 12–15% versus 2.0–2.4% for TestGen-LLM on the same classes.
  - The LLM equivalent-mutant detector reached precision 0.79 / recall 0.47, rising to 0.95 / 0.96 with simple pre-filtering. It ran on Llama 3.1 70B across 7 platforms — [arXiv 2501.12862](https://arxiv.org/abs/2501.12862); [Meta Engineering Feb 2025](https://engineering.fb.com/2025/02/05/security/revolutionizing-software-testing-llm-powered-bug-catchers-meta-ach/).
  - Meta's Sep 2025 follow-up positions LLM mutation testing for compliance and regression testing generally. Its content was not retrieved because the fetch was blocked — [Meta Engineering Sep 2025](https://engineering.fb.com/2025/09/30/security/llms-are-the-key-to-mutation-testing-and-better-compliance/).
- **Characterization / golden-master testing:**
  - Origin is Feathers (2004). Golden master detects change, not correctness. Non-deterministic output must be masked, which can make the method impractical — [Wikipedia](https://en.wikipedia.org/wiki/Characterization_test).
  - Agent-era practitioner guidance: tests written by the agent *after* refactoring describe the refactored code and pass whether or not behaviour was preserved. Record tests on untouched code, prove they can fail via mutation testing, and lock golden files from agent edits — [dev.to: Characterization tests are how agents enter legacy code](https://dev.to/tmfrisinger/characterization-tests-are-how-agents-enter-legacy-code-2e48); [developertoolkit.ai](https://developertoolkit.ai/en/workflows/test/characterization-tests/); [Unblocked 2026](https://getunblocked.com/blog/refactoring-legacy-code/).
  - Secondary claim, unverified: a 2025 study of developers on brownfield code with AI found faster work and more passing tests but no comprehension gain (p=0.59) — [Unblocked](https://getunblocked.com/blog/refactoring-legacy-code/).
  - UnitTenX (arXiv 2510.05441) combines formal methods and LLMs to generate unit tests for untested legacy code — [arXiv 2510.05441](https://www.arxiv.org/pdf/2510.05441).
- **Anti-reward-hacking gates:** FreshBrew (Google, NeurIPS 2025) counts a migration as successful only if it compiles, passes the original tests, **and** keeps coverage within 5 points of baseline. This explicitly blocks agents from deleting or gutting tests — [arXiv 2510.04852](https://arxiv.org/html/2510.04852v1).
- **Feature-flag cleanup as a safe-change class:** Uber's 2026 "AI code cleanup" post describes agentic stale-flag removal with built-in safety checks, validation and review points — [Uber blog](https://www.uber.com/blog/ai-code-cleanup/). Google's migration report also covers experimental-flag cleanup — [arXiv 2501.06972](https://arxiv.org/abs/2501.06972).
- **AWS Transform for mainframe** added automated testing functionality alongside "reimagine" in 2025–26, and offers a COBOL→Java "refactor" pattern with functional equivalence — [AWS News Blog](https://aws.amazon.com/jp/blogs/aws/aws-transform-for-mainframe-introduces-reimagine-capabilities-and-automated-testing-functionality/); [AWS Transform mainframe](https://aws.amazon.com/transform/mainframe).

### Inferences
- The harness protocol for brownfield change:
  1. **Pin**: generate characterization tests on the original code, make them read-only to the agent, and validate them with mutation testing (kill rate as a quality signal).
  2. **Change**.
  3. **Gate** with ratchets: the change must compile, keep the pinned tests green, not reduce coverage or mutation score, and add no new lint or type errors.
- For migrations, add differential testing: run old and new implementations on the same inputs, or replay recorded traffic.
- Mutation score fits better than coverage as the measure of whether agent-written tests are any good: ACH's 49% "not coverage-visible" result supports this.

### Gaps
- No peer-reviewed study was found that measures agent-generated golden-master tests catching regressions in agent refactors.
- No source found quantifies ratchet gates or differential testing in agent workflows. These remain practitioner patterns.

## 3. Large-scale migrations: Google, Airbnb, AWS, Moderne/OpenRewrite, Uber, COBOL

### Takeaway
Every credible large-migration success is a **hybrid pipeline**: deterministic discovery (AST, codemods, recipes) narrows and validates, the LLM handles the long tail, build/test feedback loops retry failures, and humans review. Reported gains are large (about 50% to more than 10× faster), but they are mostly self-reported. Agent-only migration on an open benchmark succeeds in about half of cases.

### Cited Findings
- **Google [2025]:**
  - Experience report (arXiv 2501.06972) covering the Ads 32→64-bit ID migration, JUnit3→4, Joda-Time→java.time and flag cleanup. Simple prompting "is not sufficient for anything but the simplest migrations"; AST techniques, heuristics and LLMs must be combined — [arXiv 2501.06972](https://arxiv.org/abs/2501.06972).
  - Reported JUnit figures: 5,359 files and 149k lines in 3 months, with ~87% of AI code committed unchanged — [The Register](https://www.theregister.com/2025/01/16/google_ai_code_migration/).
  - FSE 2025 paper (arXiv 2504.09691) covers 39 migrations by 3 developers over 12 months. Of submitted changes, 74.45% of code changes and 69.46% of edits were LLM-generated, with a ~50% time reduction *estimated by the developers* — [arXiv 2504.09691](https://arxiv.org/abs/2504.09691).
- **Airbnb [Mar 2025]:**
  - About 3.5k React test files moved from Enzyme to React Testing Library in about 6 weeks, against a 1.5-year manual estimate.
  - The method was a per-file step pipeline (state machine) with retries fed by lint, type and test errors, plus rich context in prompts. It reached ~97% automated, with the remainder done by hand in about a week — [Airbnb Tech](https://airbnb.tech/?p=366); [InfoQ](https://www.infoq.com/news/2025/03/airbnb-llm-test-migration/).
- **Google FreshBrew benchmark (NeurIPS 2025):** 228 repos that build on JDK 8 but fail on JDK 17. The best agent (Gemini 2.5 Flash) migrated 52.3%. OpenRewrite served as a deterministic baseline, but 69 of 228 repos could not have an LST built — [arXiv 2510.04852](https://arxiv.org/abs/2510.04852); [Google Research](https://research.google/pubs/freshbrew-a-benchmark-for-evaluating-ai-agents-on-java-code-migration/).
- **Moderne / OpenRewrite:**
  - Moddy is a multi-repo agent drawing on LST data, with recipes as its actions — [devops.com](https://devops.com/moderne-adds-ai-agent-to-simplify-application-modernization-initiatives/); [The New Stack: why AI alone fails at large scale modernization](https://thenewstack.io/why-ai-alone-fails-at-large-scale-code-modernization).
  - A Moderne 2026 talk argues agents should *select deterministic recipes* rather than grep and edit file by file. Its example is a large Java upgrade in about 3.5 minutes and 30k tokens with recipes versus far more tokens for an agent alone (vendor) — [Moderne OSFF 2026 slides](https://hosted-files.sched.co/osfftoronto2026/d4/Moderne%20-%20DevTools%20or%20Agent%20Tools.pdf).
  - Licensing: the core is Apache 2.0, and non-Java recipes need a Moderne license — [OpenRewrite README](https://cdn.jsdelivr.net/gh/openrewrite/rewrite@main/README.md).
- **AWS Transform (GA 2025; one-year milestone Aug 12 2026):**
  - Reported at the milestone: about 4.5B lines of code processed, with cases going from "years to 6 weeks" and "8 months to days". Sources are AWS figures via @IT; the primary post was not fetched — [@IT (Japanese)](https://atmarkit.itmedia.co.jp/ait/articles/2609/09/news027.html); [AWS milestone post](https://aws.amazon.com/blogs/migration-and-modernization/aws-transform-one-year-milestone/).
  - Use cases are VMware migration, z/OS COBOL modernization and .NET upgrades. Mainframe analysis classifies JCL, BMS, COBOL programs and copybooks, with "reimagine" (microservices) and "refactor" (Java, functional equivalence) patterns.
  - A June 2026 update added a traceable reimagine workflow from assessment through code generation — [AWS What's New](https://aws.amazon.com/about-aws/whats-new/2026/06/aws-transform-mainframe-traceable-reimagine-workflow/).
  - AWS also published a "Learnings from COBOL modernization in the real world" post, which could not be fetched — [AWS ML blog](https://aws.amazon.com/blogs/machine-learning/learnings-from-cobol-modernization-in-the-real-world).
- **Anthropic / COBOL (Feb 23 2026):**
  - Anthropic said Claude Code can automate the exploration and analysis phases that dominate COBOL modernization ("quarters instead of years"). IBM shares fell about 13% that day.
  - IBM replied that translating code ≠ modernizing a platform. IBM's watsonx Code Assistant for Z (about 3 years older) is used by RBC, ANZ and others. Skeptics note that understanding old code was never the hardest part — [The Register](https://www.theregister.com/2026/02/23/ibm_share_dive_anthropic_cobol/); [CIO](https://www.cio.com/article/4137185/anthropics-claim-that-ai-can-quickly-refactor-cobol-rattles-ibm-investors.html); [VentureBeat](https://venturebeat.com/technology/ibms-usd40b-stock-wipeout-is-built-on-a-misconception-translating-cobol-isnt); [ITPro](https://www.itpro.com/software/development/anthropic-says-claude-code-can-help-streamline-cost-prohibitive-cobol-modernization-but-ibm-says-its-not-that-simple-decades-of-hardware-software-integration-cannot-be-replicated-by-moving-code).
- **Uber:**
  - Internal LangGraph-based agent framework ("LangFX"/"Lang Effect") for testing, validation and migration tooling, serving about 5,000 engineers (secondary sources) — [ZenML LLMOps DB](https://www.zenml.io/llmops-database/building-ai-developer-tools-using-langgraph-for-large-scale-software-development); [Pragmatic Engineer](https://newsletter.pragmaticengineer.com/p/how-uber-uses-ai-for-development?open=false).
  - Piranha / PolyglotPiranha is Uber's open-source deterministic multi-language rewrite and flag-cleanup tool [older] — [emergentmind](https://www.emergentmind.com/topics/polyglotpiranha).
  - A Java→Kotlin migration combined AST transforms with LLM-assisted rule generation — [ZenML](https://www.zenml.io/llmops-database/llm-driven-developer-experience-and-code-migrations-at-scale.md).
  - A 2026 arXiv paper on Uber agents exists (2603.27296); its content was not retrieved — [arXiv 2603.27296](https://arxiv.org/abs/2603.27296).
- **Grit / codemods:** no current sources were retrieved this pass. Grit (GritQL) was acquired by Honeycomb in 2025 [older, from training knowledge — unverified here].

### Inferences
- The harness should treat "migration" as a first-class mode with these parts:
  - Inventory and partition into per-file or per-module work items.
  - A deterministic pass first: recipes, codemods, Piranha or OpenRewrite, exposed via MCP.
  - An LLM long-tail pass in a step pipeline with compile, lint, type and test retry loops (Airbnb pattern).
  - Anti-cheat validation: original tests unchanged, coverage and mutation non-decreasing (FreshBrew pattern).
  - Sharded PRs and human review.
- The roughly 50% agent-only success on FreshBrew versus 87–97% in tuned in-house pipelines suggests that domain-specific scaffolding, not raw model capability, drives success.

### Gaps
- No independent audit of the AWS Transform or Anthropic COBOL claims.
- No Grit/GritQL usage data for 2026.
- The Uber 2026 paper's contents are unknown.

## 4. Monorepos, polyglot systems, and onboarding an agent to an unknown repo

### Takeaway
For monorepos and polyglot estates, what works is **precise, language-agnostic indexes** (SCIP, LST), cross-repo graphs, project-scoped context, and per-project build/test commands. The agent needs minimal, accurate instructions rather than long rule files. Onboarding should be an explicit, verified phase (discover build → run tests → map → pin) before any change.

### Cited Findings
- SCIP gives cross-language, cross-repo find-references and dependency resolution, and is now headed for open governance (Uber, Meta, Sourcegraph). Sourcegraph and Amp target large monorepos (vendor) — [Sourcegraph](https://sourcegraph.com/resources/context-compare).
- Greptile markets whole-codebase graphs for monorepos and microservices (vendor) — [Greptile blog](https://www.greptile.com/blog/greptile-outpreforms-code-review-tools).
- Moddy operates across many repos via the LST (vendor) — [devops.com](https://devops.com/moderne-adds-ai-agent-to-simplify-application-modernization-initiatives/).
- The context engine edge appears mainly above about 10k files (reviewer) — [Morph](https://www.morphllm.com/comparisons/augment-code-vs-claude-code).
- Keep context files minimal; LLM-generated files help mainly when docs are missing — [arXiv 2602.11988](https://arxiv.org/abs/2602.11988).
- LST builds failed on 30% (69 of 228) of real Java repos in FreshBrew. Precise-index tooling must degrade gracefully to grep and tree-sitter — [arXiv 2510.04852](https://arxiv.org/html/2510.04852v1).

### Inferences
- Recommended onboarding sequence for a harness facing an unknown repo:
  1. Detect languages, build systems and project boundaries (monorepo workspace files).
  2. Find and *execute* build and test commands, and record which work.
  3. Build a tree-sitter repo map, plus a SCIP/LST index if it builds.
  4. Generate a short verified AGENTS.md: commands, invariants, no-go zones.
  5. Pin behaviour of the area to be changed with characterization tests.
  6. Only then edit.
- For polyglot systems, use tree-sitter as the universal fallback and attach per-language precise indexers opportunistically.

### Gaps
- No controlled study was found comparing agent onboarding strategies.
- No 2026 data was found on agent performance specifically in large polyglot monorepos (beyond vendor claims).
