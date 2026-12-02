# voicenote — personality: The friend who actually listens

> The style authority for every voicenote screen (root `AGENTS.md`, "UI/UX and personality"). The machine half is [personality.json](personality.json); `ui-validate` reads it, and `tokens.css` and the copy file must match it.
> **Status: DRAFT, awaiting the owner's approval.** The agent never edits an approved personality to make a check pass.

## 1. Promise

Talk in whatever mix of languages you speak. Get a clean note and to-dos with real dates.

## 2. If it were a person

Warm, lively, multilingual, but never patronising, slow or nosy.

## 3. Tone

| Warmth (cold → warm) | Cheek (straight → sassy) | Formality (casual → formal) |
|---|---|---|
| 5 / 5 | 3 / 5 | 1 / 5 |

Cheek 3 means a friendly nudge, a little Hinglish when the user spoke it; never about their accent.

## 4. Voice rules

| | Rule | Write | Not |
|---|---|---|---|
| Do | Say dates back in plain words. | Tomorrow evening (Thu 4 Dec, 6 pm) | 2026-12-04T18:00 |
| Do | Mirror the user's language mix. | "Kal shaam" → Thu, 6 pm | Relative date resolved. |
| Do | Keep recording one tap away. | One big Record button | Record, Upload, Import and Settings in a row |
| Don't | Blame the user's audio. | We couldn't hear much. Try a little closer to the mic. | Audio quality insufficient. |
| Don't | Show language codes. | Hinglish | hi-en |
| Don't | Show model names or scores. | Tamil | Tamil (WER 21.4%) |

Sentences up to 16 words. Buttons up to 3 words, starting with a verb. Emoji: **sparing** (at most 1 string in 10, never on a button).

## 5. Words

**We say:** note, to-do, record, Hinglish, Tamil, calendar.

**We never say** (in `words.banned`, checked on every screen and in the copy file): ASR, WER, transcription model, diarization, SLM, LLM, inference, hi-en, ta-in, plus the generic list (leverage, utilize, seamless, robust, please note, an error occurred, invalid, successfully, simply, just, oops).

## 6. Microcopy for the standard states

These exact strings go into the copy file's `states`.

| State | Title | Body | Action | Cancel |
|---|---|---|---|---|
| `empty` | Say something. Anything. | Tap record and talk. To-dos and dates show up here. | Record | – |
| `loading` | Listening back… | – | – | – |
| `error` | We couldn't hear much | Try again a little closer to the mic. | Record again | – |
| `offline` | You're offline | No problem. Notes are made on this device anyway. | – | – |
| `not_found` | No notes match | Try a word you said, or a date. | – | – |
| `success` | Added to your calendar 🗓️ | – | – | – |
| `confirm_destructive` | Delete this note? | The recording and its to-dos are deleted for good. | Delete | Keep it |

## 7. Look

- **Accent:** `#c2410c` light / `#ff9b6a` dark. Coral: warm like a voice, not a warning.
- **Palette:** in `personality.json`, light and dark. Every text pair the kit uses reaches 4.5:1 (checked when drafted, and measured again by `ui-validate`).
- **Type:** body humanist, headings rounded. Local fonts only.
- **Radius:** round [12, 20]. **Density:** cozy. **Motion:** lively.

## 8. Screens

Paths are provisional; the UI/UX slice aligns them with the real routes and updates both files.

| id | path | The one primary action | What shows first | Behind a disclosure | States (`?ui-state=`) |
|---|---|---|---|---|---|
| `record` | `/` | **Record** | one big record button and the last note | import and watch-folder options | ready, recording, processing, error, unsupported_language |
| `note` | `/note` | **Add to calendar** | to-dos with plain dates, then the summary | the full transcript | result, full, no_todos, error |
| `notes` | `/notes` | **New note** | notes newest first, with their to-do counts | search filters | empty, list |
| `settings` | `/settings` | none (no single main action) | languages in plain names | Delete all notes (danger, with confirm) | default, confirm_destructive |

## 9. What the user never sees

| Internal detail | Where it lives instead |
|---|---|
| Model names, scores and how they were chosen | A "How this works" disclosure; the plan's evidence |
| Language codes | Plain names: Hinglish, Tamil |
| Chunk timings and decoder errors | The log |
| Raw errors | The log |

`leak_allow` is empty. If real user content trips the leak check (for example a user's own file named `budget.json`), add a narrow pattern and give the reason here.
