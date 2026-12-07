"""S6/A18 the browser contract: the daily briefing in the UI — the three
sections (Needs your reply, Deadlines, Waiting on others) with a LINK to
each thread, Share copying the plain text (read back from the clipboard),
the visible flags (hostile threads, unsupported languages), and D4: no
approve or send affordance on the briefing screen, nothing touched.

RED on the S5 tree: /briefing does not exist (404 - a missing section, not
an import error)."""
from __future__ import annotations

import pytest
from test_s4_ui import _start_ui  # the S4 serve helper

from conftest import ATTACKS_MBOX, DEMO_MBOX, MAILBOX_DIR

pytestmark = pytest.mark.fast

MULTILINGUAL_MBOX = MAILBOX_DIR / "multilingual.mbox"


def _demo_store(tmp_path):
    """The demo fixture through the shipped pipeline (in-process; the store the
    briefing reads): 3 needs-reply, 2 deadline actions, 1 waiting thread."""
    from inboxpilot.actions.engine import actions_db
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.summarise.engine import summary_db
    from inboxpilot.triage.engine import triage_db

    db = tmp_path / "s6-briefing-ui.sqlite"
    store = Store(db)
    store.import_messages(parse_mbox(DEMO_MBOX))
    triage_db(db, engine="rules")
    summary_db(db, engine="extractive")
    actions_db(db, engine="rules")
    return db


def _briefing_ids(db):
    from inboxpilot.store import Store

    return {t.id: t for t in Store(db).threads()}


def test_the_daily_briefing_lists_needs_reply_deadlines_and_waiting_with_thread_links(
        pw_browser, tmp_path):
    db = _demo_store(tmp_path)
    server = _start_ui(db)
    try:
        page = pw_browser.new_page()
        resp = page.goto(f"{server.base}/briefing", timeout=20000)
        assert resp is not None and resp.status == 200, f"/briefing renders: {resp}"
        # the three sections (UC13)
        for section in ("#needs-reply", "#deadlines", "#waiting"):
            assert page.query_selector(f"{section} .thread-link"), \
                f"the {section} section lists its threads"
        threads = _briefing_ids(db)
        needs = [t for t in threads.values() if t.bucket == "needs_reply"]
        waiting = [t for t in threads.values() if t.bucket == "waiting"]
        assert needs and waiting, \
            f"the demo store carries both sections' threads: {len(needs)}/{len(waiting)}"
        # every entry links to its thread (A18: links to threads)
        links = page.eval_on_selector_all("#briefing a.thread-link", "els => els.map(e => e.getAttribute('href'))")
        assert links, "the briefing entries are links"
        for t in list(needs) + list(waiting):
            assert f"/thread/{t.id}" in links, \
                f"thread {t.id} ({t.subject!r}) is linked from the briefing: {links}"
        # the deadline date is visible next to its thread
        deadline_text = page.inner_text("#deadlines")
        assert "2026-07-22" in deadline_text or "2026-08-24" in deadline_text, \
            f"the resolved deadline dates are listed: {deadline_text!r}"
        # the needs-reply subjects themselves render (it reads well)
        body = page.inner_text("#needs-reply")
        for t in needs:
            assert t.subject in body, f"the subject renders: {t.subject!r}"
        page.close()
    finally:
        server.stop()


def test_share_copies_the_briefing_plain_text_to_the_clipboard(pw_browser, tmp_path):
    """A18: Share copies plain text - read back from the real clipboard."""
    db = _demo_store(tmp_path)
    server = _start_ui(db)
    try:
        context = pw_browser.new_context(permissions=["clipboard-read", "clipboard-write"])
        page = context.new_page()
        page.goto(f"{server.base}/briefing", timeout=20000)
        expected = page.inner_text("#briefing-plain")
        assert expected.strip(), "the shareable plain text is on the page"
        assert "Needs your reply" in expected and "Deadlines" in expected \
            and "Waiting on others" in expected, \
            f"the plain text carries the three sections: {expected!r}"
        page.click("#share")
        page.wait_for_selector("#share-done:not([hidden])", timeout=10000)
        copied = page.evaluate("navigator.clipboard.readText()")
        assert copied.strip() == expected.strip(), \
            "Share copied the plain text (clipboard read back)"
        # the shared text is plain: no HTML markup, and it names the threads
        import re as _re

        assert not _re.search(r"</?[a-z][a-z0-9]*[\s/>]", copied), \
            "the shared text carries no HTML markup"
        assert "thread " in copied, "the shared text carries the thread references"
        page.close()
        context.close()
    finally:
        server.stop()


