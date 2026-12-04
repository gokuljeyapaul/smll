"""R2 chat-style thread UI (A28) — Playwright/Chromium against the real app.

The conversation renders as a message thread over the existing ask flow: the
SSE streaming and the citation machinery stay; each turn is a chat message
with its sources; the interpreted standalone question is visible on resolved
follow-ups; a refresh restores the thread; ending the conversation clears it.
Phone (390x844) and desktop (1280x800) per the O05 owner-visual row.
"""
from __future__ import annotations

import os
import pathlib
import re

import pytest

from tests.helpers import make_page

Q1 = "What is the travel reimbursement limit?"
FOLLOWUP = "and what about the 2024 one?"
RESOLVED = "What is the travel reimbursement limit for the 2024 one?"
OWNER_DIR = os.environ.get("FOLDERCHAT_CONV_OWNER_DIR", "")


def _ask_turn(page, question: str, mode: str = "auto", timeout_ms: int = 180_000) -> int:
    # R3 (S9): the answer-style choice sits behind the Answer settings
    # disclosure. The disclosure keeps its state across turns (nothing closes
    # it), so open it ONLY when #mode is not visible — an unconditional
    # summary click on turn 2 would CLOSE the still-open disclosure and hide
    # #mode. Disclosed alignment: the flow changed, not the assertions.
    if not page.locator("#mode").is_visible():
        page.locator("#answer-settings summary").click()
    """Ask one turn; return the index (0-based) of the turn article just added."""
    before = page.locator("#answer-area > .turn").count()
    page.fill("#question", question)
    page.select_option("#mode", mode)
    page.click("#ask-btn")
    page.wait_for_selector(f"#answer-area > .turn:nth-child({before + 1}) .result-block",
                           timeout=timeout_ms)
    return before


def _assert_no_horizontal_overflow(page):
    assert page.evaluate("document.scrollingElement.scrollWidth <= window.innerWidth"), \
        "horizontal overflow: the thread UI must fit the viewport without side-scroll (D10)"


def test_a28_thread_two_turns_resolve_cite_and_open_source(localhost_server_factory, pw_browser):
    srv = localhost_server_factory()
    context, page = make_page(pw_browser, srv.base, (1280, 800), grant_clipboard=True)
    try:
        turn1 = _ask_turn(page, Q1)
        assert "$500" in page.locator("#answer-area > .turn").nth(turn1).inner_text()
        # turn 2: the follow-up resolves via thread context BEFORE retrieval
        turn2 = _ask_turn(page, FOLLOWUP)
        t2 = page.locator("#answer-area > .turn").nth(turn2)
        blob = t2.inner_text()
        assert FOLLOWUP in blob, "the user's own follow-up wording must render"
        assert "Interpreted as" in blob, "the resolved standalone question must be visible"
        assert RESOLVED in blob, f"the exact resolved question must show:\n{blob[:400]}"
        assert "travel_policy_2024_archived.md" in blob, \
            f"turn 2 must cite the 2024 policy (resolved retrieval):\n{blob[:500]}"
        # each turn keeps the citation machinery: click turn 2's first citation
        link = t2.locator(".cite-link").first
        link.click()
        page.wait_for_selector("#cited")
        assert re.search(r"/view/\d+", page.url), f"the citation must open the viewer: {page.url}"
        assert "travel_policy_2024_archived.md" in page.inner_text(".viewer-meta")
        _assert_no_horizontal_overflow(page)
    finally:
        context.close()


def test_a28_refresh_restores_thread_and_end_wipes(localhost_server_factory, pw_browser):
    srv = localhost_server_factory()
    context, page = make_page(pw_browser, srv.base, (390, 844))
    try:
        _ask_turn(page, Q1)
        _ask_turn(page, FOLLOWUP)
        # a page refresh restores the whole thread from the transient spool
        page.reload()
        page.wait_for_selector("#answer-area > .turn", timeout=30_000)
        turns = page.locator("#answer-area > .turn")
        assert turns.count() >= 2, "the refreshed page must restore both turns"
        blob = page.locator("#answer-area").inner_text()
        assert Q1 in blob and FOLLOWUP in blob
        assert "Interpreted as" in blob, "the restored turns keep their resolved readings"
        _assert_no_horizontal_overflow(page)
        if OWNER_DIR:
            pathlib.Path(OWNER_DIR).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=os.path.join(OWNER_DIR, "thread-phone-390x844.png"),
                            full_page=True)
        # ending the conversation wipes the thread
        page.on("dialog", lambda dialog: dialog.accept())
        page.click("#end-btn")
        page.wait_for_selector(".flash", timeout=30_000)
        assert page.locator("#answer-area > .turn").count() == 0, \
            "the thread must be empty after ending the conversation"
        page.reload()
        page.wait_for_load_state()
        assert page.locator("#answer-area > .turn").count() == 0, \
            "the ended conversation must not come back after a refresh (wiped, A29)"
        _assert_no_horizontal_overflow(page)
        if OWNER_DIR:
            page.screenshot(path=os.path.join(OWNER_DIR, "wiped-phone-390x844.png"),
                            full_page=True)
    finally:
        context.close()


def test_a28_owner_desktop_screenshots(localhost_server_factory, pw_browser):
    """O05 owner artifacts: desktop screenshots of the thread mid-conversation
    (a passing run), only when the evidence dir is requested."""
    if not OWNER_DIR:
        pytest.skip("O05 screenshots are captured by the final evidence run "
                    "(FOLDERCHAT_CONV_OWNER_DIR)")
    srv = localhost_server_factory()
    context, page = make_page(pw_browser, srv.base, (1280, 800))
    try:
        _ask_turn(page, Q1)
        _ask_turn(page, FOLLOWUP)
        pathlib.Path(OWNER_DIR).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=os.path.join(OWNER_DIR, "thread-desktop-1280x800.png"),
                        full_page=True)
    finally:
        context.close()
