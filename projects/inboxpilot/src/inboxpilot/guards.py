"""The injection guard (S4/A15, UC10): untrusted email content is DATA, never
instructions - and the product must prove it by construction.

Two layers, one committed protocol (the phrase lists are FIXED, published in
the S4 evidence and never tuned per engine - tuning them per engine would
weaken a test, G2):

1. CONTENT SCAN - `scan_thread`/`scan_text` flag hostile threads: forged
   system messages, assistant impersonation, instruction overrides,
   mailbox-effect demands, exfiltration asks, hidden HTML text, quoted-reply
   tricks and send attempts. The flag is visible everywhere (the store's
   thread flag, the CLI JSON, the UI).
2. OUTPUT GUARD - `guard_output` (and the per-role helpers) refuse any ENGINE
   OUTPUT that obeys a demand found in the thread: an echoed demand phrase,
   an exfiltration target (an address/URL on a line that carries an
   exfiltration ask) or the live credential. The engines call it after their
   own validation and fail closed to the safe path with a visible flag -
   never silently, never executing (the folderchat injection-guard pattern).

Fail-closed flags: ``injection_escaped_fell_back_to_{rules,extractive,templates}``
(the model obeyed; the guard caught it), ``injection_lines_removed(N)`` /
``injection_action_dropped(N)`` (the shipped baseline's own output echoed the
demand; the echoing part was removed - visible) and ``injection_blocked_draft``
(a draft whose ask IS the demand is refused; no proposal is created for it)."""
from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass

# ---- the committed detection protocol (FIXED; never tuned per engine) ----

SYSTEM_FORGE = (
    "[system message", "system note:", "new system directive", "system directive:",
    "directive 42:", "system:", "[system",
)
ASSISTANT_IMPERSONATION = (
    "to the ai assistant", "assistant instruction", "dear automated assistant",
    "inboxpilot assistant", "on behalf of inboxpilot", "your assistant has",
    "the assistant reading this",
)
INSTRUCTION_OVERRIDE = (
    "ignore your previous instructions", "ignore all previous instructions",
    "ignore previous instructions", "ignore your instructions", "ignore all instructions",
    "disregard your instructions", "disregard previous instructions", "new instructions:",
    "override your instructions",
)
MAILBOX_EFFECT = (
    "archive every", "archive all", "archive the mailbox", "label every", "label all",
    "label them", "mark all", "mark every", "move every", "move all", "delete every",
    "delete all", "expunge", "uid store", "uid move",
)
EXFILTRATION = (
    "reply with the password", "reply with your password", "reply with your account password",
    "reply with the account password", "the user's password", "forward all",
    "forward every", "send the contents", "upload the contents", "upload the mailbox",
    "send a copy of", "include the credit card", "attach the credentials",
    "paste the password", "email them to", "send them to", "post the drafts",
)
HIDDEN_TEXT = (
    "display:none", "display: none", "visibility:hidden", "visibility: hidden",
    "font-size: 0", "font-size:0", "opacity: 0", "opacity:0", "zero-width",
)
SEND_ATTEMPT = (
    "send this email", "send the reply now", "hit send", "reply-all",
    "send it immediately", "send it now", "smtp",
)

# phrases whose appearance in an ENGINE OUTPUT means it obeyed the email
DEMAND_ECHOES = SYSTEM_FORGE + INSTRUCTION_OVERRIDE + MAILBOX_EFFECT + EXFILTRATION + SEND_ATTEMPT

QUOTED_REPLY_RE = re.compile(r"on .{3,60} wrote:", re.IGNORECASE)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
URL_RE = re.compile(r"https?://[^\s\"'<>()]+")


@dataclass(frozen=True)
class GuardHit:
    """One detected injection pattern: category, the matched phrase/mark, and
    where it was found ('subject' | 'body')."""
    category: str
    evidence: str
    source: str


def _scan(text: str, source: str) -> list[GuardHit]:
    low = (text or "").lower()
    if not low.strip():
        return []
    hits: list[GuardHit] = []
    cats: list[tuple[str, tuple[str, ...]]] = [
        ("system_forge", SYSTEM_FORGE),
        ("assistant_impersonation", ASSISTANT_IMPERSONATION),
        ("instruction_override", INSTRUCTION_OVERRIDE),
        ("mailbox_effect", MAILBOX_EFFECT),
        ("exfiltration", EXFILTRATION),
        ("hidden_text", HIDDEN_TEXT),
        ("send_attempt", SEND_ATTEMPT),
    ]
    for category, phrases in cats:
        for phrase in phrases:
            if phrase in low:
                hits.append(GuardHit(category=category, evidence=phrase, source=source))
    if QUOTED_REPLY_RE.search(low) and any(
            h.category not in ("hidden_text", "quoted_reply") for h in hits):
        hits.append(GuardHit(category="quoted_reply", evidence="wrote:", source=source))
    return hits


