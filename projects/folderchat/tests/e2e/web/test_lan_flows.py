"""S1 web e2e (Playwright/Chromium) in `serve --lan` mode, phone-sized viewports.

A26 (390x844): clicking a citation of a local file opens the server's own viewer
     at the cited page; the viewer refuses requests without the QR token and
     serves only files that are in the index.
A22 (360x800): with the QR token, uploading a fixture PDF + DOCX adds them to
     "Phone uploads" and a question about them is answered with citations;
     deleting one upload removes the file and its chunks; an upload without the
     token, of an unsupported type or over the size limit is refused with a
     specific message.
"""
import re
import sqlite3

import pytest

from tests.helpers import make_page

QUESTION_PER_DIEM = "What is the per diem for Tier 1 cities?"


def _ask(page, question, timeout_ms=180_000):
    page.fill("#question", question)
    page.select_option("#mode", "auto")
    page.click("#ask-btn")
    page.wait_for_selector("#final .share-text", timeout=timeout_ms)
    return page.locator("#answer-area").inner_text()


def _db_rows(srv, sql, args=()):
    conn = sqlite3.connect(str(srv.data_dir) + "/index.db")
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


@pytest.fixture(scope="module")
def lan_page(lan_server_factory, pw_browser):
    srv = lan_server_factory()
    context, page = make_page(pw_browser, srv.base, (360, 800), token=srv.token,
                              grant_clipboard=True)
    yield srv, page
    context.close()


def test_a26_citation_opens_token_protected_viewer(lan_server_factory, pw_browser):
    srv = lan_server_factory()
    context, page = make_page(pw_browser, srv.base, (390, 844), token=srv.token)
    _ask(page, "What is the travel reimbursement limit?")
    page.locator(".cite-link").first.click()
    page.wait_for_selector("#cited")
    assert page.url.startswith(srv.base + "/view/"), f"viewer URL wrong: {page.url}"
    assert "p." in page.inner_text(".viewer-meta") or re.search(r"\.\w{2,4}\b",
                                                                page.inner_text(".viewer-meta")), \
        "the viewer must show the page/file anchor"
    assert page.evaluate("document.scrollingElement.scrollWidth <= window.innerWidth")
    context.close()


def test_a26_viewer_refuses_no_token_and_unknown_chunks(lan_server_factory, pw_browser):
    srv = lan_server_factory()
    # no token: the viewer itself is refused
    context, page = make_page(pw_browser, srv.base, (390, 844))
    resp = page.goto(srv.base + "/view/1")
    assert resp is not None and resp.status == 403, "the viewer must refuse tokenless requests"
    assert "token" in page.content().lower()
    context.close()
    # with the token, only indexed chunks are served
    context2, page2 = make_page(pw_browser, srv.base, (390, 844), token=srv.token)
    resp = page2.goto(srv.base + "/view/99999999")
    assert resp is not None and resp.status == 404, "a non-indexed chunk must 404"
    assert "not in the index" in page2.content().lower()
    context2.close()


def test_a22_phone_uploads_answerable_and_deletable(lan_page):
    srv, page = lan_page
    # upload the fixture PDF and DOCX from the phone
    page.set_input_files("#upload-input", "fixtures/corpus/per_diem.pdf")
    page.click("#upload-btn")
    page.wait_for_selector("#uploads-area .upload-file:has-text('per_diem.pdf')", timeout=120_000)
    page.set_input_files("#upload-input", "fixtures/corpus/org_chart.docx")
    page.click("#upload-btn")
    page.wait_for_selector("#uploads-area .upload-file:has-text('org_chart.docx')", timeout=120_000)
    assert "Phone uploads" in page.inner_text("#uploads-area"), \
        "uploads must land in the 'Phone uploads' source (D11)"
    rows = _db_rows(srv, "SELECT COUNT(*) FROM files WHERE relpath IN ('per_diem.pdf','org_chart.docx')")
    assert rows[0][0] == 2, "both uploads must be recorded in the index"
    # a question about the upload is answered with citations
    blob = _ask(page, QUESTION_PER_DIEM)
    assert "per_diem.pdf" in blob, f"the uploaded PDF must be citable:\n{blob[:400]}"
    assert "[1]" in blob, "the answer must carry numbered citations"
    # deleting one upload removes the file and its chunks
    page.locator("#uploads-area .upload-file:has-text('org_chart.docx') .upload-delete").click()
    page.wait_for_selector("#uploads-area .upload-file:has-text('org_chart.docx')", state="detached")
    assert _db_rows(srv, "SELECT COUNT(*) FROM chunks WHERE file_id IN "
                        "(SELECT id FROM files WHERE relpath='org_chart.docx')")[0][0] == 0, \
        "the deleted upload's chunks must be purged"
    assert not (srv.data_dir / "uploads" / "org_chart.docx").exists(), \
        "the deleted upload's file must be removed from disk (D11)"
    blob = _ask(page, "Who is the VP of Operations?")
    assert "org_chart.docx" not in blob, \
        f"a deleted upload must stop being cited:\n{blob[:400]}"


def test_a22_upload_refusals_are_specific(lan_page, tmp_path):
    srv, page = lan_page
    # unsupported type
    page.set_input_files("#upload-input", "fixtures/corpus/legacy_data.xyz")
    page.click("#upload-btn")
    page.wait_for_selector("#uploads-area .upload-flash", timeout=30_000)
    flash = page.inner_text("#uploads-area .upload-flash")
    assert "unsupported format: .xyz" in flash, f"specific refusal missing:\n{flash}"
    # over the D12 size limit: a genuinely oversized sparse file (51 MB > 50 MB)
    big = tmp_path / "big51.txt"
    with open(big, "wb") as f:
        f.truncate(51 * 1024 * 1024)
    page.set_input_files("#upload-input", str(big))
    page.click("#upload-btn")
    page.wait_for_selector("#uploads-area .upload-flash", timeout=60_000)
    flash = page.inner_text("#uploads-area .upload-flash")
    assert "too large" in flash and "50 MB" in flash, f"specific size refusal missing:\n{flash}"


def test_a22_upload_without_token_refused(lan_server_factory, pw_browser):
    srv = lan_server_factory()
    context = pw_browser.new_context(viewport={"width": 360, "height": 800}, is_mobile=True)
    resp = context.request.post(
        srv.base + "/upload",
        multipart={"file": {"name": "x.txt", "mimeType": "text/plain", "buffer": b"hi"}})
    assert resp.status == 403, f"a tokenless upload must be refused, got {resp.status}"
    page = context.new_page()
    r = page.goto(srv.base + "/")
    assert r is not None and r.status == 403
    assert "token" in page.content().lower(), "the refusal must say a token is required"
    context.close()
