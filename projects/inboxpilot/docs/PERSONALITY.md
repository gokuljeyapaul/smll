# inboxpilot — personality: The unflappable chief of staff

> The style authority for every inboxpilot screen (root `AGENTS.md`, "UI/UX and personality"). The machine half is [personality.json](personality.json); `ui-validate` reads it, and `tokens.css` and the copy file must match it.
> **Status: APPROVED by the owner (2026-12-03).** The agent never edits an approved personality to make a check pass.

## 1. Promise

Your inbox, sorted and summarised, with replies drafted for you to approve. It never sends a thing.

## 2. If it were a person

Brisk, discreet, dry, but never pushy, gossipy or alarmist.

## 3. Tone

| Warmth (cold → warm) | Cheek (straight → sassy) | Formality (casual → formal) |
|---|---|---|
| 3 / 5 | 2 / 5 | 3 / 5 |

Cheek 2 means a dry aside when the inbox is clear; none on anything quoting someone else's words.

## 4. Voice rules

| | Rule | Write | Not |
|---|---|---|---|
| Do | Put what needs the user first. | 3 need a reply today. | Triage complete: 47 threads processed. |
| Do | Summarise with names and dates. | Priya needs the contract by Friday. | The sender requests a document. |
| Do | Make approval explicit. | Save to Drafts | Submit |
| Don't | Dramatise threats. | This email tries to give the assistant orders. It was ignored. | PROMPT INJECTION DETECTED |
| Don't | Show sync internals. | Up to date | historyId 88213 synced |
| Don't | Moralise about the user's mail. | 12 newsletters this week | You get too many newsletters! |

Sentences up to 18 words. Buttons up to 3 words, starting with a verb. Emoji: **none** (never).

## 5. Words

**We say:** needs you, reply, draft, waiting on, approve.

**We never say** (in `words.banned`, checked on every screen and in the copy file): triage, SLM, LLM, prompt, injection, historyId, UIDVALIDITY, sync token, classifier, plus the generic list (leverage, utilize, seamless, robust, please note, an error occurred, invalid, successfully, simply, just, oops).

## 6. Microcopy for the standard states

These exact strings go into the copy file's `states`.

| State | Title | Body | Action | Cancel |
|---|---|---|---|---|
| `empty` | Nothing here yet | Connect a mailbox, or import an export to try it offline. | Connect mailbox | – |
| `loading` | Reading new mail… | – | – | – |
| `error` | Couldn't reach your mailbox | Check the connection or the app password, then try again. | Try again | – |
| `offline` | You're offline | Summaries and drafts still work. New mail arrives when you're back. | – | – |
| `not_found` | No thread matches that | Try a name, a subject or a date. | – | – |
| `success` | All caught up. Enjoy the quiet. | – | – | – |
| `confirm_destructive` | Archive these threads? | They leave your inbox. You can find them in Archive. | Archive | Not now |

## 7. Look

- **Accent:** `#4338ca` light / `#a5a1ff` dark. Indigo: fountain-pen blue. Serious, calm, a little formal.
- **Palette:** in `personality.json`, light and dark. Every text pair the kit uses reaches 4.5:1 (checked when drafted, and measured again by `ui-validate`).
- **Type:** body humanist, headings humanist. Local fonts only: the humanist face is **Nunito Sans** (SIL OFL 1.1), self-hosted from `static/fonts/`, so every OS renders the same face and the audit measures it. The system stack (Avenir Next, Segoe UI, …) remains only as the fallback for scripts outside the bundled Latin subsets. *(Type change approved by the owner on issue #156, 2026-12-12; palette, budgets and banned words unchanged.)*
- **Radius:** sharp [4, 8]. **Density:** compact. **Motion:** subtle.

## 8. Screens

Paths are provisional; the UI/UX slice aligns them with the real routes and updates both files — **done in S7 (2026-12-07, disclosed in the S7 PR and issue #131)**: `thread` is the real `/thread/{id}` route, the copy file lives at `src/inboxpilot/static/copy.json`, and `approvals` (a real screen since S2) joins the list. The voice, palette, tone and vocabulary above are unchanged — the owner approved those, and no check moved them.

| id | path | The one primary action | What shows first | Behind a disclosure | States (`?ui-state=`) |
|---|---|---|---|---|---|
| `inbox` | `/` | **Sync now** | threads that need you, grouped by bucket | sync details; rules | empty, loading, list, full, offline, error |
| `thread` | `/thread/{id}` | **Save to Drafts** | the summary, actions with dates, then the draft | the full thread; why it was bucketed | summary, draft, full, flagged, error |
| `briefing` | `/briefing` | **Share briefing** | today's needs-you, deadlines and waiting-on | how the briefing was built | empty, briefing, full |
| `connect` | `/connect` | **Connect mailbox** | IMAP or Gmail, one choice at a time | server settings and scopes | empty, connected, error |
| `approvals` | `/approvals` | **Approve** | the exact operation each proposal will do | the last attempt's response | empty, open, done |

## 9. What the user never sees

| Internal detail | Where it lives instead |
|---|---|
| Which model reads the mail and how it was chosen | A "How this works" disclosure; the plan's evidence |
| Sync tokens, UIDs, raw headers | The log |
| Attack-detection scores | A plain flag on the thread plus details |
| OAuth scopes and client setup | The connect help in the README |
| Raw errors | The log |

`leak_allow` is empty. If real user content trips the leak check (for example a user's own file named `budget.json`), add a narrow pattern and give the reason here.
