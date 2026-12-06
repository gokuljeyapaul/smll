"""The IMAP connection (D3's default path): the thin stdlib imaplib wrapper the
EXECUTOR uses to save approved drafts (APPEND to the Drafts folder with the
Draft flag) and the S3 sync/executor surface: LIST, EXAMINE + STATUS
(UIDVALIDITY/UIDNEXT), UID SEARCH, paged UID FETCH with BODY.PEEK (reads never
mark messages seen - A13), UID STORE +FLAGS (approved labels), UID MOVE
(approved archive), and bounded-retry connects that fail CLOSED with a visible
error. NO SEND anywhere (A09's audit scans this tree). Credentials come from
the OS keyring or the environment only (G3: no real credentials in git; tests
use the local fake server's synthetic pair)."""
from __future__ import annotations

import email.policy
import email.utils
import imaplib
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

from inboxpilot.config import imap_settings


class MailboxUnreachable(RuntimeError):
    """The visible fail-closed connect error after BOUNDED retries (A13)."""


@dataclass(frozen=True)
class FetchedMail:
    """One message fetched by UID: the server's flags snapshot, the
    INTERNALDATE string and the raw RFC822 bytes (a BODY.PEEK read)."""
    uid: int
    flags: tuple[str, ...]
    internaldate: str
    raw: bytes
    seq: int = 0


class ImapConn:
    """One authenticated imaplib session (created per execution/sync run; the
    executor never holds one open)."""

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

    # ------------------------------------------------------------ S3: the read side
    def list_folders(self) -> list[str]:
        """LIST the account's folders (the `connect` verification)."""
        typ, data = self._imap.list()
        if typ != "OK":
            raise RuntimeError(f"IMAP LIST refused: {data!r}")
        folders: list[str] = []
        for line in data:
            if not isinstance(line, bytes):
                continue
            m = re.search(rb'"/"\s+("?)(.+?)\1\s*$', line)
            if m:
                folders.append(m.group(2).decode("utf-8", "replace").rstrip('"'))
        return folders

    def folder_status(self, folder: str) -> tuple[str, int]:
        """STATUS (UIDVALIDITY UIDNEXT) - the A13 UIDVALIDITY-change probe."""
        typ, data = self._imap.status(folder, "(UIDVALIDITY UIDNEXT)")
        if typ != "OK":
            raise RuntimeError(f"IMAP STATUS {folder} refused: {data!r}")
        blob = b"".join(part for part in data if isinstance(part, bytes)).decode()
        uv_m = re.search(r"UIDVALIDITY (\d+)", blob)
        un_m = re.search(r"UIDNEXT (\d+)", blob)
        return (uv_m.group(1) if uv_m else "", int(un_m.group(1)) if un_m else 0)

    def uid_search_all(self, folder: str) -> list[int]:
        """EXAMINE the folder read-only, then UID SEARCH ALL (a read path: it
        never marks anything and never needs write rights)."""
        typ, _ = self._imap.select(folder, readonly=True)
        if typ != "OK":
            raise RuntimeError(f"IMAP EXAMINE {folder} refused")
        typ, data = self._imap.uid("SEARCH", "ALL")
        if typ != "OK":
            raise RuntimeError(f"UID SEARCH refused: {data!r}")
        return [int(u) for u in (data[0] or b"").split()]

    def uid_fetch(self, folder: str, uids: list[int], batch_size: int = 10) -> list[FetchedMail]:
        """Fetch full messages by UID in PAGED batches (A13's pagination) with
        BODY.PEEK (the body arrives without ever setting the Seen flag)."""
        out: list[FetchedMail] = []
        if not uids:
            return out
        typ, _ = self._imap.select(folder, readonly=True)
        if typ != "OK":
            raise RuntimeError(f"IMAP EXAMINE {folder} refused")
        for start in range(0, len(uids), batch_size):
            batch = uids[start:start + batch_size]
            spec = ",".join(str(u) for u in batch)
            typ, data = self._imap.uid("FETCH", spec, "(UID FLAGS INTERNALDATE BODY.PEEK[])")
            if typ != "OK":
                raise RuntimeError(f"UID FETCH refused: {data!r}")
            out.extend(_parse_fetch_items(data))
        return out

    def uid_fetch_flags(self, folder: str, uids: list[int], batch_size: int = 25) -> dict[int, list[str]]:
        """FLAGS-only fetch for known UIDs (the A14 edit detector): no body, no
        read side effects, paged."""
        flags: dict[int, list[str]] = {}
        if not uids:
            return flags
        typ, _ = self._imap.select(folder, readonly=True)
        if typ != "OK":
            raise RuntimeError(f"IMAP EXAMINE {folder} refused")
        for start in range(0, len(uids), batch_size):
            batch = uids[start:start + batch_size]
            spec = ",".join(str(u) for u in batch)
            typ, data = self._imap.uid("FETCH", spec, "(UID FLAGS)")
            if typ != "OK":
                raise RuntimeError(f"UID FETCH (FLAGS) refused: {data!r}")
            for head in (item[0] if isinstance(item, tuple) else item for item in data):
                if not isinstance(head, bytes):
                    continue
                uid_m = re.search(rb"UID (\d+)", head)
                flags_m = re.search(rb"FLAGS \(([^)]*)\)", head)
                if uid_m:
                    flags[int(uid_m.group(1))] = \
                        [f.decode() for f in (flags_m.group(1).split() if flags_m else [])]
        return flags

    # ---------------------------------------------------------- S3: the write side
    def uid_store_flags(self, folder: str, uid: int, add_flags: list[str]) -> tuple[str, list[Any]]:
        """The approved label effect (D3: labels/flags via STORE): UID STORE
        +FLAGS on the synced message. Read-write SELECT - the executor's write."""
        typ, _ = self._imap.select(folder)
        if typ != "OK":
            raise RuntimeError(f"IMAP SELECT {folder} refused")
        return self._imap.uid("STORE", str(uid), "+FLAGS", "(" + " ".join(add_flags) + ")")

    def uid_move(self, folder: str, uid: int, dest: str) -> tuple[str, list[Any]]:
        """The approved archive effect (D3: archive via MOVE): UID MOVE to the
        destination folder."""
        typ, _ = self._imap.select(folder)
        if typ != "OK":
            raise RuntimeError(f"IMAP SELECT {folder} refused")
        return self._imap.uid("MOVE", str(uid), dest)


