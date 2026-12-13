# I156 - the bundled font: candidates, choice, licence receipts (issue #156)

**Owner decision (issue #156, 2026-12-12):** option 1. Self-host a libre (OFL) humanist font
close to the current Avenir look; the agent picks among 2-3 candidates. Palette, budgets and
banned words stay as they are.

## The candidates (all fetched from the npm registry, Fontsource variable builds)

| family | package | tarball sha256 | licence | latin woff2 |
|---|---|---|---|---|
| **Nunito Sans** (chosen) | `@fontsource-variable/nunito-sans@5.3.1` | `3d0fb203b9c1e38137134922f22904a11f59b80318901d7f2ca4f1a5e55464c5` | OFL-1.1 | 31,076 B |
| Mulish | `@fontsource-variable/mulish@5.3.1` | `45e7cbce5856483983f9288f97ce60eb1c712ea3fec546dfe69c6c4de966ad7c` | OFL-1.1 | 29,968 B |
| Figtree | `@fontsource-variable/figtree@5.3.1` | `84e24fd900a73d84d3fb8c8f91395ea4dc9124a68a5002c88e5fb468ac23ab7b` | OFL-1.1 | 20,156 B |

The licence field above is each package's own `package.json` `license` value; the shipped
`static/fonts/OFL.txt` is the chosen family's licence text from its package.

## Why Nunito Sans

- **Closest to the Avenir look the personality described.** Avenir is a geometric sans with
  humanist proportions: round bowls, a fairly large x-height, open apertures, calm and even.
  Nunito Sans matches those traits most closely. Mulish is thinner and more minimal at the
  same weight. Figtree is friendlier and more Futura-like, with a single-storey feel in its
  shapes, so it drifts further from Avenir.
- **A full variable weight axis (200-1000) in one file per subset**, so the existing 400/600/700
  weights in the UI need no extra downloads.
- **Latin + Latin Extended subsets** cover English and the accented names in the fixtures. Hindi
  and Tamil text still falls back to the system's Devanagari/Tamil fonts. The bundled family has
  no Indic glyphs, the same as before #156.

## What ships (byte-verified against the package)

| file | sha256 | size |
|---|---|---|
| `src/inboxpilot/static/fonts/nunito-sans-latin-wght-normal.woff2` | `29e3890496844a9ea81975c52771c587c872b4eb317026422d1995b88d21b57d` | 31,076 B |
| `src/inboxpilot/static/fonts/nunito-sans-latin-ext-wght-normal.woff2` | `c648ee5bfda70d44b9fb628f4114d1cc4f984d050cbb4881052237ede3638a2e` | 27,908 B |
| `src/inboxpilot/static/fonts/OFL.txt` | (licence text) | |

Served from the app's own `static/` (no remote origin, so the UI still loads nothing from the
network). Recorded in `static/vendor/LICENSES.md` and in the A20 licence inventory
(`scripts/audit_deps.py` D5 now inventories every `fonts/*.woff2` and requires the licence
row and `OFL.txt`). See `docs/evidence/I156/license_inventory.json` and `audit_deps.log`.

## The rendered font, measured

`scripts/ui_validate.py` now records, per audit cell, the font the browser ACTUALLY drew for
body text and headings (Chrome DevTools Protocol `CSS.getPlatformFontsForNode`, after
`document.fonts.ready`). It flags `font_bundled` when that is not the bundled family.

- **Host 1** (this machine, which has Inter installed): 80/80 cells drawn in Nunito Sans,
  0 violations (`ui-audit.log`, `ui-audit/cells.json`).
- **Host 2** (the same machine with fontconfig limited to DejaVu only, the review host's
  fallback family): 80/80 cells in Nunito Sans, 0 violations, identical page heights
  (`host2/ui-audit.log`, `host2/ui-audit/cells.json`). This is a simulated second host,
  disclosed. CI's runner is the third.
- **Before (the negative control):** the same tree with `origin/main`'s `tokens.css` (the
  system stack) FAILS. Every cell is drawn in Inter (`font_bundled` x160), and the desktop
  thread page is 1220 px against the 1200 px budget, which is the exact flake #156 reported
  (`before-gallery.log`).

The DevTools name for the bundled face reads `Nunito Sans 12pt ExtraLight 12pt`. That is the
variable font file's default-instance name, not the weight in use: the UI's CSS weights
(400/600/700) are applied through the variable axis, as the screenshots show.

Residual: the desktop `thread` page in its fullest test state measures exactly 1200 px, at its
budget (it passes; heights are now identical across hosts because the font is bundled). The
owner chose option 1, not option 3's height trim, and the budget is unchanged.
