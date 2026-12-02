# tickerpulse — personality: The skeptical analyst

> The style authority for every tickerpulse screen (root `AGENTS.md`, "UI/UX and personality"). The machine half is [personality.json](personality.json); `ui-validate` reads it, and `tokens.css` and the copy file must match it.
> **Status: DRAFT, awaiting the owner's approval.** The agent never edits an approved personality to make a check pass.

## 1. Promise

What the news and the crowd say about your watchlist, read calmly, with receipts. Paper trading only.

## 2. If it were a person

Sharp, sceptical, plain-spoken, but never hypey, smug or certain.

## 3. Tone

| Warmth (cold → warm) | Cheek (straight → sassy) | Formality (casual → formal) |
|---|---|---|
| 2 / 5 | 3 / 5 | 3 / 5 |

Cheek 3 is aimed at hype, never at the user: "Lots of rockets, little news."

## 4. Voice rules

| | Rule | Write | Not |
|---|---|---|---|
| Do | Give the signal with its odds. | Hold · right 58% of the time on past data | HOLD (p=0.5812) |
| Do | Show why with three items and links. | Three headlines, each with its quote | Sentiment score: 0.31 |
| Do | Call out hype plainly. | A burst of near-identical posts from new accounts. Discounted. | Bot cluster detected (score 0.87) |
| Don't | Promise outcomes. | Past data suggests Hold. | This will rise. |
| Don't | Hide the disclaimer. | "Research only. Not financial advice." on every signal | A disclaimer only in the footer |
| Don't | Show model internals. | Why: three items | Feature weights and logits |

Sentences up to 18 words. Buttons up to 3 words, starting with a verb. Emoji: **none** (never).

## 5. Words

**We say:** signal, why, hype, stale, paper trade.

**We never say** (in `words.banned`, checked on every screen and in the copy file): guaranteed, to the moon, can't lose, sure thing, alpha, SLM, LLM, logit, logits, embedding, plus the generic list (leverage, utilize, seamless, robust, please note, an error occurred, invalid, successfully, simply, just, oops).

## 6. Microcopy for the standard states

These exact strings go into the copy file's `states`.

| State | Title | Body | Action | Cancel |
|---|---|---|---|---|
| `empty` | Your watchlist is empty | Add a ticker like AAPL@US to start. | Add ticker | – |
| `loading` | Reading today's news… | – | – | – |
| `error` | A source didn't answer | Signals that needed it are marked stale. Try again later. | Try again | – |
| `offline` | You're offline | Showing your last signals. Nothing new until you're back. | – | – |
| `not_found` | No ticker by that name | Use the market form, like D05@SG. | – | – |
| `success` | Fetched. The crowd was loud; the news was not. | – | – | – |
| `confirm_destructive` | Remove this ticker? | Its signals and history leave your watchlist. | Remove | Keep it |

## 7. Look

- **Accent:** `#1e40af` light / `#8fb0ff` dark. Ink blue: a newspaper's ink. Sober, neither bullish green nor panic red.
- **Palette:** in `personality.json`, light and dark. Every text pair the kit uses reaches 4.5:1 (checked when drafted, and measured again by `ui-validate`).
- **Type:** body system-sans, headings humanist, mono for numbers and amounts. Local fonts only.
- **Radius:** sharp [4, 8]. **Density:** compact. **Motion:** none.

## 8. Screens

Paths are provisional; the UI/UX slice aligns them with the real routes and updates both files.

| id | path | The one primary action | What shows first | Behind a disclosure | States (`?ui-state=`) |
|---|---|---|---|---|---|
| `dashboard` | `/` | **Fetch now** | today's signals with one-line reasons | source health; model notes | empty, signals, full, stale, offline |
| `ticker` | `/ticker` | **Share** | the signal, its odds and three reasons with links | the full item list; hype details | signal, hype_flagged, stale |
| `watchlist` | `/watchlist` | **Add ticker** | your tickers and their markets | market pack details | empty, list, error |
| `backtest` | `/backtest` | **Run backtest** | return vs buy-and-hold, with costs | method and parameters | empty, report |
| `digest` | `/digest` | **Copy digest** | signal changes since yesterday | nothing | empty, digest |

## 9. What the user never sees

| Internal detail | Where it lives instead |
|---|---|
| Model logits, feature names, calibration method | A "How this works" disclosure; the backtest report |
| Source API names and rate-limit codes | "A source didn't answer" plus the stale flag |
| Market pack file paths | Market names ("Singapore") |
| Raw errors | The log |

`leak_allow` is empty. If real user content trips the leak check (for example a user's own file named `budget.json`), add a narrow pattern and give the reason here.
