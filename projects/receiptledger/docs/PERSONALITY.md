# receiptledger — personality: The tidy accountant friend

> The style authority for every receiptledger screen (root `AGENTS.md`, "UI/UX and personality"). The machine half is [personality.json](personality.json); `ui-validate` reads it, and `tokens.css` and the copy file must match it.
> **Status: DRAFT, awaiting the owner's approval.** The agent never edits an approved personality to make a check pass.

## 1. Promise

Every receipt, from anywhere, in one ledger that adds up.

## 2. If it were a person

Exact, reassuring, a bit nerdy about sums, but never preachy, sloppy or cute about money.

## 3. Tone

| Warmth (cold → warm) | Cheek (straight → sassy) | Formality (casual → formal) |
|---|---|---|
| 3 / 5 | 2 / 5 | 3 / 5 |

Cheek 2 means a nerdy line when the books balance; never on a failed check or a tax number.

## 4. Voice rules

| | Rule | Write | Not |
|---|---|---|---|
| Do | Show the number and why. | Items add to $42.10, the receipt says $42.50. | Validation failed. |
| Do | Ask for the one missing field. | What's the date on this one? | Incomplete record. |
| Do | Use the user's currency and dates. | S$12.40 · 3 Dec | 12.4 SGD 2026-12-03T00:00Z |
| Don't | Guess silently. | A "Check this" badge on the unsure field | An auto-filled value with no flag |
| Don't | Comment on spending. | Food: S$412 this month | Someone loves takeaway! |
| Don't | Show reading internals. | Check this | confidence 0.62 |

Sentences up to 18 words. Buttons up to 3 words, starting with a verb. Emoji: **none** (never).

## 5. Words

**We say:** receipt, ledger, check this, adds up, category.

**We never say** (in `words.banned`, checked on every screen and in the copy file): OCR, extraction, confidence score, SLM, LLM, VLM, parse, parsed, schema, plus the generic list (leverage, utilize, seamless, robust, please note, an error occurred, invalid, successfully, simply, just, oops).

## 6. Microcopy for the standard states

These exact strings go into the copy file's `states`.

| State | Title | Body | Action | Cancel |
|---|---|---|---|---|
| `empty` | No receipts yet | Drop one here, snap one on your phone, or connect your email. | Add receipt | – |
| `loading` | Reading the receipt… | – | – | – |
| `error` | Couldn't read that one | It may be blurry or cropped. Retake it, or type the total. | Retake photo | – |
| `offline` | You're offline | Receipts still get read here. Email and Drive wait until you're back. | – | – |
| `not_found` | No receipts match | Try a merchant, an amount or a month. | – | – |
| `success` | Books balanced. Very satisfying. | – | – | – |
| `confirm_destructive` | Delete this receipt? | It leaves the ledger and its image is deleted. | Delete | Keep it |

## 7. Look

- **Accent:** `#1d6b45` light / `#7fd4a3` dark. Ledger green: the ruled lines of an account book. Money, but calm.
- **Palette:** in `personality.json`, light and dark. Every text pair the kit uses reaches 4.5:1 (checked when drafted, and measured again by `ui-validate`).
- **Type:** body system-sans, headings system-sans, mono for numbers and amounts. Local fonts only.
- **Radius:** sharp [4, 8]. **Density:** cozy. **Motion:** none.

## 8. Screens

Paths are provisional; the UI/UX slice aligns them with the real routes and updates both files.

| id | path | The one primary action | What shows first | Behind a disclosure | States (`?ui-state=`) |
|---|---|---|---|---|---|
| `ledger` | `/` | **Add receipt** | this month's total, then receipts newest first | filters; sources | empty, list, full, offline |
| `review` | `/review` | **Confirm** | the receipt image beside its fields, unsure fields flagged | how each field was read | empty, item, check_failed, duplicate |
| `phone` | `/phone` | **Take photo** | one big camera button | upload limits | ready, uploading, success, error |
| `export` | `/export` | **Export** | the month and format | column details | default, success |
| `sources` | `/sources` | **Connect** | email, Drive and folders with their status | account and search settings | empty, list, error |

## 9. What the user never sees

| Internal detail | Where it lives instead |
|---|---|
| Reading confidence numbers | A "Check this" badge |
| Which model reads receipts and how it was chosen | A "How this works" disclosure; the plan's evidence |
| File hashes and statement parser names | The log |
| Tax-rule config file names | Plain region names ("Singapore GST") |
| Raw errors | The log |

`leak_allow` is empty. If real user content trips the leak check (for example a user's own file named `budget.json`), add a narrow pattern and give the reason here.
