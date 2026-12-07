#!/usr/bin/env python3
"""Generate fixtures/ui_selftest/ — the seeded-violation pages ui-validate's
calibration self-test runs on (S7, A22). Byte-stable: two runs are identical
(no timestamps, no rng); committed pages must match regeneration exactly.

Every page is a minimal inboxpilot-shaped screen whose strings come from
SELFTEST_COPY (ui_validate.py) except the ONE seeded defect each page exists
to plant. A page is CAUGHT when its expected detector fires (extra detectors
firing is honest — the assert is on the expected check being present)."""
from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "fixtures" / "ui_selftest"

HEAD = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Inbox — inboxpilot</title>
<style>
  * { box-sizing: border-box; }
  body { background: #ffffff; color: #1b1b24; font-family: sans-serif;
         font-size: 16px; line-height: 1.5; margin: 0; padding: 1rem; }
  .skip-link { position: absolute; left: -9999px; }
  .skip-link:focus { left: 0; position: fixed; background: #ffffff; padding: 0.5rem; z-index: 10; }
  h1 { font-size: 1.3rem; }
  h2 { font-size: 1.05rem; }
  .muted { color: #575768; }
  .btn { font: inherit; min-height: 44px; padding: 0 1rem; border-radius: 4px;
         border: 1px solid #d9d9e3; background: #ffffff; color: #1b1b24;
         cursor: pointer; display: inline-flex; align-items: center; }
  .btn.primary { background: #4338ca; border-color: #4338ca; color: #ffffff; font-weight: 600; }
  a:focus, button:focus, input:focus, summary:focus, .btn:focus {
    outline: 2px solid #4338ca; outline-offset: 2px; }
  input { font: inherit; min-height: 44px; padding: 0 0.5rem; border: 1px solid #d9d9e3; }
  summary { cursor: pointer; min-height: 44px; display: flex; align-items: center; }
</style>
</head>
<body>
"""

TAIL = """
</body>
</html>
"""

BASE = """<a class="skip-link" href="#main">Skip to content</a>
<header><a class="brand" href="/">inboxpilot</a></header>
<main id="main">
<h1>Inbox</h1>
<h2>Needs your reply</h2>
<p>Nothing here yet</p>
<p class="muted">Connect a mailbox, or import an export to try it offline.</p>
<button class="btn primary" type="button">Sync now</button>
<button class="btn" type="button">Try again</button>
<button class="btn ghost" type="button">Switch to dark</button>
<p><input placeholder="Search your mail"></p>
<details><summary>How this works</summary><p>All caught up. Enjoy the quiet.</p></details>
<p>Up to date</p>
</main>
"""

# the seeded-defect classes: page -> body (mutated from BASE) [+ extra head style]
PAGES: dict[str, tuple[str, str]] = {
    # a low-contrast pair (2.8:1 on the page background) — the contrast detector
    "bad-contrast": (BASE.replace(
        "<p>Nothing here yet</p>",
        '<p style="color:#9a9ab0">Nothing here yet</p>'), ""),
    # a banned word in static chrome (personality.json words.banned)
    "banned-word": (BASE.replace(
        "<p>Up to date</p>",
        "<p>Seamless inbox magic</p>"), ""),
    # internal evidence path visible in the default view
    "leak-paths": (BASE.replace(
        "<p>Up to date</p>",
        "<p>docs/evidence/S7/ui-audit/cells.json</p>"), ""),
    # no focus ring at any tab stop (the keyboard walk must catch it)
    "no-focus-ring": (BASE, """
  a:focus, button:focus, input:focus, summary:focus, .btn:focus { outline: none; }
"""),
    # taller than the desktop height budget (1200px)
    "tall-page": (BASE + '<div style="height: 900px"></div>\n', ""),
    # a visible static string that is not in the copy file
    "non-copy-string": (BASE.replace(
        "<p>Up to date</p>",
        "<p>Everything is absolutely fine here</p>"), ""),
    # an emoji marker in static chrome (the pre-slice hostile-marker defect)
    "emoji-marker": (BASE.replace(
        "<h2>Needs your reply</h2>",
        '<h2>Needs your reply <span>⚠ Tried to instruct</span></h2>'), ""),
    # a sentence over the 18-word budget
    "long-sentence": (BASE.replace(
        "<p>Up to date</p>",
        "<p>Your mail was read and sorted and filed and checked and measured and "
        "reviewed and ranked and grouped and listed and dated and named for you "
        "today.</p>"), ""),
    # two primary actions on one screen
    "two-primaries": (BASE.replace(
        '<button class="btn" type="button">Try again</button>',
        '<button class="btn primary" type="button">Try again</button>'), ""),
    # a noun-first button label (no verb)
    "noun-button": (BASE.replace(
        '<button class="btn" type="button">Try again</button>',
        '<button class="btn" type="button">Inbox</button>'), ""),
    # a button label over the 3-word budget
    "long-button": (BASE.replace(
        '<button class="btn" type="button">Try again</button>',
        '<button class="btn" type="button">Save everything right now</button>'), ""),
    # no h1 on the page
    "missing-h1": (BASE.replace("<h1>Inbox</h1>\n", ""), ""),
    # an interactive target under 44px
    "small-target": (BASE.replace(
        '<button class="btn" type="button">Try again</button>',
        '<button class="btn" type="button" style="min-height:30px">Try again</button>'), ""),
    # horizontal overflow
    "overflow-page": (BASE + '<div style="width: 2000px; height: 10px"></div>\n', ""),
    # an audited attribute (placeholder) that is not in the copy file
    "attr-copy": (BASE.replace(
        'placeholder="Search your mail"',
        'placeholder="Type your deepest thoughts here"'), ""),
}

CLEAN = BASE


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name, (body, extra_style) in PAGES.items():
        head = HEAD
        if extra_style:
            head = head.replace("</style>", extra_style + "</style>")
        (OUT / f"{name}.html").write_text(head + body + TAIL, encoding="utf-8")
        written.append(f"{name}.html")
    (OUT / "clean.html").write_text(HEAD + CLEAN + TAIL, encoding="utf-8")
    written.append("clean.html")
    print(f"wrote {len(written)} pages to {OUT}: {', '.join(written)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
