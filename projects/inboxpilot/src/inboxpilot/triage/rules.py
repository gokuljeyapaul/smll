"""The rules baseline (BUILD_PLAN 'The SLM showcase'): classic filters.

Headers first (List-Unsubscribe, Precedence, List-Id), then the conversation
shape of the LAST message (who it is from, whether it asks a question, sets a
task with a due date, or defers to a third party). Deterministic and local:
no model, no network. This is the named baseline the SLM must beat by the
plan's margin - its numbers are published either way.

S5/A17 (D5/UC11): the conversation-shape rules are LANGUAGE-AWARE. The
thread's sender language is detected by script (inboxpilot.langs); a language
with a keyword table in triage/multilingual (Hindi, Tamil) is read natively
and answered with a native reason line - mail in an enabled language is
triaged in that language. A language WITHOUT a table falls to the English
keywords (the honest below-bar behaviour the S5 eval measures and refuses with
UNSUPPORTED_LANGUAGE); the structural rules (bulk headers, owner-last) are
language-agnostic and stay unchanged."""
from __future__ import annotations

from collections.abc import Sequence

from inboxpilot.langs import sender_language
from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow
from inboxpilot.triage.multilingual import REASONS, TASK_PATTERNS, WAITING_WORDS

PROMO_WORDS = (
    "% off", "shop now", "discount", "coupon", "free shipping", "sale",
    "deal", "deals", "clearance", "members-only", "early access", "limited time",
)
EN_WAITING_WORDS = ("waiting on", "waiting for", "wait for", "waiting to hear", "parked", "on hold")
EN_TASK_PATTERNS = (
    "please submit", "please send", "please upload", "please review", "please sign",
    "action needed", "sign-off needed", "reminder:", "due ", "deadline", "submit the", "by eod",
)

# I159: the cascade's evidence weights. A structural rule (a bulk header, the
# owner's own last message) is strong evidence; each distinct keyword hit is
# weaker. The weights only feed the confidence MARGIN (the routing signal) -
# the waterfall decision in classify_thread is untouched.
EVIDENCE_STRUCTURAL = 1.0
EVIDENCE_KEYWORD = 0.5


def thread_bucket_scores(messages: Sequence[ParsedMessage] | Sequence[MessageRow],
                         owner_addr: str) -> dict[str, float]:
    """Per-bucket evidence scores for ONE thread (I159, the cascade's confidence
    input). Every score mirrors evidence the waterfall in classify_thread could
    rest its decision on - structural first, then the distinct keyword hits in
    the LAST message (the same tables the decision itself uses, so a native
    language thread is scored with the same evidence that produced its native
    reason). Scores never change a decision: classify_thread_confidence returns
    the UNCHANGED decision plus the margin between the top two scores."""
    last = messages[-1]
    any_unsub = any(bool(getattr(m, "has_list_unsubscribe", False)) for m in messages)
    all_body = chr(10).join((m.body or "") for m in messages).lower()
    last_body = (last.body or "").lower()  # case matters only for Latin scripts
    lang = sender_language(messages)
    waiting_words, task_patterns, _ = _tables(lang)

    scores = {b: 0.0 for b in ("needs_reply", "action", "waiting", "fyi",
                               "newsletter", "promotion")}
    promo_hits = {w for w in PROMO_WORDS if w in all_body}
    if any_unsub:
        # the waterfall resolves bulk mail by promo-word count: >= 2 promotion,
        # else newsletter. The scores mirror that resolution exactly.
        if len(promo_hits) >= 2:
            scores["promotion"] += EVIDENCE_KEYWORD * min(len(promo_hits), 4)
        else:
            scores["newsletter"] += EVIDENCE_STRUCTURAL
            if promo_hits:
                scores["promotion"] += EVIDENCE_KEYWORD  # one hit: genuinely ambiguous
    if _is_owner(last.sender_addr, owner_addr):
        scores["waiting"] += EVIDENCE_STRUCTURAL
    w_hits = {w for w in waiting_words if w in last_body}
    scores["waiting"] += EVIDENCE_KEYWORD * min(len(w_hits), 2)
    if "?" in (last.body or ""):
        scores["needs_reply"] += EVIDENCE_KEYWORD
    t_hits = {p for p in task_patterns if p in last_body}
    scores["action"] += EVIDENCE_KEYWORD * min(len(t_hits), 2)
    return scores


