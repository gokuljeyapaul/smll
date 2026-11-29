# Vendored web assets (pinned at S1)

| File | Source | License |
|---|---|---|
| htmx.min.js | https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js | Zero-Clause BSD (htmx.org) |

htmx.min.js is the unmodified upstream distribution, vendored so the shipped app
runs fully offline after setup (D9); its sha256 is recorded per slice in
docs/evidence/S1/versions.json. The official htmx 2.0.x SSE *extension* was also
vendored at first but is broken against every 2.0.x core distribution (it calls
an internal api.selectAndSwap the core never exports) — it was removed and the
SSE client is a small vanilla EventSource glue in app.js. Recorded in
docs/evidence/S1/summary.json limitations.
