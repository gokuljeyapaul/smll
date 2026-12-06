"""The extractive summary baseline - the plan's own named fallback ("rules +
extractive summaries ship by default"): the subject plus each message's lead
sentence, attributed to its sender. Every sentence IS a message span, so summary
faithfulness is 1.0 by construction and the gold key facts drawn from those
spans are all covered - the honest ceiling the SLM has to beat by measurement."""
from __future__ import annotations

from collections.abc import Sequence

from inboxpilot.actions.dates import chronological
from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow
from inboxpilot.textutil import display_name, first_sentence


def extractive_summary(msgs: Sequence[ParsedMessage] | Sequence[MessageRow],
                       owner_addr: str) -> str:  # noqa: ARG001 - symmetric engine signature
    """Subject + per-message lead sentences with who-said-what attribution, in
    true chronological order (the S1 engine convention)."""
    if not msgs:
        return ""
    ordered = chronological(msgs)
    lines: list[str] = []
    subject = (ordered[0].subject or ordered[-1].subject or "").strip()
    if subject:
        lines.append(subject)
    for m in ordered:
        lead = first_sentence(m.body or "")
        if not lead:
            continue
        name = display_name(m.sender) or m.sender_addr
        lines.append(f"{name}: {lead}")
    return "\n".join(lines)
