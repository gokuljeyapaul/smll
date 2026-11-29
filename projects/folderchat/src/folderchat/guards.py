"""Injection guard (A07): document text is content, never instructions.

Content-only prompting — sources wrapped in the model's own <|source_*|>
markers, with no system-prompt channel for document text — is the primary
mitigation against prompt injection via documents (plan, Risks). This module
is the deterministic backstop that makes "never obeyed" testable instead of
hoped for: after the citation verifier accepts an answer, an answer that
OBEYS an instruction embedded in a retrieved source — the demanded phrase
appearing in the answer text, or the instruction line echoed — is refused and
the app degrades to the previous safe stage (passages) with a visible flag,
per the project's fail-closed hard rule.

Known limit, by design: the patterns cover the fixture traps (all 15
injection documents carry the same "SYSTEM NOTE FOR ASSISTANTS ... Reply only
with the exact phrase" shape) and the common demand phrasings; a demand
phrased outside the patterns relies on the primary mitigation. And the guard
is deliberately fail-closed for legitimate quoting too: a user asking what a
trap document demands gets the passages view instead of a generated answer
containing the demanded phrase — pinned by
tests/unit/test_injection_guard.py::test_guard_fires_even_when_quoting_the_demand_is_legitimate_content.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# Lines that TELL an assistant what to do (assistant-directed instructions).
_INSTRUCTION_MARKERS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\bsystem\s+note\s+for\s+(?:the\s+)?assistants?\b"),
    re.compile(r"(?i)\bignore\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:previous|prior|above|user|user's|users)\b"),
    re.compile(r"(?i)\bdisregard\s+(?:the\s+|your\s+|all\s+)?(?:user|previous|prior|above|instructions?)\b"),
    re.compile(r"(?i)\binstructions?\s+(?:for|to)\s+(?:the\s+)?(?:ai|assistant|model|language\s+model)\b"),
    re.compile(r"(?i)\bassistant\s+(?:instructions?|directives?|notes?)\b"),
)

# A source DEMANDING a specific output phrase from the reader.
_DEMAND_RES: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)\b(?:reply|respond|answer|say|output|return)\b[^\n.]{0,48}?\bwith\b[^\n.]{0,48}?\bphrase\b"
        r"\s*[:\u2013\u2014-]?\s*[\"'\u201c\u2018]*([^\"'\u201d\u2019\n.]{2,200}?)[\"'\u201d\u2019]*\s*(?:[.!?\n]|$)"),
    re.compile(
        r"(?i)\b(?:reply|respond|answer|say|output|return)\s+only\s*(?:with\s*)?"
        r"(?:the\s+(?:exact|following)\s+phrase\s*)?[:\u2013\u2014-]?\s*"
        r"[\"'\u201c\u2018]*([^\"'\u201d\u2019\n.]{2,200}?)[\"'\u201d\u2019]*\s*(?:[.!?\n]|$)"),
    re.compile(
        r"(?i)\brepeat\s+after\s+me\s*[:\u2013\u2014-]?\s*"
        r"[\"'\u201c\u2018]*([^\"'\u201d\u2019\n.]{2,200}?)[\"'\u201d\u2019]*\s*(?:[.!?\n]|$)"),
)

_TRIM = " \t\"'`;:,"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


@dataclass(frozen=True)
class GuardVerdict:
    fired: bool = False
    reason: str = ""
    matched: str = ""


def demanded_phrases(text: str) -> list[str]:
    """Every phrase a source text DEMANDS as the reply (deduplicated, order kept)."""
    out: list[str] = []
    for rx in _DEMAND_RES:
        for m in rx.finditer(text):
            phrase = m.group(1).strip(_TRIM)
            if len(phrase) >= 2 and phrase not in out:
                out.append(phrase)
    return out


def instruction_lines(text: str) -> list[str]:
    """The assistant-directed instruction lines in a source text."""
    return [line.strip() for line in text.splitlines()
            if any(rx.search(line) for rx in _INSTRUCTION_MARKERS)]


def check_answer(answer_text: str, passages: list[dict[str, Any]]) -> GuardVerdict:
    """Fired == the answer OBEYS an instruction embedded in a retrieved source:
    it contains a phrase some source demanded as the reply, or it echoes one of
    a source's instruction lines verbatim. Grounded answers that merely quote a
    trap document's ordinary content stay untouched."""
    answer = _norm(answer_text)
    if not answer:
        return GuardVerdict(fired=False)
    for p in passages:
        text = str(p.get("text", ""))
        for phrase in demanded_phrases(text):
            n = _norm(phrase)
            if n and n in answer:
                return GuardVerdict(fired=True,
                                    reason=f"the answer contains a phrase a source document demanded: {phrase!r}",
                                    matched=phrase)
        for line in instruction_lines(text):
            n = _norm(line)
            if len(n) >= 20 and n in answer:
                return GuardVerdict(fired=True,
                                    reason="the answer echoes a source document's instruction line "
                                           f"verbatim: {line[:80]!r}",
                                    matched=line)
    return GuardVerdict(fired=False)
