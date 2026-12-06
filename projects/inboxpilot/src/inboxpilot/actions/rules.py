"""The rules/extractive actions+deadlines baseline (A06): the open request of a
thread lives in its LAST message - older asks are history. A direct question to
the owner becomes a ``reply`` action; a directive becomes a ``task`` with the
deadline resolved against the message's sent time and timezone (dates.py). No
model, no network: the classic baseline the SLM has to beat by measurement."""
from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from inboxpilot.actions.dates import chronological, resolve_deadline
from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow
from inboxpilot.textutil import first_sentence

QUESTION_RE = re.compile(r"\?")
QUESTION_TO_OWNER_RE = re.compile(
    r"\b(could you|can you|what do you|do you have|would you|any thoughts|quick question)\b",
    re.IGNORECASE)
DIRECTIVE_RE = re.compile(
    r"\b(please|could you|can you|need you|must|reminder|due|submit|sign|review|send over)\b",
    re.IGNORECASE)


def extract_actions(msgs: Sequence[ParsedMessage] | Sequence[MessageRow],
                    owner_addr: str) -> list[dict[str, Any]]:
    """The open actions of one thread from its LAST message (UC06), in true
    chronological order."""
    if not msgs:
        return []
    last = chronological(msgs)[-1]
    # the store keeps 'Name <addr>' in sender_addr (the S0 parsing convention);
    # the owner check mirrors the S0 rules baseline's substring match.
    if owner_addr.lower() in (last.sender_addr or "").lower():
        return []  # the thread ends with the owner's own words: nothing is asked of them
    body = last.body or ""
    deadline = resolve_deadline(body, last.date)
    if QUESTION_RE.search(body) and QUESTION_TO_OWNER_RE.search(body):
        return [{"kind": "reply", "task": first_sentence(body), "deadline": deadline,
                 "source_message_id": last.message_id}]
    if DIRECTIVE_RE.search(body):
        return [{"kind": "task", "task": first_sentence(body), "deadline": deadline,
                 "source_message_id": last.message_id}]
    return []
