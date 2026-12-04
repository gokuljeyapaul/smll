"""S2 web e2e (Playwright/Chromium, phone 390x844, `serve --lan` + QR token).

A26's S2 clause: clicking a citation of a synced Drive file opens the
server's own token-protected viewer at the cited page. Plus the Drive surface
of the Sources page: the synced-folder offer, the hidden direct connection,
sync status, and the unshare-then-gone flow in the real browser.

At RED time the server starts (serve exists) but the Drive UI is missing, so
every page assertion fails behaviourally.
"""
from __future__ import annotations

import shutil

import pytest

from tests.conftest import DRIVE_MIRROR
from tests.helpers import cli_run, make_page, start_server, stop_server

QUESTION_PER_DIEM = "What is the per-diem meal reimbursement limit?"
QUESTION_ACME = "When does the ACME master services agreement renew?"


@pytest.fixture(scope="module")
def drive_lan_env(tmp_path_factory, pw_browser):
    data_dir = tmp_path_factory.mktemp("drive-lan") / "data"
    root = data_dir.parent / "GoogleDrive-fixture@example.com"
    shutil.copytree(DRIVE_MIRROR, root)
    r = cli_run(data_dir, ["drive", "add", str(root)])
    assert r.returncode == 0, f"drive add failed at fixture setup:\n{r.stdout}\n{r.stderr}"
    srv = start_server(data_dir, lan=True)
    context, page = make_page(pw_browser, srv.base, (390, 844), token=srv.token,
                              grant_clipboard=True)
    page.on("dialog", lambda dialog: dialog.accept())
    yield srv, page, root
    context.close()
    stop_server(srv)


def _ask(page, base, question, timeout_ms=240_000):
    page.goto(base + "/")
    # R2 thread UI: turns APPEND, and a fresh navigation restores the thread
    # from the transient spool — so the S1 detached-wait (which assumed the
    # old replace-swap) can never resolve. Scope the wait and the returned
    # text to THIS ask's own turn; the assertions' intent is unchanged (the
    # new answer's content).
    before = page.locator("#answer-area > .turn").count()
    page.fill("#question", question)
    page.locator("#answer-settings summary").click()
    page.select_option("#mode", "auto")
    page.click("#ask-btn")
    page.wait_for_selector(f"#answer-area > .turn:nth-child({before + 1}) .result-block",
                           timeout=timeout_ms)
    return page.locator("#answer-area > .turn").nth(before).inner_text()


def test_sources_shows_synced_source_and_hides_direct(drive_lan_env):
    srv, page, root = drive_lan_env
    page.goto(f"{srv.base}/sources")
    # the per-file listing lives in a collapsed <details>: expand it first
    page.click("details.drive-files summary")
    page.wait_for_selector("text=not indexed", timeout=10_000)
    body = page.locator("#sources-area").inner_text()
    assert "Google Drive (synced folder)" in body, body[:400]
    assert "Connect Drive directly" not in body, \
        "with no OAuth client config the direct option must be hidden (A25)"
    assert "Google-native file: connect Drive directly" in body, \
        "the Google-native notice must be visible in the listing (O03)"
    assert "notes.gdoc" in body, "the listed shortcut files must be visible"
    assert "contractor@example.com" not in body, "the untrusted email must never be shown"


def test_a26_citation_of_synced_drive_file_opens_viewer(drive_lan_env):
    srv, page, root = drive_lan_env
    _ask(page, srv.base, QUESTION_PER_DIEM)
    link = page.locator(".passage .cite-link").first
    file_label = link.inner_text()
    assert "expense_policy.md" in file_label, file_label
    link.click()
    page.wait_for_selector("#cited", timeout=30_000)
    # R3 (S9): where the file lives sits behind the viewer's disclosure
    # (PERSONALITY §8/§9) — open it, then assert the readable Drive location
    page.locator("main details.disclosure summary").last.click()
    assert "Google Drive › My Drive › Policies › expense_policy.md" in page.inner_text("body")


def test_share_text_uses_readable_drive_location(drive_lan_env):
    srv, page, root = drive_lan_env
    _ask(page, srv.base, QUESTION_PER_DIEM)
    share = page.locator("#share-text").inner_text()
    assert "Google Drive › My Drive › Policies › expense_policy.md" in share, share[:400]
    assert "file://" not in share, "a synced Drive file is not a machine-local file:// link"


def test_sync_unshare_then_gone_in_browser(drive_lan_env):
    srv, page, root = drive_lan_env
    before = _ask(page, srv.base, QUESTION_ACME)
    assert "acme_msa" in before, "precondition: the shared file is answerable"
    (root / "My Drive" / "Shared with me" / "acme_msa.md").unlink()
    page.goto(f"{srv.base}/sources")
    # R3 (S9): the kit buttons dropped the bespoke .sync-now class — the
    # accessible label is the stable anchor for the same action
    page.click('#sources-area button:has-text("Sync now")')
    page.wait_for_selector("text=purged 1", timeout=120_000)
    after = _ask(page, srv.base, QUESTION_ACME)
    assert "acme_msa" not in after, "the unshared file must never be cited again after sync"


def test_sync_status_shows_last_synced(drive_lan_env):
    srv, page, root = drive_lan_env
    page.goto(f"{srv.base}/sources")
    body = page.locator("#sources-area").inner_text()
    assert "last synced" in body.lower(), body[:500]
