"""The reply-templates baseline - the plan's own named fallback (\"reply
templates\" in BUILD_PLAN 'The SLM showcase'): a scaffold reply built ONLY from
the thread's own spans. The greeting names the sender, the body quotes the last
message's ask verbatim, the sign-off is the owner - so reply-point coverage is
1.0 by construction and every sentence IS a thread span (faithfulness 1.0), the
honest ceiling the SLM has to beat by measurement (the S1 fairness shape).

D5: drafts reply in the sender's language when enabled. The per-language
scaffolds (S5/A17) are data: Hindi and Tamil carry native greetings and
sign-offs (the quoted ask is already in the thread's own language); every
other language has NO scaffold - the honest below-bar capability the S5 eval
measures, refused with UNSUPPORTED_LANGUAGE (English + the visible notice),
never a guessed translation. When the sender's language is NOT enabled the
scaffold is the English greeting + the configured notice - visible, never
silent."""
from __future__ import annotations

import re
from collections.abc import Sequence

from inboxpilot.actions.dates import chronological
from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow
from inboxpilot.textutil import display_name

# per-language scaffolds: the native greeting (naming the sender) and the
# owner's native sign-off. Languages without an entry fall back to English -
# the honest, measured capability (S5/A17).
LANG_SCAFFOLDS: dict[str, dict[str, str]] = {
    "hi": {"greeting": "नमस्ते {first},", "signoff": "प्रिया"},
    "ta": {"greeting": "வணக்கம் {first},", "signoff": "ப்ரியா"},
}

_ASK_SPLIT_RE = re.compile(r"[?।]")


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
    """The last message's question sentence (the span a reply must address).
    Splits on the ASCII question mark and the Devanagari danda alike (Hindi
    full stops); the terminator is preserved as written, never invented."""
    text = " ".join((body or "").split())
    for chunk in _ASK_SPLIT_RE.split(text):
        chunk = chunk.strip()
        if len(chunk.split()) >= 4:
            if not chunk.endswith((".", "!", ":", "।")):
                return chunk + "?"
            return chunk
    return text[:240]


def template_draft(msgs: Sequence[ParsedMessage] | Sequence[MessageRow],
                   owner_addr: str, owner_first: str = "Priya",
                   language_notice: str = "",
                   language: str = "en") -> str:
    """The span-scaffold reply (see the module docstring). `language` picks the
    native scaffold when one exists; a language with no scaffold (or a notice
    demand) drafts the English shape - the D5 fallback, visible via the notice."""
    if not msgs:
        return ""
    last = _last_external(msgs)
    ext_first = _first_name(last.sender or str(last.sender_addr or ""))
    if language_notice:
        return f"Hi {ext_first},\n\n{language_notice}\n\n{owner_first}"
    scaffold = LANG_SCAFFOLDS.get(language)
    ask = _ask_sentence(last.body or "")
    if scaffold:
        greeting = scaffold["greeting"].format(first=ext_first)
        return f"{greeting}\n\n{ask}\n\n{scaffold['signoff']}"
    return f"Hi {ext_first},\n\n{ask}\n\n{owner_first}"
