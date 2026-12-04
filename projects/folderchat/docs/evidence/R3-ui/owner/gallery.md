# O08 — the round-3 before/after gallery (the folderchat personality)

**For the owner.** Never ticked by the agent — confirm in issue #118 with
`O08 ok` (or `O08 no: <why>`). Phone-viewable: every image is a full-page PNG
from a real Chromium run.

- **before/** — the R2-ui UI as shipped (PR #114's own passing gallery): the
  round-2 look the owner's round-3 request was written against.
- **after/** — the round-3 UI, every screen, phone (390x844) and desktop
  (1280x800), light and dark, captured **from the PASSING `ui-validate` run**
  (`scripts/ui_validate.py --gallery`): zero violations across all
  screens × states × viewports × themes.

| Screen | State shown | What to look for (PERSONALITY.md — the calm librarian) |
|---|---|---|
| `ask-empty` | the fresh conversation | the question box first; the answer-and-its-quote promise; **Add folder** as the one quiet action |
| `ask-result` | one answered turn | the answer, then **one highlighted quote** with its source chip; no bullets, no source dump, no share preview; the internals behind the closed "How this answer was found" disclosure |
| `sources-list` | folders + Drive | friendly names with file counts; full paths and per-file detail behind disclosures; **Add folder** as the one primary |
| `viewer-page` | the cited page | the cited passage highlighted, the quote first; where the file lives behind a disclosure |
| `upload-empty` | the drop zone | a designed drop zone (not the raw native file input); formats/size behind a one-line disclosure |
| `settings-default` | language + theme | language and theme first; **Clear all data** behind a disclosure with a plain confirm |

The question the owner answers: *It reads like docs/PERSONALITY.md (the calm
librarian): the answer and its one quote come first, the main action is
obvious, nothing feels cramped or noisy, and no internal detail shows by
default.*

Receipts behind the gallery: `../ui-audit/summary.json` (76 cells, 0
violations), `../ui-audit/selftest.json` (the calibration: 17/17 seeded
violations caught), `../ui-selftest.log`.
