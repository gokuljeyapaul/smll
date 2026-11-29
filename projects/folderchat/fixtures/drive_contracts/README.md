# fixtures/drive_contracts — recorded, sanitized Drive API contract fixtures

Synthetic, sanitized Drive API v3 response bodies in the shapes the public
documentation documents (files.list, changes.list, export, media download,
permissions.list, and the OAuth2 token endpoint). They contain **only
fictional data** generated for this project: no real account, file id, token or
response was ever recorded. The contract tests (A12) run the real direct-
connection adapter (`src/folderchat/drive.py`) against these responses through
a local fake Drive API server (`tests/fake_drive.py`) — never against Google.

Scenario the fixtures describe (a fictional test Drive for account
`fixture@example.com`):

* `Aurora Notes` — Google-native Google Doc (`vnd.google-apps.document`),
  exported to text/plain (`export_aurora_notes.txt`).
* `Launch Tracker` — Google-native Sheet (`vnd.google-apps.spreadsheet`),
  exported to text/csv (`export_launch_tracker.csv`).
* `Strategy Deck` — Google-native Slides (`vnd.google-apps.presentation`),
  exported to text/plain (`export_strategy_deck.txt`).
* `shared_brief.md` — a plain text/markdown file shared **with** the account by
  another owner (`owner@acme.example`), downloaded via `?alt=media`
  (`download_shared_brief.md`; permissions in `permissions_shared_brief.json`).
* `confidential_report.pdf` — a PDF the account can see but **cannot
  download** (`capabilities.canDownload: false`): listed, never indexed.
* `start_page_token` / `changes_page1` / `changes_page2`: the incremental-sync
  fixture — the launch tracker was edited (updated), a new `Q1 plan` doc
  appears, and `Aurora Notes` was unshared upstream (`removed: true`).
* `token_refresh.json`: the OAuth2 refresh-token exchange response.
* `token_exchange.json`: the OAuth2 authorization-code exchange response.

The fake server can be switched into failure modes (401-invalid-token once,
429 with Retry-After, persistent 403) to exercise token refresh and backoff
(A12) deterministically — the switching lives in `tests/fake_drive.py`, not in
the recorded bodies.