def _parse_fetch_items(data: list[Any]) -> list[FetchedMail]:
    """Parse the UID FETCH response (UID FLAGS INTERNALDATE + a BODY[] literal
    per message). imaplib delivers one tuple per fetched message (envelope
    bytes, literal bytes) plus stray close-paren bytes it must skip."""
    out: list[FetchedMail] = []
    for item in data:
        if not isinstance(item, tuple) or len(item) < 2:
            continue
        head, literal = item[0], item[1]
        if not isinstance(head, bytes):
            continue
        uid_m = re.search(rb"UID (\d+)", head)
        flags_m = re.search(rb"FLAGS \(([^)]*)\)", head)
        date_m = re.search(rb'INTERNALDATE "([^"]+)"', head)
        seq_m = re.match(rb"(\d+)", head.strip())
        if not uid_m:
            continue
        raw = literal if isinstance(literal, (bytes, bytearray)) else str(literal).encode()
        out.append(FetchedMail(
            uid=int(uid_m.group(1)),
            flags=tuple(f.decode() for f in (flags_m.group(1).split() if flags_m else [])),
            internaldate=(date_m.group(1).decode("utf-8", "replace") if date_m else ""),
            raw=bytes(raw),
            seq=int(seq_m.group(1)) if seq_m else 0))
    return out


def connect_imap(settings: dict[str, object], attempts: int = 3, delay: float = 1.0,
                 backoff: float = 2.0, sleeper: Any = time.sleep) -> tuple[ImapConn, int]:
    """Connect with BOUNDED retries and backoff (A13): transient failures (a
    dropped connection, a reset socket) are retried up to `attempts` times;
    a server that never answers raises MailboxUnreachable - visibly, never an
    infinite loop. Returns (conn, attempts_used)."""
    last_err: Exception | None = None
    for i in range(1, attempts + 1):
        try:
            conn = ImapConn(str(settings["host"]), int(str(settings["port"])),
                            str(settings["user"]), str(settings["password"]),
                            ssl=bool(settings.get("ssl", True)))
            return conn, i
        except RuntimeError as err:
            # a LOGIN refusal is NOT transient - fail immediately, visibly
            raise MailboxUnreachable(f"IMAP login refused for {settings.get('user', '?')}: "
                                     f"{err}") from err
        except (OSError, imaplib.IMAP4.abort, imaplib.IMAP4.error) as err:
            last_err = err
            if i < attempts and sleeper is not None:
                sleeper(delay * (backoff ** (i - 1)))
    raise MailboxUnreachable(
        f"the IMAP server at {settings.get('host', '?')}:{settings.get('port', '?')} is "
        f"unreachable after {attempts} attempts "
        f"({type(last_err).__name__}: {last_err}) - failing closed, nothing was touched")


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
