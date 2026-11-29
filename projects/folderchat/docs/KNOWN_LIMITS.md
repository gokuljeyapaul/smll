# folderchat — known limitations (built up slice by slice)

The honest boundary of what the shipped app does and does not do. Anything
not run is `NOT_RUN`; nothing here is a promise to fix by a date.

## Google Drive (S2)

- **The live direct-connection sign-in (A11) has not been run.** It needs the
  owner's OAuth "Desktop app" client config (`FOLDERCHAT_GOOGLE_CLIENT_SECRETS`)
  and a **test** Google account; neither exists on the building runner. Until
  the owner runs it, the direct-connection capability is proven only against
  the recorded, sanitized Drive API contract fixtures (`fixtures/drive_contracts`,
  tests in `tests/unit/test_drive_contract.py`) and the deterministic OAuth
  pieces (`tests/unit/test_drive_connect.py`). Checklist for the live run:
  `docs/evidence/S2/A11_LIVE_CHECKLIST.md`. No credentials were ever committed;
  the app never pretends to be signed in.
- **Google OAuth apps kept in "Testing" mode issue refresh tokens that expire
  after 7 days.** After that, the stored token is dead: `drive sync` reports
  "token missing — run folderchat drive connect again" and the UI shows the
  same state; the app never crashes and never silently degrades (tested).
- **Drive for desktop does not exist on Linux** (the building host is Linux),
  and its on-disk layout can change. Synced-folder support is therefore tested
  on a documented-format synthetic mirror (`fixtures/drive_synced`, built from
  Google's documented behaviour, never a real mirror) and is confirmed on a
  real Drive for desktop folder only by the owner (the O03 item). Shortcut
  (`.gdoc`/`.gsheet`/`.gslides`) parsing is best-effort and fails closed:
  listed with a reason, never a crash.
- **Synced Google Docs/Sheets/Slides contain no text.** In the mirrored folder
  they are placeholder shortcut files; folderchat lists them with the reason
  "Google-native file: connect Drive directly to index its text" and never
  indexes them empty. Their text is only reachable through the (owner-gated)
  direct connection.
- **The direct connection indexes everything the account can read** (My Drive +
  Shared with me + shared drives); a per-folder picker is not in this slice.
- **Synced-folder files have no Drive link.** Shared answers use the readable
  Drive location ("Google Drive › My Drive › Policies › travel.pdf, p. 3") and
  say recipients need Drive access (D4/A10); direct-connection files use the
  real `webViewLink`.

## Answering (S0, unchanged)

- The shipped default answer mode is "find passages" — the measured ship rule
  (no candidate met all three bars; numbers in `docs/evidence/S0/`). The SLM
  remains an explicit opt-in.
