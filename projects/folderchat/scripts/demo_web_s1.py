#!/usr/bin/env python3
"""S1 demo driver: drives the real UI in Chromium at phone and desktop sizes and
produces the O02 owner-visual artifacts (screenshots + a shared-text sample).

Env: FOLDERCHAT_DEMO_BASE (required), FOLDERCHAT_DEMO_OUT (default docs/evidence/S1/owner).
"""
from __future__ import annotations

import os
import pathlib
import sys

from playwright.sync_api import sync_playwright

BASE = os.environ.get("FOLDERCHAT_DEMO_BASE") or sys.exit("FOLDERCHAT_DEMO_BASE not set")
OUT = pathlib.Path(os.environ.get("FOLDERCHAT_DEMO_OUT") or "docs/evidence/S1/owner")
QUESTION = "What is the travel reimbursement limit?"


def run_flow(browser, width: int, height: int, tag: str, grant_clipboard: bool) -> str:
    context = browser.new_context(viewport={"width": width, "height": height},
                                  is_mobile=width < 500, has_touch=width < 500)
    if grant_clipboard:
        context.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
    page = context.new_page()
    page.goto(BASE + "/")
    page.fill("#question", QUESTION)
    page.click("#ask-btn")
    page.wait_for_selector("#final .share-text", timeout=240_000)
    page.screenshot(path=str(OUT / f"ui-{tag}-answer.png"), full_page=True)
    page.locator(".cite-link").first.click()
    page.wait_for_selector("#cited", timeout=30_000)
    page.screenshot(path=str(OUT / f"ui-{tag}-viewer.png"), full_page=True)
    viewer_url = page.url
    page.go_back()
    page.wait_for_selector("#final .share-text", timeout=30_000)
    share = page.text_content("#share-text") or ""
    if grant_clipboard:
        page.click("#share-btn")
        page.wait_for_timeout(400)
        clip = page.evaluate("navigator.clipboard.readText()")
        assert clip == share, "clipboard != rendered share text"
    context.close()
    print(f"[{tag}] asked: {QUESTION!r}")
    print(f"[{tag}] citations rendered, source opened at {viewer_url}")
    print(f"[{tag}] share text ({len(share)} chars) copied to clipboard")
    return share


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        share = run_flow(browser, 390, 844, "phone-390x844", grant_clipboard=True)
        run_flow(browser, 1280, 800, "desktop-1280x800", grant_clipboard=False)
        browser.close()
    (OUT / "shared-text-sample.txt").write_text(share, encoding="utf-8")
    print(f"[saved] {OUT/'shared-text-sample.txt'}")
    print("[saved] ui-phone-390x844-answer.png / ui-phone-390x844-viewer.png")
    print("[saved] ui-desktop-1280x800-answer.png / ui-desktop-1280x800-viewer.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
