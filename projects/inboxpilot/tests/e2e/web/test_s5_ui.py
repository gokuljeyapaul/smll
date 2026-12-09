"""S5/A17 the browser contract: the language surface is VISIBLE in the UI.
An enabled language's thread shows its native draft; a below-bar language's
thread shows the English draft WITH the configured notice (never a silent
fallback).

RED on the S4 tree: the fixture does not exist and the thread screen has no
language notice."""
from __future__ import annotations

import json

import pytest
from test_s4_ui import _start_ui  # the S4 serve helper

from conftest import MAILBOX_DIR

pytestmark = pytest.mark.fast

MULTILINGUAL_MBOX = MAILBOX_DIR / "multilingual.mbox"


@pytest.fixture
def s5_db(tmp_path):
    assert MULTILINGUAL_MBOX.is_file(), \
        "the multilingual fixture is committed (RED on the missing behaviour)"
    from inboxpilot.drafts.engine import draft_db
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.triage.engine import triage_db

    db = tmp_path / "s5-ui.sqlite"
    store = Store(db)
    store.import_messages(parse_mbox(MULTILINGUAL_MBOX))
    triage_db(db, engine="rules")
    draft_db(db, engine="templates")
    return db


def _thread_ids(db):
    gold = json.loads((MAILBOX_DIR / "gold" / "multilingual.json").read_text(encoding="utf-8"))
    from inboxpilot.store import Store

    store = Store(db)
    by_root = {t.root_message_id: t.id for t in store.threads()}
    return {g["root_message_id"]: by_root[g["root_message_id"]] for g in gold["threads"]
            if g["root_message_id"] in by_root}


def test_the_language_notice_is_visible_in_the_thread_ui(pw_browser, s5_db):
    server = _start_ui(s5_db)
    try:
        paths = _thread_ids(s5_db)
        gold = json.loads((MAILBOX_DIR / "gold" / "multilingual.json").read_text(encoding="utf-8"))
        # a below-bar language's thread: the language notice is VISIBLE on the
        # thread screen (whether or not a draft exists - never a silent fallback)
        below = next(g for g in gold["threads"]
                     if g["language"] in ("te", "bn", "mr", "kn", "ml", "gu")
                     and g["root_message_id"] in paths)
        page = pw_browser.new_page()
        page.goto(f"{server.base}/thread/{paths[below['root_message_id']]}")
        page.wait_for_selector("#language-notice", timeout=15000)
        body = page.inner_text("#language-notice")
        assert "isn't enabled" in body or "UNSUPPORTED_LANGUAGE" in body, \
            f"the language notice is visible on the thread screen: {body!r}"
        # an enabled Hindi needs-reply thread: the native draft, no notice
        hi = next(g for g in gold["threads"]
                  if g["language"] == "hi" and g["bucket"] == "needs_reply"
                  and g["root_message_id"] in paths)
        page.goto(f"{server.base}/thread/{paths[hi['root_message_id']]}")
        # I149: the view proposes nothing; the explicit POST drafts the reply
        page.click("#propose-draft")
        page.wait_for_selector("#draft-text", timeout=15000)
        draft_text = page.input_value("#draft-text")
        assert any("\u0900" <= ch <= "\u097F" for ch in draft_text), \
            f"the Hindi draft shows decoded (never RFC2047/base64): {draft_text!r}"
        body = page.inner_text("#draft-box")
        assert "isn't enabled" not in body, "an enabled language carries no notice"
        assert not page.query_selector("#language-notice"), \
            "an enabled language thread carries no language notice"
        page.close()
    finally:
        server.stop()
