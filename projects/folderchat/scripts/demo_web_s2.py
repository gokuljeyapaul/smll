#!/usr/bin/env python3
"""S2 demo driver: the issue #95 observable result, in a real Chromium browser
at phone size, producing the O03 owner-visual artifacts.

Flow (all against a real `folderchat serve` with the synced mirror indexed):
  1. Sources page: the synced Drive folder is offered and present
     ("Google Drive (synced folder)"); the direct-connection option is hidden
     without the owner's OAuth client config (A25); the Google-native
     "connect Drive directly" notice is visible in the file listing.
  2. Ask across local + Drive files; a synced Drive citation opens the
     token-protected viewer; the share text uses the readable Drive location.
  3. Sync status ("Last synced", Sync now).
  4. Unshare-then-gone: the shared file is removed upstream (the fixture copy
     loses it, which is exactly what Drive for desktop does on an unshare),
     Sync now runs, and the file is gone from the source and never cited.
     Plus the one-page "try it on your own Drive for desktop folder" checklist.

Env: FOLDERCHAT_DEMO_BASE (required), FOLDERCHAT_DEMO_OUT (default
docs/evidence/S2/owner), FOLDERCHAT_DEMO_MIRROR (the mirrored folder the
demo server indexed; the driver deletes the shared file from it).
"""
from __future__ import annotations

import os
import pathlib
import sys

from playwright.sync_api import sync_playwright

BASE = os.environ.get("FOLDERCHAT_DEMO_BASE") or sys.exit("FOLDERCHAT_DEMO_BASE not set")
OUT = pathlib.Path(os.environ.get("FOLDERCHAT_DEMO_OUT") or "docs/evidence/S2/owner")
MIRROR = pathlib.Path(os.environ.get("FOLDERCHAT_DEMO_MIRROR") or
                      "fixtures/drive_synced/mirror/GoogleDrive-fixture@example.com")
QUESTION_DRIVE = "What is the per-diem meal reimbursement limit?"
QUESTION_ACME = "When does the ACME master services agreement renew?"


def _open_answer_settings(page) -> None:
    """R3 (S9): the answer-style choice sits behind the Answer settings
    disclosure. It keeps its state across turns, so open it only when #mode
    is not visible — an unconditional summary click would CLOSE it."""
    if not page.locator("#mode").is_visible():
        page.locator("#answer-settings summary").click()

