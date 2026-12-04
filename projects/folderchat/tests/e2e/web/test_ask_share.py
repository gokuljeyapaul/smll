"""S1 web e2e (Playwright/Chromium): ask -> streamed citations -> open source -> share.

A08: asking shows the streamed answer with numbered citations; clicking one opens
     the source at the right page through the server's viewer.
A09: "Share answer" copies plain text (answer + quoted citations + links); the
     clipboard read back equals the rendered text.
A20: the whole flow works at 360x800, 390x844 and 1280x800 with no horizontal
     overflow and >= 44px touch targets.
"""
import re

import pytest

from tests.helpers import make_page

QUESTION = "What is the travel reimbursement limit?"
VIEWPORTS = [(360, 800), (390, 844), (1280, 800)]


def _ask(page, question=QUESTION, mode="auto", timeout_ms=180_000):
    # R3 (S9): the answer-style choice sits behind the Answer settings
    # disclosure — open it, choose, continue (the personality's quiet default)
    page.locator("#answer-settings summary").click()
    page.fill("#question", question)
    page.select_option("#mode", mode)
    page.click("#ask-btn")
    page.wait_for_selector("#final .share-text", state="attached", timeout=timeout_ms)
    return page.text_content("#share-text")


def _assert_no_horizontal_overflow(page):
    assert page.evaluate("document.scrollingElement.scrollWidth <= window.innerWidth"), \
        "horizontal overflow: the UI must fit the viewport without side-scroll (D10)"


def _assert_touch_targets(page, selectors):
    for sel in selectors:
        loc = page.locator(sel).first
        assert loc.count(), f"missing interactive element {sel}"
        box = loc.bounding_box()
        assert box, f"no box for {sel}"
        small = min(box["height"], box["width"])
        assert small >= 44, f"{sel} touch target {small:.0f}px < 44px: {box}"


def test_a08_ask_streamed_citations_open_source(localhost_server_factory, pw_browser):
    srv = localhost_server_factory()
    context, page = make_page(pw_browser, srv.base, (1280, 800), grant_clipboard=True)
    share = _ask(page)
    assert share and "file://" in share, "the streamed answer must end with shareable text"
    cards = page.locator("#passages .passage")
    assert cards.count() >= 1, "no passage cards rendered"
    first = cards.first.inner_text()
    assert "[1]" in first, f"passages must be numbered citations:\n{first}"
    blob = page.locator("#answer-area").inner_text()
    assert "$500" in blob, f"the gold value must surface in the streamed result:\n{blob[:400]}"
    page.locator(".cite-link").first.click()
    page.wait_for_selector("#cited")
    assert re.search(r"/view/\d+", page.url), f"the citation must open the server viewer: {page.url}"
    meta = page.inner_text(".viewer-meta")
    assert re.search(r"\.\w{2,4}\b", meta), f"the viewer must show the source file:\n{meta}"
    assert len(page.inner_text("#cited")) > 20, "the viewer must show the cited passage"
    _assert_no_horizontal_overflow(page)
    context.close()


def test_a09_share_copies_plain_text(localhost_server_factory, pw_browser):
    srv = localhost_server_factory()
    context, page = make_page(pw_browser, srv.base, (1280, 800), grant_clipboard=True)
    expected = _ask(page)
    assert "file://" in expected, f"share text must link the source file (D4):\n{expected[:300]}"
    assert "opens only on the machine running folderchat" in expected, \
        f"share text must flag local links (A10):\n{expected[:300]}"
    assert "[1]" in expected and '"' in expected, \
        f"share text must carry numbered quoted citations:\n{expected[:300]}"
    page.click("#share-btn")
    page.wait_for_timeout(400)
    clip = page.evaluate("navigator.clipboard.readText()")
    assert clip == expected, \
        f"clipboard != rendered share text:\n--- clip ---\n{clip}\n--- rendered ---\n{expected}"
    context.close()


@pytest.mark.parametrize("viewport", VIEWPORTS, ids=["360x800", "390x844", "1280x800"])
def test_a20_full_flow_viewport_matrix(localhost_server_factory, pw_browser, viewport):
    srv = localhost_server_factory()
    context, page = make_page(pw_browser, srv.base, viewport, grant_clipboard=True)
    _assert_no_horizontal_overflow(page)
    _assert_touch_targets(page, ["#ask-btn", "nav a"])
    expected = _ask(page)  # ask -> streamed answer
    assert expected.strip(), "empty share text"
    _assert_touch_targets(page, ["#share-btn", ".cite-link"])
    page.click("#share-btn")  # share
    page.wait_for_timeout(400)
    assert page.evaluate("navigator.clipboard.readText()") == expected
    page.locator(".cite-link").first.click()  # open the source at its page
    page.wait_for_selector("#cited")
    _assert_no_horizontal_overflow(page)
    context.close()
