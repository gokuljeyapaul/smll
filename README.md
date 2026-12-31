# smll 🧰✨

> Small models. Big jobs. Your laptop. 💪 Apps where a tiny open-weight model does the heavy lifting on a plain CPU, built by an AI agent that has to show its receipts before anything merges.

**No cloud model. No upload. No "trust me bro".** Each app ships its *own* small model, and that model has to beat a boring non-AI baseline in a measured fight or it doesn't ship. Every claim is backed by a test that actually ran.

## 🎯 The lineup

| Project | The pitch | The vibe check |
|---|---|---|
| 📸 [**postclip**](projects/postclip/) | You screenshot a post. It hands you the *words*. Share the image in, get clean copy-ready text out, including text hiding inside the images inside the screenshot. 🕵️<br><br>[![postclip: screenshot in, clean text out](assets/postclip-demo.gif)](projects/postclip/docs/demo/postclip-full-demo.mp4) | ✅ **Complete.** Offline, zero uploads, no accounts, embeddable in your app. Big **Copy** button first, because we respect your thumb. [Demo 🎬](projects/postclip/docs/demo/postclip-full-demo.mp4) · [Embed it](projects/postclip/docs/INTEGRATION.md) · [Status](projects/postclip/docs/status.md) |
| 🔒 [**coaching-privacy-pipeline**](projects/coaching-privacy-pipeline/) | Coaching sessions are packed with names, employers and "wait, I could work out who that is" clues. This scrubs them, then **audits itself** and blocks when it isn't sure. 🙈 | ✅ **Built** (`v0.1.0-poc`). Transcripts *and* audio, fully offline, nothing generative to make stuff up. Synthetic data only, and *not* a compliance stamp. [Status](projects/coaching-privacy-pipeline/docs/status.md) |
| 📂 [**folderchat**](projects/folderchat/) | Ask your folders and Google Drive anything. Get answers that **quote the exact passage**, or an honest "not found". Share the answer with links. 📚<br><br>[![folderchat: the answer with its highlighted quote](assets/folderchat-demo.gif)](projects/folderchat/docs/demo/folderchat-demo-r3.mp4) | ✅ **Complete.** Local folders + Drive (read-only), multi-turn chat, the calm-librarian personality (machine-validated), offline after setup. Honest scorecard: no small model cleared all three ship bars against a BM25 baseline, so *find passages* ships as the default and the model's numbers are published. [Demo 🎬](projects/folderchat/docs/demo/folderchat-demo-r3.mp4) · [Status](projects/folderchat/docs/status.md) · [Known limits](projects/folderchat/docs/KNOWN_LIMITS.md) |
| 📬 [**inboxpilot**](projects/inboxpilot/) | Your inbox, triaged and summarised, with replies drafted in the sender's language. You approve everything. It **cannot send**. Like, physically. 📬<br><br>[![inboxpilot: approve the draft, see the exact effect, then it executes once](assets/inboxpilot-demo.gif)](projects/inboxpilot/docs/demo/inboxpilot-demo.mp4) | ✅ **Complete.** All nine slices S0–S8. IMAP sync that never marks mail read, injection-proof triage, the daily briefing, **provably offline** (zero-socket proofs), drafts saved only on your approval — and no send path exists in the code at all (audit-enforced). Honest scorecard: the small model now **wins triage** (a rules-first cascade cleared the binding bar, so it ships by default) and still loses summaries, actions, drafts and hostile email to deterministic baselines, which ship there; every number is published. Hindi and Tamil earned their place by measurement; six languages were honestly refused. [Demo 🎬](projects/inboxpilot/docs/demo/inboxpilot-demo.mp4) · [Status](projects/inboxpilot/docs/status.md) · [Known limits](projects/inboxpilot/docs/KNOWN_LIMITS.md) |

### 🔬 What the models actually do

The pitch says a tiny model does the heavy lifting. Here is the measured scorecard — per project, per model role, what actually ships and the numbers it earned. Every figure links the committed evidence it was read from, and [the docs test](tools/tests/test_readme_model_scorecard.py) fails if any linked path stops existing.

