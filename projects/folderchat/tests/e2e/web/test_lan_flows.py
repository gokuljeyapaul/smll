"""S1 web e2e (Playwright/Chromium) in `serve --lan` mode, phone-sized viewports.

The lan server indexes NO corpus: the only sources are the phone uploads, so
upload/delete/citation semantics are unambiguous (the same-named fixture files
also live in the corpus folder).

A26 (390x844): clicking a citation of a local file opens the server's own viewer
     at the cited page; the viewer refuses requests without the QR token and
     serves only files that are in the index.
A22 (360x800): with the QR token, uploading the fixture PDF + DOCX adds them to
     "Phone uploads" and a question about them is answered with citations;
     deleting one upload removes the file and its chunks; an upload without the
     token, of an unsupported type or over the size limit is refused with a
     specific message.
"""
import pathlib
import sqlite3

import pytest

from tests.helpers import http_post, make_page, multipart_body

QUESTION_PER_DIEM = "What is the per diem for Tier 1 cities?"


def _db_rows(srv, sql, args=()):
    conn = sqlite3.connect(str(srv.data_dir) + "/index.db")
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def _upload_row(srv, relpath):
    return _db_rows(srv, "SELECT f.id FROM files f JOIN sources s ON f.source_id=s.id "
                         "WHERE f.relpath=? AND s.kind='uploads'", (relpath,))


@pytest.fixture(scope="module")
def lan_env(lan_server_factory, pw_browser):
    srv = lan_server_factory(with_corpus=False)
    context, page = make_page(pw_browser, srv.base, (360, 800), token=srv.token,
                              grant_clipboard=True)
    # the UI's delete forms carry hx-confirm; the phone flow accepts it
    page.on("dialog", lambda dialog: dialog.accept())
    yield srv, page
    context.close()


def _ask(page, question, timeout_ms=180_000):
    # R2 thread UI: turns APPEND (the S1 detached-wait assumed the old
    # replace-swap and never resolves on a second ask). Wait for THIS ask's
    # own turn to complete and return that turn's text.
    before = page.locator("#answer-area > .turn").count()
    page.fill("#question", question)
    page.locator("#answer-settings summary").click()
    page.select_option("#mode", "auto")
    page.click("#ask-btn")
    page.wait_for_selector(f"#answer-area > .turn:nth-child({before + 1}) .result-block",
                           timeout=timeout_ms)
    return page.locator("#answer-area > .turn").nth(before).inner_text()


def _upload_via_api(srv, path, name):
    body, ctype = multipart_body("file", name, pathlib.Path(path).read_bytes())
    return http_post(srv.url("/upload", token=True), body, ctype,
                     headers={"X-Folderchat": "1"}, timeout=120)


def test_a22_phone_uploads_answerable_and_deletable(lan_env):
    srv, page = lan_env
    # R3 (S9): uploads live on their own screen (the ask page is the question
    # box and the answer, nothing else)
    page.goto(srv.url("/upload", token=True))
    # upload the fixture PDF and DOCX from the phone
    page.set_input_files("#upload-input", "fixtures/corpus/per_diem.pdf")
    page.click("#upload-btn")
    page.wait_for_selector("#uploads-area .upload-file:has-text('per_diem.pdf')", timeout=240_000)
    page.set_input_files("#upload-input", "fixtures/corpus/org_chart.docx")
    page.click("#upload-btn")
    page.wait_for_selector("#uploads-area .upload-file:has-text('org_chart.docx')", timeout=240_000)
    assert "Phone uploads" in page.inner_text("#uploads-area"), \
        "uploads must land in the 'Phone uploads' source (D11)"
    assert len(_upload_row(srv, "per_diem.pdf")) == 1 and len(_upload_row(srv, "org_chart.docx")) == 1, \
        "both uploads must be recorded in the uploads source"
    # a question about the upload is answered with citations
    page.goto(srv.url("/", token=True))
    blob = _ask(page, QUESTION_PER_DIEM)
    assert "per_diem.pdf" in blob, f"the uploaded PDF must be citable:\n{blob[:400]}"
    assert "[1]" in blob, "the answer must carry numbered citations"
    # deleting one upload removes the file and its chunks
    page.goto(srv.url("/upload", token=True))
    page.locator("#uploads-area .upload-file:has-text('org_chart.docx') .upload-delete").click()
    page.wait_for_selector("#uploads-area .upload-file:has-text('org_chart.docx')", state="detached")
    fid = _upload_row(srv, "org_chart.docx")
    assert not fid, "the deleted upload's files row must be gone"
    assert _db_rows(srv, "SELECT COUNT(*) FROM chunks WHERE file_id IN "
                        "(SELECT f.id FROM files f JOIN sources s ON f.source_id=s.id "
                        "WHERE f.relpath='org_chart.docx' AND s.kind='uploads')")[0][0] == 0, \
        "the deleted upload's chunks must be purged"
    assert not (srv.data_dir / "uploads" / "org_chart.docx").exists(), \
        "the deleted upload's file must be removed from disk (D11)"
    page.goto(srv.url("/", token=True))
    blob = _ask(page, "Who is the VP of Operations?")
    assert "org_chart.docx" not in blob, \
        f"a deleted upload must stop being cited:\n{blob[:400]}"


