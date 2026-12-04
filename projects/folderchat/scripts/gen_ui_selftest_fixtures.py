#!/usr/bin/env python3
"""Generate the ui-validate calibration fixtures (fixtures/ui_selftest/*.html).

Each seeded page plants EXACTLY the R2-ui defect class the validator was
calibrated on (plus one known-good control that must pass clean): the internal
notes leak, the banned-word, the low-contrast pair, the invisible focus ring,
the ~5000px page, the raw native file input, the broken table, the truncated
select, the visible share dump, the non-copy string, the emoji, the 30-word
sentence, two primary actions, the noun-first button, the missing h1, the
small touch target, the horizontal overflow. A validator that cannot fail
proves nothing: these pages are run by scripts/ui_validate.py --self-test and
every one of them must be CAUGHT by its expected detector.

Run from the project root: .venv/bin/python scripts/gen_ui_selftest_fixtures.py
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "fixtures" / "ui_selftest"

BASE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>{title} — folderchat</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;margin:0;padding:24px;color:#1a1f1e;background:#f6f7f4}}
:focus-visible{{outline:2px solid #0f6466;outline-offset:2px}}
button,.btn{{min-height:44px;padding:8px 16px;font:inherit;cursor:pointer;border-radius:8px;border:1px solid #d6dcd8;background:#fff}}</style>
</head><body{body_attr}>
{body}
</body></html>
"""

PAGES: dict[str, str] = {
    "bad-contrast": (
        "<h1>Ask your files</h1>"
        '<p style="color:#999999;background:#ffffff">Read this low-contrast text now.</p>'),
    "banned-word": (
        "<h1>Ask your files</h1>"
        "<p>Passage mode is the measured default on this build of the app.</p>"),
    "leak-paths": (
        "<h1>Ask your files</h1>"
        "<p>Details in docs/evidence/S0 and /home/user/secret.yaml plus the"
        " UNSUPPORTED_LANGUAGE code and the FOLDERCHAT_DATA_DIR variable.</p>"),
    "no-focus-ring": (
        "<h1>Ask your files</h1>"
        '<button type="button" style="outline:none" tabindex="0">Press me here</button>'),
    "tall-page": (
        "<h1>Ask your files</h1>"
        '<div style="height:6000px"></div>'),
    "native-file-input": (
        "<h1>Ask your files</h1>"
        '<input type="file" aria-label="Choose a file to upload">'),
    "visible-share-preview": (
        "<h1>Ask your files</h1>"
        '<pre class="share-text" style="display:block">Q: what\nA: quoted passage dump</pre>'),
    "non-copy-string": (
        "<h1>Ask your files</h1>"
        "<p>Hello there friend of the quiet reading room today.</p>"),
    "emoji": (
        "<h1>Ask your files</h1>"
        "<p>Travel is capped 🎉 at five hundred dollars per trip booked.</p>"),
    "long-sentence": (
        "<h1>Ask your files</h1>"
        "<p>This sentence is deliberately and extremely and very and quite and really"
        " and truly and absolutely and entirely and thoroughly and completely and"
        " utterly and totally and wholly and fully much too long to pass.</p>"),
    "two-primaries": (
        "<h1>Ask your files</h1>"
        '<button class="btn primary" type="button">Ask</button>'
        '<button class="btn primary" type="button">Add folder</button>'),
    "noun-button": (
        "<h1>Ask your files</h1>"
        '<button class="btn" type="button">Settings page</button>'),
    "broken-table": (
        "<h1>Ask your files</h1>"
        "<table><tr><th>Name</th></tr><tr><td>travel_policy</td></tr></table>"),
    "truncated-select": (
        "<h1>Ask your files</h1>"
        '<select style="width:40px;overflow:hidden">'
        "<option>International travel policies and procedures</option></select>"),
    "missing-h1": (
        "<h2>Ask your files</h2>"
        "<p>Every answer quotes the exact passage it came from.</p>"),
    "small-target": (
        "<h1>Ask your files</h1>"
        '<button type="button" style="height:20px;min-height:20px;padding:0">Go</button>'),
    "overflow-page": (
        "<h1>Ask your files</h1>"
        '<div style="width:3000px;height:10px"></div>'),
    # the known-good control: everything the full profile asks of a page
    "clean": (
        "<h1>Ask your files</h1>"
        "<p>Every answer quotes the exact passage it came from.</p>"
        '<textarea placeholder="Ask anything about your files." aria-label="Your question"'
        ' style="min-height:44px"></textarea>'
        '<button class="btn primary" type="button">Ask</button> '
        '<a class="btn" href="#">Back</a>'),
}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    titles = {"clean": "Ask"}
    for name, body in PAGES.items():
        html = BASE.format(title=titles.get(name, "Ask your files"), body=body, body_attr="")
        (OUT / f"{name}.html").write_text(html, encoding="utf-8")
        print(f"  {OUT / (name + '.html')}")
    print(f"{len(PAGES)} fixture pages written to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
