# A12 live-run checklist (owner-gated; NOT_RUN on this runner)

**Status: NOT_RUN.** A12 is the plan's `live` row: "With the owner's test
mailbox: connect, sync, triage, approve a draft into Drafts; a new incoming
message is picked up incrementally." The building runner has no owner test
mailbox and must never touch a real credential (G3), so this row is
**owner-gated**: the agent cannot run it, and it does not block the merge (the
plan's live-row convention). Everything deterministic around it IS run and
green: the IMAP adapter and incremental sync contracts (A13), the
exactly-once sync semantics across restarts, folder moves, expunges, flag
edits and UIDVALIDITY resets (A14) — all against the local pure-Python fake
IMAP test server driven by the recorded sanitized contracts, through the REAL
stdlib imaplib client, plus the Gmail read adapter's contract fixtures
(pagination, historyId gap, token refresh, 429/Retry-After backoff). No real
account was ever contacted, mocked or fabricated.

## What the owner needs to provide (never committed to git)

1. A **test mailbox** with IMAP enabled and an **app password** (e.g. a
   Gmail/Google Workspace account with 2-step verification → app password, or
   any provider's IMAP app password). Use a test account with synthetic mail
   only — never personal data (D7).
2. On the machine that runs inboxpilot:
   `export INBOXPILOT_IMAP_HOST=imap.example.com INBOXPILOT_IMAP_PORT=993
   INBOXPILOT_IMAP_USER=you@example.com INBOXPILOT_IMAP_PASSWORD=<app password>`
   (keep the password out of shell history: `read -s INBOXPILOT_IMAP_PASSWORD`
   then `export` it, or use a desktop terminal so `connect` prompts masked).
3. An **OS keyring** that works on that machine (macOS Keychain, Windows
   Credential Manager, or a Linux desktop keyring via SecretStorage). Without
   a usable keyring `inboxpilot connect` refuses to store the password —
   visibly, by design; on a headless box use `connect --no-keyring` and keep
   the password in the environment instead.

## The live run (the agent never sees the credential)

1. `inboxpilot connect` — verifies the mailbox (LIST folders), records the
   non-secret settings in the store, and stores the app password in the OS
   keyring (or `--no-keyring` to keep it in the env).
2. `inboxpilot sync --folders INBOX --folders Archive` — the first pass
   imports, threads and triages every message (read with BODY.PEEK: nothing
   is ever marked read); note the per-folder report lines.
3. `inboxpilot thread <id>` — sanity-check a summary/actions view on a real
   thread.
4. `inboxpilot draft && inboxpilot approvals && inboxpilot approve <id>` —
   approve a draft into the account's **Drafts folder** (IMAP APPEND, the
   `\Draft` flag; never sent). Check the Drafts folder in the account's own
   web UI. `serve` shows the same approval flow in the browser.
5. Send yourself **one new email** (or wait for one), then run
   `inboxpilot sync` again: the report must show exactly `new: 1` and the new
   thread arrives triaged — nothing else reprocessed (A12's incremental
   clause; on the building host this exact behaviour is proven by the A14
   suite against the fake server).
6. Optional but welcome: approve a **label** proposal (`UID STORE +FLAGS`) or
   an **archive** proposal (`UID MOVE`) on a synced thread and watch it apply
   exactly once in the account's web UI.
7. Record the run (terminal log + 2-3 screenshots of the CLI/UI + the
   account's Drafts folder) in `docs/evidence/S3/live/` and answer the A12
   row in issue #127.

## Notes for the live run

- The default sync folder set is `INBOX` (`connect --folders INBOX,Archive`
  records your choice; UC01). The sync reads are read-only: BODY.PEEK, no
  `\Seen` ever, no STORE/MOVE without an approval (D4).
- If the provider rejects LOGIN: some providers need "allow less secure
  apps"-free app passwords (Gmail: 2FA + app password) or a
  `INBOXPILOT_IMAP_SSL=0` local relay — the refusal is printed verbatim.
- The keyring entry can be removed with `inboxpilot` disconnecting (delete
  the `inboxpilot` service entry for your user) or the OS keyring UI.
