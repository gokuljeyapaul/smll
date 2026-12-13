# Vendored third-party files

| File | Source | License |
|---|---|---|
| htmx.min.js | https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js | Zero-Clause BSD (htmx.org) |
| ../fonts/nunito-sans-latin-wght-normal.woff2 | npm `@fontsource-variable/nunito-sans@5.3.1` `files/` | SIL Open Font License 1.1 (OFL-1.1); ../fonts/OFL.txt |
| ../fonts/nunito-sans-latin-ext-wght-normal.woff2 | npm `@fontsource-variable/nunito-sans@5.3.1` `files/` | SIL Open Font License 1.1 (OFL-1.1); ../fonts/OFL.txt |

htmx.min.js (version 2.0.4) is the unmodified upstream distribution, copied from
the folderchat project's identically vendored file (the same pinned build already
proven in this monorepo's CI). Vendored so the shipped UI (D2: HTMX) runs fully
offline after setup - zero remote resources at runtime (UC12). The Zero-Clause
BSD license permits unconditional use and redistribution.

The Nunito Sans woff2 files (#156) are the unmodified Fontsource builds of the
upstream family (Copyright 2016 The Nunito Sans Project Authors,
https://github.com/Fonthausen/NunitoSans), variable weight 200-1000, Latin and
Latin-ext subsets only. The full licence text ships beside them in
static/fonts/OFL.txt, as OFL-1.1 requires. Fontsource tarball sha256:
3d0fb203b9c1e38137134922f22904a11f59b80318901d7f2ca4f1a5e55464c5.
Self-hosted so the UI renders the same face on every OS, offline (UC12).
