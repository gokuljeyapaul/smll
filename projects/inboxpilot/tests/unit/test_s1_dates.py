"""S1 unit: relative-date resolution (A06's "dates resolved against the message's
sent time and timezone"). The rules are the committed product convention, shared
with the fixture gold (test_s1_actions_gold asserts the gold agrees)."""
from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

pytestmark = pytest.mark.fast


def test_plain_weekday_is_the_next_occurrence_strictly_after():
    from inboxpilot.actions.dates import resolve_day_word

    sent = datetime(2026, 7, 10, 9, 30, tzinfo=UTC)  # a Friday
    assert sent.weekday() == 4
    assert resolve_day_word("Monday", sent) == date(2026, 7, 13)
    assert resolve_day_word("Thursday", sent) == date(2026, 7, 16)
    assert resolve_day_word("Friday", sent) == date(2026, 7, 17)  # strictly after, never today


def test_next_weekday_is_the_following_week():
    from inboxpilot.actions.dates import resolve_day_word

    sent = datetime(2026, 7, 10, 9, 30, tzinfo=UTC)  # a Friday
    assert resolve_day_word("next Monday", sent) == date(2026, 7, 20)  # Monday of next week
    assert resolve_day_word("next Friday", sent) == date(2026, 7, 17)  # Friday of next week


def test_the_15th_resolves_this_month_or_next():
    from inboxpilot.actions.dates import resolve_day_word

    assert resolve_day_word("the 15th", datetime(2026, 7, 10, tzinfo=UTC)) == date(2026, 7, 15)
    assert resolve_day_word("the 15th", datetime(2026, 7, 20, tzinfo=UTC)) == date(2026, 8, 15)


def test_resolve_deadline_from_text_and_rfc2822_header():
    from inboxpilot.actions.dates import resolve_deadline

    sent = "Fri, 10 Jul 2026 09:30:00 +0000"
    assert resolve_deadline("please submit the expense report by Thursday", sent) == "2026-07-16"
    assert resolve_deadline("the signed agreement is due to us by next Monday;", sent) == "2026-07-20"
    assert resolve_deadline("please upload the files before the 15th 5pm", sent) == "2026-07-15"
    assert resolve_deadline("we're waiting on the vendor's response", sent) is None
    # timezone-aware: the header's own offset is respected when resolving
    sent_plus2 = "Fri, 10 Jul 2026 23:30:00 +0200"
    assert resolve_deadline("by the 15th", sent_plus2) == "2026-07-15"


def test_unknown_day_word_resolves_to_none():
    from inboxpilot.actions.dates import resolve_day_word

    assert resolve_day_word("someday", datetime(2026, 7, 10, tzinfo=UTC)) is None
