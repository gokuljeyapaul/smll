#!/usr/bin/env python3
"""R2-ui owner gallery capture (issue #111, O06): before/after screenshots of
the real app at phone (390x844) and desktop (1280x800).

--state before  captures the pre-slice tree's surfaces (light only — the
               before tree has no dark theme; that absence IS the before)
               plus one dark-scheme-requested shot per viewport to document
               that the scheme was ignored.
--state after   captures both themes at both viewports (the design pass
               delivers light + dark).

Surfaces: the ask page empty, a two-turn thread (the real ask flow, passages
default), the sources page, the viewer (through a citation). A PASSING run of
the real app — the same corpus the e2e tests use.

Usage (from the project root):
  .venv/bin/python scripts/capture_ui_gallery.py --state before --out docs/evidence/R2-ui/owner/before
  .venv/bin/python scripts/capture_ui_gallery.py --state after  --out docs/evidence/R2-ui/owner
"""
from __future__ import annotations

import argparse
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from tests.helpers import cli_run, start_server, stop_server  # noqa: E402

SCRATCH = ROOT / ".cache" / "ui-gallery"
PHONE = (390, 844)
DESKTOP = (1280, 800)
Q1 = "What is the travel reimbursement limit?"
FOLLOWUP = "and what about the 2024 one?"


def _ensure_corpus(data_dir: pathlib.Path) -> None:
    if not (data_dir / "index.db").is_file():
        proc = cli_run(data_dir, ["add", "fixtures/corpus"])
        if proc.returncode != 0:
            raise SystemExit(f"indexing the fixture corpus failed: {proc.stderr[-500:]}")


def _ask(page, question: str) -> None:
    before = page.locator("#answer-area > .turn").count()
    page.fill("#question", question)
    page.click("#ask-btn")
    page.wait_for_selector(f"#answer-area > .turn:nth-child({before + 1}) .result-block",
                           timeout=180_000)


def _shoot(page, out: pathlib.Path, name: str) -> None:
    page.screenshot(path=str(out / f"{name}.png"), full_page=True)
    print(f"  {out / (name + '.png')}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--state", choices=("before", "after"), required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--data-dir", default=str(SCRATCH / "data"))
    args = ap.parse_args()

    if pathlib.Path("/opt/data/home/.cache/ms-playwright").is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/opt/data/home/.cache/ms-playwright")
    from playwright.sync_api import sync_playwright

    data_dir = pathlib.Path(args.data_dir)
    _ensure_corpus(data_dir)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    srv = start_server(data_dir)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                themes = ("light", "dark") if args.state == "after" else ("light",)
                for theme in themes:
                    for vp, vp_name in ((PHONE, "390x844"), (DESKTOP, "1280x800")):
                        tag = f"{vp_name}-{theme}"
                        context = browser.new_context(
                            viewport={"width": vp[0], "height": vp[1]}, color_scheme=theme,
                            is_mobile=vp[0] < 500, has_touch=vp[0] < 500)
                        page = context.new_page()
                        page.goto(srv.base + "/")
                        _shoot(page, out, f"ask-empty-{tag}")
                        _ask(page, Q1)
                        _ask(page, FOLLOWUP)
                        _shoot(page, out, f"thread-{tag}")
                        page.locator("#answer-area .cite-link").first.click()
                        page.wait_for_selector("#cited")
                        _shoot(page, out, f"viewer-{tag}")
                        page.goto(srv.base + "/sources")
                        page.wait_for_selector("#sources-area")
                        _shoot(page, out, f"sources-{tag}")
                        context.close()
                if args.state == "before":
                    # document that the before tree ignores the dark scheme
                    for vp, vp_name in ((PHONE, "390x844"), (DESKTOP, "1280x800")):
                        context = browser.new_context(
                            viewport={"width": vp[0], "height": vp[1]}, color_scheme="dark",
                            is_mobile=vp[0] < 500, has_touch=vp[0] < 500)
                        page = context.new_page()
                        page.goto(srv.base + "/")
                        _shoot(page, out, f"ask-empty-{vp_name}-dark-requested-ignored")
                        context.close()
            finally:
                browser.close()
    finally:
        stop_server(srv)
    print(f"gallery[{args.state}] -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