def classify_thread_confidence(messages: Sequence[ParsedMessage] | Sequence[MessageRow],
                               owner_addr: str) -> tuple[str, str, float]:
    """The UNCHANGED classify_thread decision plus the evidence MARGIN between
    the top two bucket scores - the cascade's confidence (I159).

    The margin is 0.0 when nothing fired at all (the fyi default - the rules
    engine's weakest call, where the fair split says the model should see the
    thread) and 1.0+ when a structural rule decided unopposed. Routing only:
    the returned (bucket, reason) are exactly classify_thread's."""
    bucket, reason = classify_thread(messages, owner_addr)
    scores = thread_bucket_scores(messages, owner_addr)
    ranked = sorted(scores.values(), reverse=True)
    margin = round(ranked[0] - ranked[1], 3)
    return bucket, reason, margin


def _is_owner(addr: str, owner_addr: str) -> bool:
    return owner_addr.lower() in (addr or "").lower()


def _tables(lang: str) -> tuple[tuple[str, ...], tuple[str, ...], dict[str, str] | None]:
    """The (waiting, task, reasons) tables for `lang`: native when supported,
    else the English tables (never invented guesses - the unsupported language
    is the honest below-bar path, visible via the pipeline's language flag)."""
    if lang in WAITING_WORDS:
        return WAITING_WORDS[lang], TASK_PATTERNS[lang], REASONS[lang]
    return EN_WAITING_WORDS, EN_TASK_PATTERNS, None


def _reason(reasons: dict[str, str] | None, key: str, fallback: str, hits: str = "") -> str:
    if reasons is None:
        return fallback
    return reasons[key].format(hits=hits) if "{hits}" in reasons[key] else reasons[key]


def classify_thread(messages: Sequence[ParsedMessage] | Sequence[MessageRow],
                    owner_addr: str) -> tuple[str, str]:
    """Classify one thread (chronological order) into (bucket, one-line reason)."""
    if not messages:
        raise ValueError("cannot classify an empty thread")
    # the LAST message by the caller's order (the store's `ORDER BY date, id` -
    # the shipped S0 convention its measured numbers bind to; the S5 fixture
    # thread dates are constructed so the string sort IS chronological within
    # every thread, keeping the convention and the construction in agreement)
    last = messages[-1]
    any_unsub = any(bool(getattr(m, "has_list_unsubscribe", False)) for m in messages)
    bodies = [(m.body or "") for m in messages]
    all_body = chr(10).join(bodies).lower()

    lang = sender_language(messages)
    waiting_words, task_patterns, reasons = _tables(lang)

    if any_unsub:
        hits = sorted({w for w in PROMO_WORDS if w in all_body})
        if len(hits) >= 2:
            return ("promotion",
                    _reason(reasons, "promotion",
                            f"marketing offer: promo keywords ({', '.join(hits[:3])}) "
                            "with a List-Unsubscribe header",
                            hits=", ".join(hits[:3])))
        return "newsletter", _reason(
            reasons, "newsletter",
            "bulk digest: List-Unsubscribe/Precedence headers, informational content")

    last_body = (last.body or "").lower()  # case matters only for Latin scripts; a no-op for Indic
    if _is_owner(last.sender_addr, owner_addr):
        return "waiting", _reason(
            reasons, "owner_waiting",
            "the thread's last message is yours; it is waiting on someone else")
    if any(w in last_body for w in waiting_words):
        return "waiting", _reason(
            reasons, "waiting",
            "the last message defers to a third party (no reply needed from you now)")
    if "?" in (last.body or ""):
        return "needs_reply", _reason(
            reasons, "needs_reply",
            "the last message asks you a direct question that still needs an answer")
    task_hits = [p for p in task_patterns if p in last_body]
    if task_hits:
        return "action", _reason(
            reasons, "action",
            f"the last message sets a concrete task with a due date ({task_hits[0]!r})",
            hits=repr(task_hits[0]))
    return "fyi", _reason(
        reasons, "fyi",
        "informational; nothing is asked of you in the last message")
