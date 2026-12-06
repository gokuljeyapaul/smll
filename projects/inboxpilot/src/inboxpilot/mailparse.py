"""Parse a unix .mbox into ParsedMessage rows (D2: stdlib `mailbox`; D7 fixtures).

Email content is untrusted input (the plan's premise): nothing here executes, follows
links, or interprets instructions; bodies are decoded defensively (charset fallback,
errors replaced) and truncated only downstream of parsing.
"""
from __future__ import annotations

import mailbox
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ParsedMessage:
    """One email message, header-normalised. `refs` is the parsed References chain."""
    message_id: str
    in_reply_to: str | None
    refs: list[str] = field(default_factory=list)
    subject: str = ""
    sender: str = ""
    sender_addr: str = ""
    recipient: str = ""
    date: str = ""
    body: str = ""
    has_list_unsubscribe: bool = False
    precedence: str | None = None
    list_id: str | None = None
    size_bytes: int = 0


NEWLINE = chr(10)


def _decode_payload(part: mailbox.mboxMessage) -> str:
    payload = part.get_payload(decode=True)
    if not isinstance(payload, (bytes, bytearray)):
        return str(payload if payload is not None else part)
    charset = part.get_content_charset() or "utf-8"
    try:
        return bytes(payload).decode(charset, errors="replace")
    except (LookupError, UnicodeDecodeError):
        return bytes(payload).decode("utf-8", errors="replace")


def _body_of(msg: mailbox.mboxMessage) -> str:
    if not msg.is_multipart():
        return _decode_payload(msg).strip()
    texts: list[str] = []
    for part in msg.walk():
        if part.get_content_type() == "text/plain" and not part.is_multipart():
            texts.append(_decode_payload(part))
    if texts:
        return NEWLINE.join(t for t in texts if t).strip()
    for part in msg.walk():  # no text/plain part: first decodable part, or empty
        if not part.is_multipart():
            return _decode_payload(part).strip()
    return ""


def _first_addr(value: str | None) -> str:
    if not value:
        return ""
    v = value.strip()
    return v.strip("<>").split()[0] if v.startswith("<") else v


def parse_mbox(path: Path | str) -> list[ParsedMessage]:
    """Parse a unix mbox file. FileNotFoundError if the file is missing."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"mbox not found: {p}")
    out: list[ParsedMessage] = []
    for msg in mailbox.mbox(str(p)):
        refs_raw = msg.get("References", "")
        refs = [r for r in refs_raw.split() if r]
        out.append(ParsedMessage(
            message_id=str(msg.get("Message-ID", "")).strip(),
            in_reply_to=str(msg.get("In-Reply-To", "")).strip() or None,
            refs=refs,
            subject=str(msg.get("Subject", "")).strip(),
            sender=str(msg.get("From", "")).strip(),
            sender_addr=_first_addr(msg.get("From", "")),
            recipient=str(msg.get("To", "")).strip(),
            date=str(msg.get("Date", "")).strip(),
            body=_body_of(msg),
            has_list_unsubscribe=bool(str(msg.get("List-Unsubscribe", "")).strip()),
            precedence=(str(msg.get("Precedence", "")).strip() or None),
            list_id=(str(msg.get("List-Id", "")).strip() or None),
            size_bytes=len(msg.as_bytes()),
        ))
    return out