def test_a22_upload_refusals_are_specific(lan_env, tmp_path):
    srv, page = lan_env
    page.goto(srv.url("/upload", token=True))
    # unsupported type
    page.set_input_files("#upload-input", "fixtures/corpus/legacy_data.xyz")
    page.click("#upload-btn")
    page.wait_for_selector("#uploads-area .upload-flash:has-text('not .xyz')",
                           timeout=30_000)
    flash = page.inner_text("#uploads-area .upload-flash")
    assert "not .xyz" in flash, f"specific refusal missing:\n{flash}"
    # over the D12 size limit: a genuinely oversized sparse file (51 MB > 50 MB)
    big = tmp_path / "big51.txt"
    with open(big, "wb") as f:
        f.truncate(51 * 1024 * 1024)
    page.set_input_files("#upload-input", str(big))
    page.click("#upload-btn")
    page.wait_for_selector("#uploads-area .upload-flash:has-text('50 MB')", timeout=60_000)
    flash = page.inner_text("#uploads-area .upload-flash")
    assert "50 MB" in flash, f"specific size refusal missing:\n{flash}"


def test_a22_upload_without_token_refused(lan_server_factory, pw_browser):
    srv = lan_server_factory(with_corpus=False)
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


def test_a26_citation_opens_token_protected_viewer(lan_server_factory, pw_browser):
    srv = lan_server_factory(with_corpus=False)
    # make sure something is indexed (uploads are this server's only source).
    # R3 (S9): the upload confirmation is the personality's "Added <name>."
    # flash (the word "indexed" is internal — PERSONALITY §9); the indexing
    # itself is proven by the chunk row, STRONGER than the old copy check.
    status, body, _ = _upload_via_api(srv, "fixtures/corpus/per_diem.pdf", "per_diem.pdf")
    assert status == 200 and "added" in body.lower(), body[:200]
    assert _db_rows(srv, "SELECT COUNT(*) FROM chunks c "
                         "JOIN files f ON c.file_id=f.id "
                         "JOIN sources s ON f.source_id=s.id "
                         "WHERE s.kind='uploads'")[0][0] >= 1, \
        "the uploaded PDF must actually be indexed (chunk rows)"
    context, page = make_page(pw_browser, srv.base, (390, 844), token=srv.token)
    _ask(page, QUESTION_PER_DIEM)
    page.locator(".cite-link").first.click()
    page.wait_for_selector("#cited")
    assert page.url.startswith(srv.base + "/view/"), f"viewer URL wrong: {page.url}"
    meta = page.inner_text(".viewer-meta")
    assert "per_diem.pdf" in meta, f"the viewer must show the source file:\n{meta}"
    assert page.evaluate("document.scrollingElement.scrollWidth <= window.innerWidth")
    context.close()


def test_a26_viewer_refuses_no_token_and_unknown_chunks(lan_server_factory, pw_browser):
    srv = lan_server_factory(with_corpus=False)
    _upload_via_api(srv, "fixtures/corpus/per_diem.pdf", "per_diem.pdf")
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
    # R3 (S9): the refusal page is the personality's not_found copy — the
    # security contract is the 404 itself (only files still in the index are
    # served); the sentence states it in the owner's designed words.
    assert "viewer only shows files still in your folders" in page2.content().lower()
    context2.close()
