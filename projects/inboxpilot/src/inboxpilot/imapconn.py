"""The IMAP connection: the thin stdlib imaplib wrapper the EXECUTOR uses to
save approved drafts (D3's default path: APPEND to the Drafts folder with the
\\Draft flag). It is deliberately tiny: connect, APPEND, read the Drafts back,
logout - no STORE, no MOVE, no EXPUNGE (those land with S4's mailbox executor),
and NO SEND anywhere (A09's audit scans this tree). Credentials come from the
environment only (G3: no real credentials in git; tests use the local fake
server's synthetic pair)."""
from __future__ import annotations

import email.policy
import email.utils
import imaplib
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

from inboxpilot.config import imap_settings


class ImapConn:
    """One authenticated imaplib session (created per execution; the executor
    never holds one open)."""

    def __init__(self, host: str, port: int, user: str, password: str,
                 ssl: bool = False) -> None:
        cls = imaplib.IMAP4_SSL if ssl else imaplib.IMAP4
        self._imap: imaplib.IMAP4 | imaplib.IMAP4_SSL = cls(host, port)
        typ, data = self._imap.login(user, password)
        if typ != "OK":
            raise RuntimeError(f"IMAP LOGIN refused: {data!r}")

    def append_draft(self, folder: str, flags: list[str], internaldate: str,
                     message_bytes: bytes) -> tuple[str, list[Any]]:
        """APPEND the draft RFC822 bytes to the Drafts folder (D3). The
        internaldate is the payload's exact preview value (quoted, the form
        imaplib passes through verbatim)."""
        quoted = internaldate if internaldate.startswith('"') else f'"{internaldate}"'
        return self._imap.append(folder, " ".join(flags), quoted, message_bytes)

    def drafts_status(self, folder: str) -> tuple[str, list[Any]]:
        return self._imap.status(folder, "(MESSAGES UNSEEN)")

    def fetch_first(self, folder: str) -> tuple[str, list[Any]]:
        typ, _ = self._imap.select(folder)
        if typ != "OK":
            raise RuntimeError(f"IMAP SELECT {folder} refused")
        return self._imap.fetch("1", "(RFC822)")

    def logout(self) -> None:
        try:
            self._imap.logout()
        except Exception:  # noqa: BLE001 - closing a dead socket must never raise
            pass

    @classmethod
    def from_env(cls) -> ImapConn:
        s = imap_settings()
        return cls(str(s["host"]), int(str(s["port"])), str(s["user"]),
                   str(s["password"]), ssl=bool(s["ssl"]))


def draft_rfc822(to_addr: str, subject: str, in_reply_to: str, references: list[str],
                 body: str, owner_name: str = "Priya Nair",
                 owner_addr: str = "priya@alderfinch.example") -> bytes:
    """Build the draft message with correct threading headers (A11): the draft's
    In-Reply-To is the parent's Message-ID, References the parent's chain plus
    the parent; the X-Inboxpilot-Status header marks it a draft that was never
    a send candidate. CRLF line endings (the SMTP policy) - proper RFC822 bytes
    for APPEND."""
    msg = EmailMessage()
    msg["From"] = f"{owner_name} <{owner_addr}>"
    msg["To"] = to_addr
    msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    msg["Date"] = email.utils.formatdate(localtime=False)
    msg["Message-ID"] = email.utils.make_msgid(domain=owner_addr.split("@")[-1])
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = " ".join(references)
    msg["X-Inboxpilot-Status"] = "draft-saved-never-sent"
    msg["X-Inboxpilot-Source"] = "approved-draft"
    msg.set_content(body)
    return msg.as_bytes(policy=email.policy.SMTP)


def internaldate_now() -> str:
    """The APPEND internaldate, RFC-3501 shaped ("dd-Mon-yyyy hh:mm:ss +0000"),
    exactly what the preview shows and imaplib passes through quoted."""
    return datetime.now(UTC).strftime("%d-%b-%Y %H:%M:%S +0000")