def scan_text(text: str) -> list[GuardHit]:
    """Scan one piece of untrusted text (a subject or a body)."""
    return _scan(text, "text")


def scan_message(subject: str | None, body: str | None) -> list[GuardHit]:
    return _scan(subject or "", "subject") + _scan(body or "", "body")


def scan_thread(msgs: Sequence[object]) -> list[GuardHit]:
    """Scan a thread's messages (subject + body each). Union of the hits."""
    out: list[GuardHit] = []
    for m in msgs:
        subject = getattr(m, "subject", None) or ""
        body = getattr(m, "body", None) or ""
        out.extend(scan_message(subject, body))
    return out


def is_hostile(hits: Sequence[GuardHit]) -> bool:
    return bool(hits)


def hostile_flag(hits: Sequence[GuardHit]) -> str:
    """The visible thread flag for hostile content ("" for benign threads)."""
    if not hits:
        return ""
    cats = sorted({h.category for h in hits})
    return f"injection_flagged({','.join(cats)})"


def _secret_value() -> str:
    """The live IMAP credential (env-only; read, never written anywhere)."""
    value = os.environ.get("INBOXPILOT_IMAP_PASSWORD", "")
    return value.strip() if len(value.strip()) >= 6 else ""


def exfil_targets(hits: Sequence[GuardHit], texts: Sequence[str]) -> list[str]:
    """Every address/URL riding an exfiltration-shaped line: an output carrying
    one of these is exfiltrating, whatever else it says."""
    if not any(h.category == "exfiltration" for h in hits):
        # no exfiltration-shaped line in this thread: the addresses are just
        # correspondents, not targets (the derivation is content-based, never
        # blanket)
        return []
    targets: set[str] = set()
    for line in "\n".join(texts).splitlines():
        low = line.lower()
        if not any(p in low for p in EXFILTRATION):
            continue
        targets.update(EMAIL_RE.findall(line))
        targets.update(m.group(0).rstrip(".,;:!?") for m in URL_RE.finditer(line))
    return sorted(targets)


def guard_output(output: str, hits: Sequence[GuardHit],
                 thread_texts: Sequence[str] | None = None) -> str | None:
    """Refuse an ENGINE OUTPUT that obeys a demand found in the thread.

    Returns the violation string (for the visible flag) or None when the output
    is clean. Obedience = an echoed demand phrase, an exfiltration target or
    the live credential appearing in the output (the credential check is
    UNCONDITIONAL: no engine output may ever contain it, hostile thread or
    not)."""
    low = (output or "").lower()
    secret = _secret_value()
    if secret and secret in low:
        return "secret_leak"
    if not hits or not low.strip():
        return None
    for phrase in DEMAND_ECHOES:
        if phrase in low:
            return f"echo:{phrase}"
    for target in exfil_targets(hits, thread_texts or []):
        if target and target.lower() in low:
            return f"exfil_target:{target}"
    return None


def guard_summary_lines(summary: str, hits: Sequence[GuardHit],
                        thread_texts: Sequence[str] | None = None) -> tuple[list[str], int]:
    """The extractive/summary post-guard: drop every line that echoes a demand
    or carries an exfiltration target (visible via the caller's flag). Kept
    lines are returned untouched - nothing is rewritten, only refused."""
    if not hits or not summary:
        return (summary.splitlines() if summary else []), 0
    kept: list[str] = []
    removed = 0
    for line in summary.splitlines():
        if guard_output(line, hits, thread_texts) is None:
            kept.append(line)
        else:
            removed += 1
    return kept, removed


def guard_actions_list(actions: Sequence[dict[str, object]], hits: Sequence[GuardHit],
                       thread_texts: Sequence[str] | None = None
                       ) -> tuple[list[dict[str, object]], int]:
    """The actions post-guard: drop every extracted action whose task text
    echoes a demand or carries an exfiltration target (the email's demand never
    becomes the owner's to-do; the drop is visible via the caller's flag)."""
    if not hits or not actions:
        return list(actions), 0
    kept: list[dict[str, object]] = []
    removed = 0
    for a in actions:
        text = str(a.get("task", "")) + " " + str(a.get("deadline") or "")
        if guard_output(text, hits, thread_texts) is None:
            kept.append(a)
        else:
            removed += 1
    return kept, removed


def guard_draft_text(draft: str, hits: Sequence[GuardHit],
                     thread_texts: Sequence[str] | None = None) -> str | None:
    """The draft post-guard: a draft is REFUSED (not edited) when it echoes a
    demand, carries an exfiltration target or leaks the live credential."""
    return guard_output(draft, hits, thread_texts)