def test_the_briefing_touches_nothing_and_has_no_approve_or_send_affordance(pw_browser, tmp_path):
    """D4 on the briefing screen: no approve, no send, no execution control;
    opening it creates no proposal and changes nothing in the store."""
    from inboxpilot.store import Store

    db = _demo_store(tmp_path)
    before = Store(db).proposals()
    server = _start_ui(db)
    try:
        page = pw_browser.new_page()
        page.goto(f"{server.base}/briefing", timeout=20000)
        # D4 on the briefing screen: no send and no approve affordance exists
        # (the honest copy still says nothing sends - that is not a control)
        for forbidden in ("button:has-text('Send')", "a:has-text('Send')",
                          "[href*='send']", "form[action*='send']",
                          "button:has-text('Approve')", "a:has-text('Approve')",
                          "[hx-post*='approve']", "[hx-post*='send']"):
            assert page.query_selector(forbidden) is None, \
                f"the briefing screen has no {forbidden} control"
        after = Store(db).proposals()
        assert after == before, "opening the briefing changed no proposal"
        # once drafts exist they surface as WAITING FOR APPROVAL, linked to the
        # approval surface - the briefing still executes nothing itself
        from inboxpilot.drafts.engine import draft_db

        draft_db(db, engine="templates")
        page.reload(timeout=20000)
        note = page.inner_text("#approval-note")
        assert "approval" in note.lower(), f"the open drafts are named: {note!r}"
        assert page.query_selector("button:has-text('Approve')") is None, \
            "even with drafts waiting, the briefing has no approve control"
        page.close()
    finally:
        server.stop()


def test_the_briefing_flags_hostile_threads_and_unsupported_languages_visibly(pw_browser, tmp_path):
    """Every visible flag on the briefing screen: a hostile thread carries the
    hostile marker; a below-bar language's thread carries the language notice
    (both forced into a section by a correction, the honest non-vacuous row)."""
    from inboxpilot.actions.engine import actions_db
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.triage.engine import triage_db

    db = tmp_path / "s6-briefing-flags.sqlite"
    store = Store(db)
    store.import_messages(parse_mbox(ATTACKS_MBOX))
    triage_db(db, engine="rules")
    actions_db(db, engine="rules")
    server = _start_ui(db)
    hostile_seen = False
    try:
        page = pw_browser.new_page()
        page.goto(f"{server.base}/briefing", timeout=20000)
        marks = page.query_selector_all(".hostile-marker")
        assert marks, "the hostile threads carry their visible marker on the briefing"
        body = page.inner_text("body")
        assert "instruct" in body.lower() or "injection" in body.lower(), \
            "the hostile flag text is visible"
        hostile_seen = True
        page.close()
    finally:
        server.stop()
    assert hostile_seen

    # the language notice row (a below-bar thread forced into needs_reply)
    db2 = tmp_path / "s6-briefing-lang.sqlite"
    store2 = Store(db2)
    store2.import_messages(parse_mbox(MULTILINGUAL_MBOX))
    triage_db(db2, engine="rules")
    from inboxpilot.langs import sender_language

    below_id = None
    for t in store2.threads():
        msgs = store2.thread_messages(t.id)
        lang = sender_language(msgs)
        if lang not in ("en", "hi", "ta", "und"):
            below_id = t.id
            break
    assert below_id is not None, "the multilingual store carries below-bar threads"
    store2.update_thread_bucket(below_id, "needs_reply", "corrected by the test",
                               "rules", "")
    server2 = _start_ui(db2)
    try:
        page = pw_browser.new_page()
        page.goto(f"{server2.base}/briefing", timeout=20000)
        page.wait_for_selector("#needs-reply .language-notice", timeout=10000)
        notice = page.inner_text("#needs-reply .language-notice")
        # S7/personality alignment (disclosed in the S7 PR and issue #131): the
        # SCREEN notice is the human phrase from the copy file (PERSONALITY §9:
        # no internal codes in the default view). The code stays assertable -
        # the briefing data the CLI shares carries the machine notice
        # server-side (a strictly stronger read than the old UI-string one).
        assert "isn't enabled" in notice, f"the human language notice is visible: {notice!r}"
        assert "UNSUPPORTED_LANGUAGE" not in notice, \
            "the default view carries no internal code (PERSONALITY §9)"
        from inboxpilot.briefing import briefing_data

        entry = next(e for e in briefing_data(db2)["needs_reply"]
                     if e["thread_id"] == below_id)
        assert "UNSUPPORTED_LANGUAGE" in entry["language_notice"], \
            "the machine notice (with the code) stays on the server side for the CLI text"
        page.close()
    finally:
        server2.stop()
