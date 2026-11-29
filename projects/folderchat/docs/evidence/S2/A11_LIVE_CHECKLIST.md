# A11 live-run checklist (owner-gated; NOT_RUN on this runner)

**Status: NOT_RUN.** The building runner has no OAuth client config
(`FOLDERCHAT_GOOGLE_CLIENT_SECRETS`) and no test Google account, so the plan's
`live` row A11 ("sign-in read-only, choose folders incl. a shared-with-me file
and a shared drive; all indexed and answerable") cannot be run by the agent.
Per the plan, this does not block the merge. Everything deterministic around
it IS run and green: the adapter contract (A12), the OAuth URL shape + code
exchange + token store (`tests/unit/test_drive_connect.py`), and the read-only
audit (A15). No real account was ever contacted, mocked or fabricated.

## What the owner needs to provide (never committed to git)

1. A Google Cloud project with an OAuth **"Desktop app"** client (client id +
   secret JSON — the `installed` section) kept in "Testing" mode, with the
   owner's own **test** account (a few synthetic files only — never personal
   data) added as a test user.
2. On the machine that runs folderchat:
   `export FOLDERCHAT_GOOGLE_CLIENT_SECRETS=/path/to/client_secrets.json`
   (keep the file out of the repository).
3. An OS keyring that works on that machine (macOS Keychain, Windows
   Credential Manager, or a Linux desktop keyring). Without a usable keyring
   the app refuses to store the token and the direct connection is refused —
   by design.

## The live run (the agent never types the Google password)

1. `folderchat drive connect` — the terminal prints the consent URL (or opens
   the browser); approve the **read-only** scope on the test account. The
   token is stored in the OS keyring, never on disk.
2. `folderchat drive sync` — indexes everything the account can read: My
   Drive, files **shared with** the account, and **shared drives** it belongs
   to. Google Docs/Sheets/Slides are exported to text; files that cannot be
   downloaded are listed, not indexed.
3. `folderchat ask "…"` — ask something answerable from a shared-with-me file
   and from a shared drive; the citation must carry the real `webViewLink`.
4. Unshare one file from the test account in the Drive UI, run
   `folderchat drive sync` again: the file must be purged and never cited
   again (A14, live).
5. `folderchat drive status` shows the connected account and last sync time;
   "Disconnect Drive" on the Sources page purges the index entries and the
   keyring token.
6. Record the run (log + screenshots) in `docs/evidence/S2/` and answer the
   O03 item in issue #95.

Reminder: refresh tokens from "Testing"-mode apps expire after ~7 days; after
that the app asks to sign in again (see `docs/KNOWN_LIMITS.md`).