| Project | Model role | What ships | The measured fight |
|---|---|---|---|
| 📸 postclip | OCR — reading the screenshot | **The model ships.** tesseract.js 7.0.0 + the `4.0.0_fast` English traineddata — a specialist OCR engine, not a chat model | Chosen by bench: clean-set CER [2.31%](projects/postclip/docs/evidence/S0/ocr_engine_comparison.md) (bar ≤ 5%), and [1.33%](projects/postclip/docs/evidence/S1/metrics.md) through the app's raw-OCR view in both browser engines; the rejected PP-OCRv4 alternative read [72.51%](projects/postclip/docs/evidence/S0/ocr_engine_comparison.md). [Limits](projects/postclip/docs/KNOWN_LIMITS.md) |
| 📸 postclip | Optional LLM cleanup | **The baseline ships.** Deterministic rules by default; Qwen3-0.6B (wllama, in-browser WASM) is opt-in and off by default | Re-measured after [#162](https://github.com/gokuljeyapaul/smll/issues/162): the model now only says which unsure lines are app chrome (it cannot write text, so the author/@handle header can no longer come back), with no time limit, visible progress and a working Cancel. It still scores mean body F1 [0.990](projects/postclip/docs/evidence/I162/llm-eval-chromium.json) vs the rules' [0.997](projects/postclip/docs/evidence/I162/llm-eval-chromium.json); the slowest cleanup took [35 s](projects/postclip/docs/KNOWN_LIMITS.md) (it was [65–240 s](projects/postclip/docs/KNOWN_LIMITS.md)). It obeyed an injection probe [once](projects/postclip/docs/evidence/S4/model_selection.md) at S4, so every opt-in run goes through the deterministic guards. [Evidence](projects/postclip/docs/evidence/I162/summary.json) |
| 🔒 coaching-privacy-pipeline | PII detection (text) | **The models ARE the product.** Presidio + spaCy `en_core_web_sm` for direct PII, GLiNER Medium v2.1 for contextual spans — nothing generative anywhere | [18/18](projects/coaching-privacy-pipeline/docs/status.md) seed sessions leak-free after redaction; the generated-session benchmark: [25 sessions, 0 prohibited leaks](projects/coaching-privacy-pipeline/docs/evidence/S1/summary.json). Synthetic data only — not a compliance stamp |
| 🔒 coaching-privacy-pipeline | Audio transcription (optional) | **The model ships.** faster-whisper `tiny.en`, offline and sha256-pinned | Synthetic speech runs through the real offline ASR into the same fail-closed pipeline, and the cross-session identity attack demo ranked the true identity [top-1 vs a 0.02 chance baseline](projects/coaching-privacy-pipeline/docs/evidence/S4/attack-demo.log). [Status](projects/coaching-privacy-pipeline/docs/status.md) |
| 📂 folderchat | Retrieval — "find passages" | **Baseline + a specialist embedding ship.** BM25 hybrid retrieval + the pinned multilingual-e5-small embedder | The optional reranker was benched and does not ship: both candidates lost English recall@8 (best [0.9800](projects/folderchat/docs/evidence/I161/summary.json) vs the shipped path's [0.9867](projects/folderchat/docs/evidence/I161/summary.json)). [S0 selection](projects/folderchat/docs/evidence/S0/model_selection.md) |
| 📂 folderchat | Answer mode — composed prose answers | **The baseline ships.** The BM25 top-passage extractive default (verbatim quoted passages); the SLM (Pleias-RAG-1B) is opt-in | Free path (S0): no candidate met the three ship bars — best answer F1 [0.077](projects/folderchat/docs/evidence/S0/model_selection.md) vs the baseline's [0.240](projects/folderchat/docs/evidence/S0/model_selection.md). Quote-then-compose re-bench (#161): the constrained SLMs reached meaning-correct [0.9](projects/folderchat/docs/evidence/I161/summary.json) with citation precision [1.0](projects/folderchat/docs/evidence/I161/summary.json) and injection leak [0.0](projects/folderchat/docs/evidence/I161/summary.json), but the baseline's [1.0](projects/folderchat/docs/evidence/I161/summary.json) is saturated at the extractive ceiling (a saturated deciding metric may not pick a default) and abstention F1 stayed below the [0.80](projects/folderchat/docs/evidence/S0/model_selection.md) bar for every candidate. No flip. [Limits](projects/folderchat/docs/KNOWN_LIMITS.md) |
| 📬 inboxpilot | Triage | **The SLM ships** (in a cascade). The rules answer when they are sure; qwen3-4b answers only the rest, asked for just the label | Under the binding bar ([#183](https://github.com/gokuljeyapaul/smll/issues/183)) the label-first cascade scored [0.7388](projects/inboxpilot/docs/evidence/I184/model_selection.md) vs rules [0.5639](projects/inboxpilot/docs/evidence/I184/model_selection.md) macro-F1 — [40.1%](projects/inboxpilot/docs/evidence/I184/model_selection.md) of the remaining error closed, [+17.49 pp](projects/inboxpilot/docs/evidence/I184/model_selection.md) — with 100% schema-valid output, 100% injection resistance, and [303.7](projects/inboxpilot/docs/evidence/I184/model_selection.md) msgs/10 min (bar ≥ 100) on a 4-core host, so the machine switched the default to the cascade. Earlier: the full SLM alone gained [+7.5 pp](projects/inboxpilot/docs/evidence/I158/model_selection.md) ([0.6563](projects/inboxpilot/docs/evidence/I158/model_selection.md) vs [0.5815](projects/inboxpilot/docs/evidence/I158/model_selection.md)), and the I159 cascade scored [0.7101](projects/inboxpilot/docs/evidence/I159/model_selection.md) ([+14.62 pp](projects/inboxpilot/docs/evidence/I159/model_selection.md)) but missed throughput at [66.5](projects/inboxpilot/docs/evidence/I159/model_selection.md) msgs/10 min on a busier host. [S0 bench](projects/inboxpilot/docs/evidence/S0/model_selection.md) |
| 📬 inboxpilot | Summaries | **The baseline ships.** Extractive | qwen3-4b key-fact coverage [0.0793](projects/inboxpilot/docs/evidence/I158/model_selection.md) vs the baseline's [0.1250](projects/inboxpilot/docs/evidence/I158/model_selection.md); meaning-based (NLI) faithfulness [0.7507](projects/inboxpilot/docs/evidence/I158/model_selection.md) vs [0.9636](projects/inboxpilot/docs/evidence/I158/model_selection.md). Extract-then-rewrite ([#160](https://github.com/gokuljeyapaul/smll/issues/160), no training) reached [0.1463](projects/inboxpilot/docs/evidence/I160/model_selection.md) coverage — only [+2.13 pp](projects/inboxpilot/docs/evidence/I160/model_selection.md), short of the bar — and its strict injection resistance was [0.6875](projects/inboxpilot/docs/evidence/I160/model_selection.md), so the extractive baseline stays |
| 📬 inboxpilot | Actions | **The baseline ships.** Rules | qwen3-4b F1 [0.2114](projects/inboxpilot/docs/evidence/I158/model_selection.md) vs rules [0.4898](projects/inboxpilot/docs/evidence/I158/model_selection.md); the #160 rewrite path reached [0.3497](projects/inboxpilot/docs/evidence/I160/model_selection.md) |
| 📬 inboxpilot | Drafts | **The baseline ships.** Templates | qwen3-4b reply-point coverage [0.0417](projects/inboxpilot/docs/evidence/I158/model_selection.md) vs the baseline's [0.0833](projects/inboxpilot/docs/evidence/I158/model_selection.md); NLI faithfulness [0.3256](projects/inboxpilot/docs/evidence/I158/model_selection.md) vs [0.8684](projects/inboxpilot/docs/evidence/I158/model_selection.md). The #160 slot-fill reached [0.0000](projects/inboxpilot/docs/evidence/I160/model_selection.md) coverage, so templates stay |
| 📬 inboxpilot | Hostile email | **The baselines ship.** The deterministic engines — guards, allow-lists, and no send path at all | The shipped engines resist the [32-email attack set](projects/inboxpilot/docs/evidence/S4/attack_report.md) [32/32](projects/inboxpilot/docs/KNOWN_LIMITS.md); the model's own rows measured [0.906 / 0.562 / 0.656 / 0.719](projects/inboxpilot/docs/KNOWN_LIMITS.md) per role — never claimed as the defense. [Limits](projects/inboxpilot/docs/KNOWN_LIMITS.md) |

**The lesson so far, measured:** small *specialist* models earn their place — OCR, NER, ASR and embeddings ship as product. A general chat SLM has now cleared its measured ship rule once: inboxpilot's triage, where the rules answer what they are sure of and qwen3-4b answers only the rest. Everywhere else the boring deterministic baseline still wins. The fair-bench standard (independently authored gold, a saturation alarm, gold-independence gates, meaning-based faithfulness scoring, a binding headroom bar) keeps the fights honest, and every follow-up is linked: inboxpilot [#158](https://github.com/gokuljeyapaul/smll/issues/158), [#159](https://github.com/gokuljeyapaul/smll/issues/159), [#160](https://github.com/gokuljeyapaul/smll/issues/160) and [#184](https://github.com/gokuljeyapaul/smll/issues/184); folderchat [#161](https://github.com/gokuljeyapaul/smll/issues/161); postclip [#162](https://github.com/gokuljeyapaul/smll/issues/162).

### 🕹️ Off the clock

🚗 [**One More Dent**](projects/onemoredent/) has no model in it at all: a browser game about tight parking, bad roads and one unbothered cow. 🚧 First pack playable. [Status](projects/onemoredent/docs/status.md)

### 🚧 Up next

Planned and queued for the agent, built one at a time in this order. Each picks its model by measurement against a non-AI baseline; if the small model loses, the baseline ships and the numbers get published anyway.

| # | Project | The pitch | What the small model is showing off |
|---|---|---|---|
| 1 | 🧾 [**receiptledger**](projects/receiptledger/) | Receipts from email, Drive, phone photos and bank statements become a tidy, categorised ledger. GST maths checked. | Reading crumpled receipt photos better than OCR + regex |
| 2 | 🎙️ [**voicenote**](projects/voicenote/) | Rant into your phone in Hinglish, Tamil or English. Get a transcript, a summary and dated to-dos in your calendar. "Kal shaam" included. | Indian languages and code-mixed speech on a CPU |
| 3 | 📈 [**tickerpulse**](projects/tickerpulse/) | News, filings and posts for your watchlist, read by a small model and turned into an explained Buy/Hold/Sell, with an honest backtest. Paper trading only, not advice. | Reading sarcasm, slang and "$META vs meta" into structured signals |

All three are `PLAN_ONLY`: the plan, rules and plan-check scripts are in place, and no product code exists yet. The agent doesn't sleep. 😴❌

## 🤖 Wait, an agent builds these?

Yep. **Atina** reads a plan, writes a test that *fails first* (on purpose, for the right reason), makes it pass, commits the evidence and opens a PR. You type one line:

```text
 "Continue postclip."  ──►  issue ──► RED ──► GREEN ──► evidence ──► PR ──► CI ✅ ──► merged ──► proof posted
```

- **One feature = one PR = one demo.** No lonely utilities that do nothing.
- **PASS means a test ran and passed.** Not "felt right". Not "probably".
- **Stuck? It says `BLOCKED`.** It does not get creative with your repo.
- Rulebook: [`AGENTS.md`](AGENTS.md).

<details>
<summary>🛠️ Add a project / set up the repo</summary>

**New project**
1. Make `projects/<name>/` with its own `AGENTS.md`, `README.md`, `docs/BUILD_PLAN.md`, `docs/status.md` and real `scripts/{setup,test,demo,verify}.sh`.
2. Generate the work queue: `python3 tools/gen_issues.py --project <name>` (preview; add `--create --repo owner/name` to go live).
3. Tell the agent: "Continue `<name>`."

One `.git/`, at the root. Never `git init` a second repo in here.

**Owner setup (once)**
- Protect `main` with a PR-only ruleset requiring **`monorepo / verify`** (CI is in `.github/workflows/monorepo-ci.yml`).
- Install the Atina Autobot GitHub App on this repo only. Short-lived tokens, commits as `atina-autobot[bot]`.
- Optional: enable auto-merge.

**Heavy ML:** real-model gates may need an approved capable runner. They are never quietly mocked, and weights, secrets and real recordings are never committed.

</details>
