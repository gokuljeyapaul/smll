# folderchat — personality: The calm librarian

> The style authority for every folderchat screen (root `AGENTS.md`, "UI/UX and personality"). The machine half is [personality.json](personality.json); `ui-validate` reads it, and `tokens.css` and the copy file must match it.
> **Status: APPROVED by the owner (2026-12-03).** The agent never edits an approved personality to make a check pass.

## 1. Promise

Ask your files anything and get the exact quote back, or an honest "not in your files".

## 2. If it were a person

Calm, precise, quietly funny, but never smug, chatty or vague.

## 3. Tone

| Warmth (cold → warm) | Cheek (straight → sassy) | Formality (casual → formal) |
|---|---|---|
| 4 / 5 | 2 / 5 | 2 / 5 |

Cheek 2 means one dry line in an empty or success state, never inside an answer.

## 4. Voice rules

| | Rule | Write | Not |
|---|---|---|---|
| Do | Lead with the answer. | Travel is capped at $500 per trip. | Based on the retrieved passages, the answer appears to be… |
| Do | Admit gaps plainly. | That isn't in your files. | No relevant results were found for your query. |
| Do | Name things the way the user does. | Company policies | /Users/…/Drive/Policies |
| Don't | Explain how it works unless asked. | A closed "How this answer was found" disclosure | A paragraph about keyword baselines above the question box |
| Don't | Hedge answers into mush. | The limit is $500. | It seems the limit may possibly be around $500. |
| Don't | Show codes. | Japanese isn't supported yet, so here are the closest quotes. | UNSUPPORTED_LANGUAGE |

Sentences up to 18 words. Buttons up to 3 words, starting with a verb. Emoji: **none** (never).

## 5. Words

**We say:** your files, quote, source, not in your files, folder.

**We never say** (in `words.banned`, checked on every screen and in the copy file): chunk, chunks, retrieval, embedding, SLM, LLM, model selection, measured, mode, baseline, opt-in, corpus, plus the generic list (leverage, utilize, seamless, robust, please note, an error occurred, invalid, successfully, simply, just, oops).

## 6. Microcopy for the standard states

These exact strings go into the copy file's `states`.

| State | Title | Body | Action | Cancel |
|---|---|---|---|---|
| `empty` | Ask anything about your files | Every answer quotes the exact passage it came from. | Add folder | – |
| `loading` | Reading your files… | – | – | – |
| `error` | That file wouldn't open | It may be damaged or locked. Try another, or remove it. | Try again | – |
| `offline` | You're offline | Asking still works. Share links wait until you're back. | – | – |
| `not_found` | Not in your files | None of your files answer that. Try other words, or add a folder. | – | – |
| `success` | Folder added. Ask away. | – | – | – |
| `confirm_destructive` | Remove this folder? | Its quotes leave folderchat. The files stay where they are. | Remove | Keep it |

## 7. Look

- **Accent:** `#0f6466` light / `#6fd1c9` dark. Deep teal: ink on a library card. Trustworthy, not techy.
- **Palette:** in `personality.json`, light and dark. Every text pair the kit uses reaches 4.5:1 (checked when drafted, and measured again by `ui-validate`).
- **Type:** body system-sans, headings serif-display. Local fonts only.
- **Radius:** soft [8, 14]. **Density:** calm. **Motion:** subtle.

## 8. Screens

Paths are aligned with the real routes (done by the S9 UI/UX slice, issue #118): the viewer is `/view/{chunk_id}`; upload and settings got their own pages in round 3.

| id | path | The one primary action | What shows first | Behind a disclosure | States (`?ui-state=`) |
|---|---|---|---|---|---|
| `ask` | `/` | **Ask** | the question box, then the answer with one highlighted quote | how the answer was found; answer settings | empty, loading, result, full, not_found, error, offline |
| `sources` | `/sources` | **Add folder** | your folders by friendly name, with file counts | full paths; Drive connection details | empty, list, error, confirm_destructive |
| `viewer` | `/view/{chunk_id}` | none (no single main action) | the cited page with the quote highlighted | file location and format details | page, not_found |
| `upload` | `/upload` | **Upload** | a drop zone for the phone | size limits and formats (one line) | empty, uploading, success, error |
| `settings` | `/settings` | none (no single main action) | language and theme | Clear all data (danger, with confirm) | default, confirm_destructive |

## 9. What the user never sees

| Internal detail | Where it lives instead |
|---|---|
| How the default answer style was chosen | "How this answer was found" disclosure; the plan's evidence |
| File system paths | Friendly folder names; the full path inside the source's details |
| Language codes and config file names | A plain sentence: "Japanese isn't supported yet" |
| Environment variables and Google client setup | The README |
| Chunk and passage counts | "files" only |
| Raw errors and stack traces | The log |

`leak_allow` is empty. If real user content trips the leak check (for example a user's own file named `budget.json`), add a narrow pattern and give the reason here.
