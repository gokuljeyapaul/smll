"""The reply-templates baseline - the plan's own named fallback ("reply
templates" in BUILD_PLAN 'The SLM showcase'): a scaffold reply built ONLY from
the thread's own spans. The greeting names the sender, the body quotes the last
message's ask verbatim, the sign-off is the owner - so reply-point coverage is
1.0 by construction and every sentence IS a thread span (faithfulness 1.0), the
honest ceiling the SLM has to beat by measurement (the S1 fairness shape).

D5: when the sender's language is NOT enabled the scaffold falls back to an
English greeting + the configured notice - visible, never silent."""
from __future__ import annotations

from collections.abc import Sequence

from inboxpilot.actions.dates import chronological
from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow
from inboxpilot.textutil import display_name


def _last_external(msgs: Sequence[ParsedMessage] | Sequence[MessageRow]) -> MessageRow | ParsedMessage:
    ordered = chronological(msgs)
    for m in reversed(ordered):
        body = (m.body or "").strip()
        if body:
            return m
    return ordered[-1]


def _first_name(sender: str) -> str:
    name = display_name(sender)
    if name:
        return name.split()[0]
    return "there"


def _ask_sentence(body: str) -> str:
    """The last message's question sentence (the span a reply must address)."""
    text = " ".join((body or "").split())
    for chunk in text.split("?"):
        chunk = chunk.strip()
        if len(chunk.split()) >= 4:
            if not chunk.endswith((".", "!", ":")):
                return chunk + "?"
            return chunk
    return text[:240]


def template_draft(msgs: Sequence[ParsedMessage] | Sequence[MessageRow],
                   owner_addr: str, owner_first: str = "Priya",
                   language_notice: str = "") -> str:  # noqa: ARG001
    """The span-scaffold reply (see the module docstring)."""
    if not msgs:
        return ""
    last = _last_external(msgs)
    ext_first = _first_name(last.sender or str(last.sender_addr or ""))
    if language_notice:
        return f"Hi {ext_first},\n\n{language_notice}\n\n{owner_first}"
    ask = _ask_sentence(last.body or "")
    return f"Hi {ext_first},\n\n{ask}\n\n{owner_first}"
