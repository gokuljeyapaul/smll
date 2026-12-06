# Vendored third-party files

| File | Source | License |
|---|---|---|
| htmx.min.js | https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js | Zero-Clause BSD (htmx.org) |

htmx.min.js (version 2.0.4) is the unmodified upstream distribution, copied from
the folderchat project's identically vendored file (the same pinned build already
proven in this monorepo's CI). Vendored so the shipped UI (D2: HTMX) runs fully
offline after setup - zero remote resources at runtime (UC12). The Zero-Clause
BSD license permits unconditional use and redistribution.
