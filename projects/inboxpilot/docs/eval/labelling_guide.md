# The inboxpilot labelling guide — independent gold for the fair split

**Who labels:** the building agent, by hand. No candidate model (qwen3-4b-instruct included) saw,
generated, reviewed or scored any fixture text or any label in this guide's outputs — the S0 bench
set never touched the split. No external AI service was used. This is the record of the method
(issue #158: "Hand-author them, or generate them with a local non-candidate model and hand-review
them; no external AI services" — we hand-authored).

**What is labelled:** the independent eval split (`fixtures/mailboxes/fair_split.mbox`, 150 threads,
315 messages, generated from the hand-written corpus in `scripts/fair_corpus_*.py` by
`scripts/gen_fair_split.py`) and its gold (`fixtures/mailboxes/gold/fair_split.json`). The threads
are written independently of `gen_fixtures.py`'s template machinery — no shared lead sentences, no
event-phrase pools — with the messiness real mail has: quoted replies, forwarded chains,
signatures with disclaimers, typos, long threads, implicit asks, relative dates, hi/ta registers.

**The independence rule (the disease this guide exists to prevent):** gold is written from the
THREAD, never from an engine's output. Key facts, action descriptions and reply points are phrased
in the labeller's own words; a label must not be a verbatim contiguous copy of four or more words
from any single message, and must not be derived from what the rules/extractive/templates baselines
or the SLM happen to emit. The machine checks back: `tests/fair_gates.py` fails a split where one
engine's recorded output covers ALL of a thread's gold items on more than 20% of threads
(gold-independence), and `scripts/gen_fair_split.py` refuses to build a corpus edit that violates
the shape rules below.

## Triage labels (one per thread)

Label by the intent of the thread's **last** message toward Priya (the mailbox owner,
`priya@alderfinch.example`) — the product's convention (the open request lives in the last
message):

- **needs_reply** — the last message asks Priya something and the answer is still owed. The ask may
  be explicit ("Can you confirm...?") or **implicit** ("just checking you saw this", "let me know",
  a forwarded note that buries the request). A question answered earlier in the thread does NOT
  un-ask a later re-ask; a rhetorical question aimed at no one does not make a needs_reply.
- **action** — the last message leaves Priya a concrete task, usually with a due date ("please
  upload by Friday", "sign the form before the 20th"). If the task has no deadline the label still
  holds; record the action with `deadline: null`.
- **waiting** — the thread is parked on a THIRD PARTY (a vendor, an insurer, an editor, a board);
  nothing is owed by Priya now, even if she will owe something later.
- **fyi** — informational; nothing is asked of Priya in the last message. Broadcast notes,
  shared documents, announcements, "for reference" threads. A courtesy "no need to reply" makes
  a thread fyi even if it mentions a task for someone else.
- **newsletter** — a bulk digest, by CONTENT: periodic editorial issues, digests, circulars. Most
  (not all) carry `List-Unsubscribe`/`List-Id`/`Precedence` headers; a small hand-sent digest with
  no bulk headers is still a newsletter. 
- **promotion** — a marketing offer, by CONTENT: discounts, codes, sales, members-only early
  access. The offer vocabulary ("% off", "code X", "free shipping", "limited time") is present
  whether or not bulk headers are.

The `why` field states the labeller's one-line reason; disagreements found by the double-labelling
pass are recorded in `fixtures/fair_split/labelling/agreement.json`.

## Summary key facts (2-5 per thread)

What a good summary of this thread MUST convey, phrased as plain claims in the labeller's words —
who needs what, by when, about which artefact. Rules:

- Name the participants and the artefact (the cover stock, the customs form, the fire safety
  slot), not sentence-shaped quotes.
- The resolved substance over the wording: "the deposit must land by the 4th", not the message's
  own sentence.
- 2 to 5 facts, each carrying real content words (the generator refuses a fact whose tokens are
  all stopwords/short words — a vacuous fact scores vacuously).
- Never copy a message span; a fact a quoting engine reproduces verbatim by luck is a miss of this
  guide, not a win.

## Actions (needs_reply and action threads)

One action per open request in the last external message:

- `kind`: **reply** when the ask is a question or a confirmation request; **task** when it is a
  directive ("submit", "upload", "sign", "pay").
- `task`: what Priya owes, in the labeller's words.
- `deadline`: an ISO date or `null`. **The day-word convention is the product's committed
  semantics** (`src/inboxpilot/actions/dates.py`): a "by/before <day>" phrase in the action-bearing
  message resolves against THAT message's sent time — a bare weekday is the next occurrence
  strictly after the sent date, "next <weekday>" the occurrence in the following week, "the Nth"
  the Nth of the month if ahead else of the next month (the 1st-28th only). The generator enforces
  agreement wherever the convention resolves. **A deadline is recorded when the ask names ITS OWN
  deadline as a specific day or date** ("by Friday", "the venue's cut-off is Friday", "before the
  24th"); **a day attached only to a surrounding event is not the ask's deadline and is not
  recorded** ("the rig quote closes Monday", "the doc goes to the board on Monday", "the build
  slot is Thursday"), nor are fuzzy phrases ("by the end of the week"). The double-labelling
  shows this line admits a second reading (4 of 13 sampled action threads, recorded with both
  readings in `fixtures/fair_split/labelling/agreement.json`); the primary's rule is the committed
  one.
- `source_message_id`: the message carrying the ask.

## Draft reply points (needs_reply threads only)

The points a good reply must settle, one phrase per point, in the labeller's words. A point names
the substance (the gate code, the PO number, the tier choice, the deadline at stake); it must not
be a verbatim span of the ask. The templates baseline quotes the ask verbatim — on this gold that
covers only points whose words happen to lie inside the quoted ask sentence, which is the honest
measurement of what quoting alone achieves (its templated-split 1.000 was by construction).

## Double labelling (the agreement check)

A 20% sample of threads (30 of 150, every bucket represented) is labelled a SECOND time, cold, from
this guide only: the thread list is shuffled, the primary labels are hidden, and the second pass
(`tests/fair_split_second_pass.py`, mapped to roots by
`fixtures/fair_split/labelling/second_pass_map.json`) records its labels before any comparison. Both passes are by the building agent (no external AI
service, per the issue) — this measures the guide's clarity and the labeller's self-consistency
against it (a test-retest reliability), NOT inter-rater reliability; that limitation is recorded
with the stats. The machine computes (scripts/agreement_check.py →
`fixtures/fair_split/labelling/agreement.json`):

- **Cohen's κ** over the triage labels (sample vs primary);
- **span overlap** over the action tasks of the sampled threads (the Jaccard overlap of content
  tokens between the two passes' task texts, plus exact kind/deadline agreement);
- every disagreement with its resolution.

## The metrics this gold feeds

`tests/evalkit.py` applies the committed metrics identically to every engine on this gold; the NLI
cross-encoder (`scripts/nli_faithfulness.py`, roles.nli_faithfulness in the manifest) judges each
output sentence's MEANING against the thread (calibrated first on seeded controls —
`tests/nli_calibration_controls.py`); the saturation alarm and the gold-independence test
(`tests/fair_gates.py`) guard the bench itself. The lexical overlap metric stays recorded as the
reported secondary; its known brittleness (no stemming: "credits" vs "credit") binds every engine
equally and is listed in the slice limitations.
