"""Small text helpers shared by the summarise and actions surfaces (pure logic)."""
from __future__ import annotations

import re

_SENTENCE_RE = re.compile(r"[^.!?।]+[.!?।]?")  # । = the danda (Hindi/Marathi/Bengali full stop; S5)


def first_sentence(body: str, min_words: int = 5, max_chars: int = 240) -> str:
    """The first sentence with at least `min_words` words (a greeting line like
    'Hi Priya,' is not a summary-worthy sentence), capped at `max_chars`."""
    for raw in _SENTENCE_RE.findall(body or ""):
        text = " ".join(raw.split())
        if len(text.split()) >= min_words:
            return text if len(text) <= max_chars else text[: max_chars - 1].rsplit(" ", 1)[0] + "…"
    return " ".join((body or "").split())[:max_chars]


def display_name(sender: str) -> str:
    """'Dan Okafor <dan@x.example>' -> 'Dan Okafor'; falls back to the raw header."""
    if " <" in sender:
        return sender.split(" <", 1)[0].strip()
    return sender.strip()


def bare_address(value: str) -> str:
    """'Dan Okafor <dan@x.example>' -> 'dan@x.example'; a bare address passes
    through. The store keeps the full header in sender_addr (the S0 parsing
    convention); corrections are keyed on the clean address."""
    v = (value or "").strip()
    if "<" in v:
        return v.rsplit("<", 1)[-1].rstrip(">").strip()
    return v.split()[0] if v else ""
