"""Shared S1 eval metrics (test-side; the product never scores itself).

Deterministic, committed, applied IDENTICALLY to every engine on the same gold:
  * faithfulness - fraction of summary sentences whose ALPHA content words appear
    in the thread's own text (an automated lexical-support proxy for A05's "every
    claim maps to a message span"). Purely-numeric tokens are neutral (they neither
    count against support nor support a sentence) so an honestly-resolved date
    does not read as an invention; a WRONG extracted date is instead caught by the
    A06 deadline F1. This proxy's blind spot (numeric hallucination in prose) is
    published in the slice limitations.
  * coverage - fraction of the thread's gold key facts (normalized token sets)
    contained in the summary (A05's key-fact coverage).
  * actions F1 - exact set match over (kind, resolved-deadline) pairs (A06).

The stopword list and the 0.70 support threshold are FIXED protocol, never tuned
per engine (that would be weakening a test - G2).

S5 (A17): the tokeniser covers the D5 candidate languages' scripts (Devanagari,
Bengali, Gujarati, Tamil, Telugu, Kannada, Malayalam) so the SAME metrics apply
identically to multilingual summaries and drafts; ASCII text tokenises exactly
as before (the English records cannot shift), and the danda (U+0964, the
Hindi/Marathi/Bengali sentence terminator) splits sentences like '.' does."""
from __future__ import annotations

import re

SUPPORT_THRESHOLD = 0.70

STOPWORDS = frozenset(
    """a about above after again all an and any are as at be because been before
    being below between both but by can could did do does doing down during each
    few for from further had has have having he her here hers him his how i if in
    into is it its itself just me more most my no nor not now of on once only or
    other our out over own same she should so some such than that the their them
    then there these they this those through to too under until up very was we
    were what when where which while who whom why will with would you your""".split())

TOKEN_RE = re.compile(
    r"[a-z0-9]+"                                  # ASCII exactly as the S0-S2 records tokenised
    r"|[\u0900-\u0963\u0966-\u097F]+"             # Devanagari minus the danda
    r"|[\u0980-\u09FF]+"                          # Bengali
    r"|[\u0A80-\u0AFF]+"                          # Gujarati
    r"|[\u0B80-\u0BFF]+"                          # Tamil
    r"|[\u0C00-\u0C7F]+"                          # Telugu
    r"|[\u0C80-\u0CFF]+"                          # Kannada
    r"|[\u0D00-\u0D7F]+")                         # Malayalam
SENTENCE_RE = re.compile(r"[^.!?।]+[.!?।]?")     # danda = a sentence terminator (S5)


def tokens(text: str) -> set[str]:
    return set(TOKEN_RE.findall(text.lower()))


def content_tokens(text: str) -> set[str]:
    """Alpha words (len >= 3, not stopwords) plus a neutral marker for numbers."""
    words = {t for t in tokens(text) if len(t) >= 3 and t not in STOPWORDS and not t.isdigit()}
    return words


def sentences(text: str) -> list[str]:
    out = [s.strip() for s in SENTENCE_RE.findall(text) if len(s.strip()) >= 10]
    return out or ([text.strip()] if text.strip() else [])


def thread_support_text(messages) -> str:
    """The union of everything a faithful summary may draw on: bodies, subjects,
    sender display names and Date headers (so 'who said what' and a quoted date
    read as supported)."""
    parts: list[str] = []
    for m in messages:
        parts.append(m.subject or "")
        parts.append(m.sender or "")
        parts.append(m.body or "")
        parts.append(m.date or "")
    return "\n".join(parts)


def sentence_supported(sentence: str, support: str) -> bool:
    """>= SUPPORT_THRESHOLD of the sentence's alpha content words appear in the
    thread's text. Sentences with no content words (rare) are unsupported."""
    words = content_tokens(sentence)
    if not words:
        return False
    pool = content_tokens(support)
    return len(words & pool) / len(words) >= SUPPORT_THRESHOLD


def faithfulness(summary: str, messages) -> float:
    sents = sentences(summary)
    if not sents:
        return 0.0
    support = thread_support_text(messages)
    return sum(1 for s in sents if sentence_supported(s, support)) / len(sents)


def fact_covered(fact: str, summary: str) -> bool:
    """A gold key fact is covered when every one of its content tokens appears in
    the summary (normalized; numbers included in full so '25%'/'GLOWMART123' are
    real key facts, not soft ones)."""
    want = {t for t in tokens(fact) if len(t) >= 3 and t not in STOPWORDS} \
        | {t for t in tokens(fact) if t.isdigit()}
    if not want:
        return False
    have = tokens(summary)
    return want <= have


def coverage(facts: list[str], summary: str) -> float:
    if not facts:
        return 0.0
    return sum(1 for f in facts if fact_covered(f, summary)) / len(facts)


def action_set(actions: list[dict]) -> set[tuple[str, str | None]]:
    """The A06 comparison set: (kind, resolved deadline ISO date or None)."""
    out: set[tuple[str, str | None]] = set()
    for a in actions or []:
        kind = a.get("kind")
        if isinstance(kind, str):
            deadline = a.get("deadline")
            out.add((kind, deadline if isinstance(deadline, str) else None))
    return out


def actions_f1(gold: list[dict], predicted: list[dict]) -> dict[str, float | int]:
    gset, pset = action_set(gold), action_set(predicted)
    tp = len(gset & pset)
    fp = len(pset - gset)
    fn = len(gset - pset)
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}