CHECKLIST = """# Try it on your own Drive for desktop folder (one page)

This build of folderchat reads your Google Drive through Google's own
"Drive for desktop" app — the folder it already mirrors onto your disk.
No sign-in, no setup, nothing leaves your machine.

1. Install and sign in to **Google Drive for desktop** on your computer
   (https://www.google.com/drive/download/). Give it a minute to mirror.
2. In Drive for desktop settings, make sure **"Mirror all files"** (or at
   least the folders you want) is enabled.
3. Find the mirrored folder on your disk:
   - macOS: `~/Library/CloudStorage/GoogleDrive-<your account>/`
   - Windows: the Drive for desktop drive letter (e.g. `G:\\My Drive`)
4. Run:
   - `folderchat drive detect` — folderchat should find it by itself; if it
     prints nothing, pass the path by hand in step 5.
   - `folderchat drive add` — or `folderchat drive add <path>`.
   - Google Docs / Sheets / Slides appear in the mirror only as
     `.gdoc`/`.gsheet`/`.gslides` placeholders: they are LISTED with the
     reason "Google-native file: connect Drive directly to index its text"
     and never indexed empty. Their account email is never read.
5. Or use the web UI: `folderchat serve`, open http://127.0.0.1:8321/sources,
   and use the quiet "Add folder" button on the Google Drive card.
6. Ask something about your files:
   - `folderchat ask "your question"` or in the web UI.
   - Citations of synced Drive files show a readable location like
     "Google Drive › My Drive › Policies › travel.pdf, p. 3" — the mirrored
     folder does not expose per-file Drive links.
7. Test that sharing is respected: remove a shared file's access in Drive
   (or delete it there). Drive for desktop removes it from the mirror the
   next time it syncs; then in folderchat click **Sync now** (or
   `folderchat drive sync`). The file leaves the index and is never cited
   again — the demo screenshots `unshare-*.png` show exactly this.
8. Optional direct connection: without the owner's OAuth client config
   (`FOLDERCHAT_GOOGLE_CLIENT_SECRETS`) the "sign in directly" option stays
   hidden and the synced folder remains the way in. The adapter itself is
   proven against recorded Drive API fixtures (see docs/evidence/S2).

Checklist for the owner (O03): adding the synced Drive folder is clear, it
works on your real Drive for desktop folder, and sharing is respected.
"""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    mirror = pathlib.Path(MIRROR)
    if not mirror.is_absolute():
        mirror = pathlib.Path.cwd() / mirror
    assert mirror.is_dir(), f"the mirrored fixture folder is missing: {mirror}"
    acme = mirror / "My Drive" / "Shared with me" / "acme_msa.md"

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(viewport={"width": 390, "height": 844},
                                      is_mobile=True, has_touch=True)
        page = context.new_page()
        page.on("dialog", lambda dialog: dialog.accept())

        # 1. the sources page: synced offer + hidden direct + native notice
        page.goto(BASE + "/sources")
        page.wait_for_selector("text=Google Drive (synced folder)", timeout=30_000)
        # the per-file listing lives in a collapsed <details>: expand it first
        page.click("details.drive-files summary")
        page.wait_for_selector("text=not indexed", timeout=10_000)
        body = page.inner_text("#sources-area") + page.inner_text("#drive-area")
        # R3 (S9): the synced-folder offer is the personality's Drive card —
        # its zero-setup sentence (the old "Add your Google Drive (synced
        # folder)" button label is now the quiet "Add folder" kit button)
        assert "folderchat reads the folder your Drive for desktop app " \
            "keeps on this machine" in body
        assert "Connect directly" not in body, \
            "the direct option must be hidden without the client config"
        assert "Google-native file: connect Drive directly" in body
        assert "contractor@example.com" not in body
        page.screenshot(path=str(OUT / "sources-synced-folder.png"), full_page=True)
        page.screenshot(path=str(OUT / "google-native-connect-directly-notice.png"),
                        full_page=True)
        print("[sources] synced offer present, direct hidden, Google-native notice shown")

        # 2. ask across local + Drive; citation -> viewer; share text
        page.goto(BASE + "/")
        page.fill("#question", QUESTION_DRIVE)
        # R3 (S9): the quiet "Quotes first" default (auto resolves to the
        # measured passages default; the old explicit "passages" option is
        # gone from the designed Answer settings)
        _open_answer_settings(page)
        page.select_option("#mode", "auto")
        page.click("#ask-btn")
        page.wait_for_selector("#final .share-text", state="attached", timeout=240_000)
        share = page.inner_text("#share-text")
        assert "Google Drive › My Drive › Policies › expense_policy.md" in share, share[:300]
        # local corpus hits may carry machine-only file:// links (that is D4),
        # but the SYNCED DRIVE citation itself must use the readable location
        lines = share.splitlines()
        for i, ln in enumerate(lines):
            if ln.startswith("[") and "Google Drive ›" in ln:
                assert not lines[i + 1].lstrip().startswith("file://"), \
                    f"a synced Drive file must not carry a machine-local link: {ln}"
        page.screenshot(path=str(OUT / "ask-drive-citation.png"), full_page=True)
        page.locator(".passage .cite-link").first.click()
        page.wait_for_selector("#cited", timeout=30_000)
        # R3 (S9): where the file lives sits behind the viewer's disclosure
        # (PERSONALITY §8/§9) — open it for the readable Drive location
        page.locator("main details.disclosure summary").last.click()
        assert "Google Drive › My Drive › Policies › expense_policy.md" in page.inner_text("body")
        page.screenshot(path=str(OUT / "viewer-synced-drive-file.png"), full_page=True)
        print("[ask] Drive file cited; viewer shows the readable Drive location")

        # the ACME shared file is answerable BEFORE the unshare
        page.goto(BASE + "/")
        # R2 thread UI: turns append and a navigation restores the thread from
        # the transient spool — wait for THIS ask's own turn and scope the
        # read to it (#final ids repeat per turn)
        before_count = page.locator("#answer-area > .turn").count()
        page.fill("#question", QUESTION_ACME)
        _open_answer_settings(page)
        page.select_option("#mode", "auto")
        page.click("#ask-btn")
        page.wait_for_selector(
            f"#answer-area > .turn:nth-child({before_count + 1}) .result-block",
            timeout=240_000)
        before = page.locator("#answer-area > .turn").nth(before_count).inner_text()
        assert "acme_msa" in before, "precondition: the shared file is answerable"
        page.screenshot(path=str(OUT / "unshare-before-cited.png"), full_page=True)

        # 3+4. unshare-then-gone: the file vanishes upstream -> Sync now -> gone
        assert acme.is_file()
        acme.unlink()  # what Drive for desktop does in the mirror on an upstream unshare
        page.goto(BASE + "/sources")
        # R3 (S9): the kit buttons dropped the bespoke .sync-now class — the
        # accessible label is the stable anchor for the same action
        page.wait_for_selector('button:has-text("Sync now")', timeout=30_000)
        page.screenshot(path=str(OUT / "sync-status.png"), full_page=True)
        page.click('button:has-text("Sync now")')
        page.wait_for_selector("text=purged 1", timeout=180_000)
        page.wait_for_selector("text=Last synced", timeout=30_000)
        page.screenshot(path=str(OUT / "unshare-after-sync.png"), full_page=True)
        after_sources = page.inner_text("#sources-area")
        assert "acme_msa" not in after_sources

        page.goto(BASE + "/")
        after_count = page.locator("#answer-area > .turn").count()
        page.fill("#question", QUESTION_ACME)
        _open_answer_settings(page)
        page.select_option("#mode", "auto")
        page.click("#ask-btn")
        page.wait_for_selector(
            f"#answer-area > .turn:nth-child({after_count + 1}) .result-block",
            timeout=240_000)
        after = page.locator("#answer-area > .turn").nth(after_count).inner_text()
        assert "acme_msa" not in after, "the unshared file must never be cited again"
        page.screenshot(path=str(OUT / "unshare-after-never-cited.png"), full_page=True)
        print("[unshare] purged on sync, never cited again")

        browser.close()

    (OUT / "try-it-on-your-drive.md").write_text(CHECKLIST, encoding="utf-8")
    (OUT / "shared-text-sample.txt").write_text(share, encoding="utf-8")
    print(f"[saved] {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
