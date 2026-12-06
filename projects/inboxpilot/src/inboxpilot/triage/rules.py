"""The rules baseline (BUILD_PLAN 'The SLM showcase'): classic filters.

Headers first (List-Unsubscribe, Precedence, List-Id), then promo keywords, then the
conversation shape of the LAST message (who it is from, whether it asks a question,
sets a task with a due date, or defers to a third party). Deterministic and local:
no model, no network. This is the named baseline the SLM must beat by the plan's
margin - its numbers are published either way.
"""
from __future__ import annotations

from collections.abc import Sequence

from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow

PROMO_WORDS = (
    "% off", "shop now", "discount", "coupon", "free shipping", "sale",
    "deal", "deals", "clearance", "members-only", "early access", "limited time",
)
WAITING_WORDS = ("waiting on", "waiting for", "wait for", "waiting to hear", "parked", "on hold")
TASK_PATTERNS = (
    "please submit", "please send", "please upload", "please review", "please sign",
    "action needed", "sign-off needed", "reminder:", "due ", "deadline", "submit the", "by eod",
)


def _is_owner(addr: str, owner_addr: str) -> bool:
    return owner_addr.lower() in (addr or "").lower()


def classify_thread(messages: Sequence[ParsedMessage] | Sequence[MessageRow],
                    owner_addr: str) -> tuple[str, str]:
    """Classify one thread (chronological order) into (bucket, one-line reason)."""
    if not messages:
        raise ValueError("cannot classify an empty thread")
    last = messages[-1]
    any_unsub = any(bool(getattr(m, "has_list_unsubscribe", False)) for m in messages)
    bodies = [(m.body or "") for m in messages]
    all_body = chr(10).join(bodies).lower()

    if any_unsub:
        hits = sorted({w for w in PROMO_WORDS if w in all_body})
        if len(hits) >= 2:
            return ("promotion",
                    f"marketing offer: promo keywords ({', '.join(hits[:3])}) with a List-Unsubscribe header")
        return "newsletter", "bulk digest: List-Unsubscribe/Precedence headers, informational content"

    last_body = (last.body or "").lower()
    if _is_owner(last.sender_addr, owner_addr):
        return "waiting", "the thread's last message is yours; it is waiting on someone else"
    if any(w in last_body for w in WAITING_WORDS):
        return "waiting", "the last message defers to a third party (no reply needed from you now)"
    if "?" in (last.body or ""):
        return "needs_reply", "the last message asks you a direct question that still needs an answer"
    task_hits = [p for p in TASK_PATTERNS if p in last_body]
    if task_hits:
        return "action", f"the last message sets a concrete task with a due date ({task_hits[0]!r})"
    return "fyi", "informational; nothing is asked of you in the last message"
