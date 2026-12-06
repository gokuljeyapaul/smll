"""Relative-deadline resolution (A06): a day word in a message resolves to an
absolute date against THAT message's sent time and timezone.

The committed convention (shared verbatim with the fixture gold - the unit test
test_s1_actions_gold asserts the two agree on every gold thread):

* ``Monday``..``Sunday``  -> the next occurrence strictly after the sent date
  (so "by Thursday" sent ON a Thursday means next week, never today);
* ``next <weekday>``      -> the occurrence in the following week;
* ``the <N>th``           -> the Nth of the sent month if still ahead, else of
  the next month.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime

from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow

WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
            "friday": 4, "saturday": 5, "sunday": 6}

_DAY_WORD = r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
# A deadline phrase is a "by/before <day>" (or "due ... by <day>") mention; the
# bare weekday alone ("offer ends Sunday") is NOT a deadline for the owner.
DEADLINE_RE = re.compile(
    rf"\b(?:by|before)\s+(?P<day>next\s+{_DAY_WORD}|the\s+\d{{1,2}}(?:st|nd|rd|th)?|{_DAY_WORD})\b",
    re.IGNORECASE)


def parse_sent(date_header: str) -> datetime | None:
    """Parse an RFC 2822 Date header; naive stamps are treated as UTC. Never raises."""
    try:
        dt = parsedate_to_datetime(date_header or "")
    except (TypeError, ValueError):
        return None
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def resolve_day_word(phrase: str, sent: datetime) -> date | None:
    """Resolve a day phrase against the sent datetime (in the message's timezone)."""
    p = " ".join(phrase.strip().lower().split())
    m = re.fullmatch(rf"(next\s+)?({_DAY_WORD})", p)
    if m:
        following_week = m.group(1) is not None
        weekday = WEEKDAYS[m.group(2)]
        cursor = sent.date() + timedelta(days=6 if following_week else 0)
        for _ in range(15):
            cursor += timedelta(days=1)
            if cursor.weekday() == weekday:
                return cursor
        return None
    m = re.fullmatch(r"the\s+(\d{1,2})(?:st|nd|rd|th)?", p)
    if m:
        n = int(m.group(1))
        if not 1 <= n <= 28:
            return None
        d = sent.date()
        same_month = date(d.year, d.month, n)
        return same_month if same_month > d else date(d.year + (d.month == 12), d.month % 12 + 1, n)
    return None


def resolve_deadline(text: str, date_header: str) -> str | None:
    """Find the first deadline phrase in `text` and resolve it against the sent
    time/timezone of the message carrying it. None when there is none."""
    sent = parse_sent(date_header)
    if sent is None:
        return None
    m = DEADLINE_RE.search(text or "")
    if m is None:
        return None
    resolved = resolve_day_word(m.group("day"), sent)
    return resolved.isoformat() if resolved is not None else None


def chronological(msgs: Sequence[ParsedMessage | MessageRow]) -> list[ParsedMessage | MessageRow]:
    """Messages in true sent-time order.

    The store orders rows by the RFC 2822 date STRING (weekday-first), which is
    not chronology; the S1 surfaces (the open request lives in the thread's LAST
    message) need the real order. Stable sort: unparseable dates keep their
    given relative order. The S0 triage path is untouched by design - its
    measured bench numbers bind to its own rendering."""
    return sorted(msgs, key=lambda m: parse_sent(m.date) or datetime.min.replace(tzinfo=UTC))
