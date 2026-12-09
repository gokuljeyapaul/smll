"""The IMAP connection (D3's default path): the thin stdlib imaplib wrapper the
EXECUTOR uses to save approved drafts (APPEND to the Drafts folder with the
Draft flag) and the S3 sync/executor surface: LIST, EXAMINE + STATUS
(UIDVALIDITY/UIDNEXT), UID SEARCH, paged UID FETCH with BODY.PEEK (reads never
mark messages seen - A13), UID STORE +FLAGS (approved labels), UID MOVE
(approved archive), and bounded-retry connects that fail CLOSED with a visible
error. NO SEND anywhere (A09's audit scans this tree). Credentials come from
the OS keyring or the environment only (G3: no real credentials in git; tests
use the local fake server's synthetic pair).

I151 (issue #151, the email-client-engineering posture 9): TLS is verified,
always, and it is the default. Every SSL connect runs through an explicitly
VERIFIED context (ssl.create_default_context with check_hostname=True and
CERT_REQUIRED written here, not inherited from the interpreter version -
imaplib's own default context historically did no verification), with an
optional custom CA bundle path for self-hosted mail servers (a trust ANCHOR,
never a switch that turns verification off). Plaintext is the loopback
test-server shape only: 127.0.0.1/localhost/::1, matching the /connect form's
rule (#150), or the explicit test-only flag - every other host is refused
with a visible error before any socket is opened. No STARTTLS path exists;
if one is ever added it needs starttls(ssl_context=<this verified context>).
"""
from __future__ import annotations

import email.policy
import email.utils
import imaplib
import re
import ssl
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

from inboxpilot.config import imap_settings


class MailboxUnreachable(RuntimeError):
    """The visible fail-closed connect error after BOUNDED retries (A13) - and
    the I151 immediate refusals (a certificate that failed verification,
    plaintext to a non-loopback host, an unusable CA bundle): never retried."""


# I151: the plaintext allowance - exactly the loopback set the /connect form
# enforces (#150): the fake test server's shape, nothing else.
_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def _is_loopback_host(host: str) -> bool:
    """Is this the loopback plaintext allowance? 127.0.0.1, localhost or ::1
    (case-insensitive) - the same set the web form's TLS-off rule allows."""
    return host.strip().lower() in _LOOPBACK_HOSTS


def _verified_tls_context(ca_bundle: str | None = None) -> ssl.SSLContext:
    """The I151 verified TLS context: ``ssl.create_default_context``, with its
    defaults (``check_hostname=True``, ``CERT_REQUIRED``) set EXPLICITLY so the
    guarantee lives in this code, not in the interpreter version - imaplib's
    own default context (``ssl._create_stdlib_context``) historically skipped
    certificate verification entirely. ``ca_bundle`` is the optional custom
    CA bundle path for self-hosted mail servers (``None``/empty = the system
    default trust store); a path that cannot be loaded fails closed, visibly."""
    try:
        ctx = (ssl.create_default_context(cafile=ca_bundle) if ca_bundle
               else ssl.create_default_context())
    except (OSError, ssl.SSLError) as err:
        raise MailboxUnreachable(
            f"the configured IMAP CA bundle {ca_bundle!r} could not be loaded ({err}) - "
            "failing closed, nothing was touched; the mailbox password was NOT sent") from err
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def _connect_verified(host: str, port: int, ca_bundle: str | None) -> imaplib.IMAP4_SSL:
    """Open the verified-TLS IMAP session (I151). A server whose certificate
    the configured trust anchors do not verify - self-signed, an unknown
    issuer - is REFUSED at the handshake with the visible ``certificate verify
    failed`` error: the LOGIN (the password) never crosses the network to an
    impersonated server."""
    try:
        return imaplib.IMAP4_SSL(host, port, ssl_context=_verified_tls_context(ca_bundle))
    except ssl.SSLCertVerificationError as err:
        raise MailboxUnreachable(
            f"IMAP TLS to {host}:{port}: certificate verify failed ({err}) - the server's "
            "certificate is not trusted (self-signed or an unknown issuer); the password "
            "was NOT sent and nothing was touched") from err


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
                 ssl: bool = True, ssl_ca_bundle: str | None = None,
                 test_only_plaintext: bool = False) -> None:
        """I151: TLS is the DEFAULT and it is VERIFIED. ``ssl=True`` goes
        through ``_connect_verified`` (an explicitly verified context, with the
        optional ``ssl_ca_bundle`` trust anchor for self-hosted servers);
        ``ssl=False`` is the loopback test-server shape only - refused for
        every other host with a visible error before any socket is opened,
        unless ``test_only_plaintext`` (the explicit TEST-ONLY flag: a test
        server bound to another interface; never set in product code) says
        otherwise. There is no parameter that turns verification off."""
        self._imap: imaplib.IMAP4 | imaplib.IMAP4_SSL
        if ssl:
            self._imap = _connect_verified(host, port, ssl_ca_bundle)
        else:
            if not _is_loopback_host(host) and not test_only_plaintext:
                raise MailboxUnreachable(
                    f"plaintext IMAP to {host}:{port} refused - TLS is required for every "
                    "non-loopback host (the password would cross the network in the clear); "
                    "plaintext is the loopback test-server shape only")
            self._imap = imaplib.IMAP4(host, port)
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
    def from_settings(cls, settings: dict[str, Any]) -> ImapConn:
        """I154: build the session from RESOLVED settings - the recorded
        `connect` state + the keyring/env password (``credentials.
        resolve_mailbox``) or any settings dict of the same shape. The one
        constructor every product path (sync, web approval, CLI) shares, so
        the resolution lives in ONE place."""
        return cls(str(settings["host"]), int(str(settings["port"])),
                   str(settings["user"]), str(settings["password"]),
                   ssl=bool(settings["ssl"]),
                   ssl_ca_bundle=(str(settings.get("ca_bundle") or "") or None))

    @classmethod
    def from_env(cls) -> ImapConn:
        """The env-only shape (the CI/tests contract; the settings identical
        to ``imap_settings``). The product paths resolve through
        ``credentials.resolve_mailbox`` instead (I154)."""
        return cls.from_settings(imap_settings())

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
                            ssl=bool(settings.get("ssl", True)),
                            ssl_ca_bundle=(str(settings.get("ca_bundle") or "") or None))
            return conn, i
        except MailboxUnreachable:
            # I151: the product's own fail-closed refusals - a certificate that
            # failed verification, plaintext to a non-loopback host, an unusable
            # CA bundle - are NOT transient: never retried, never re-sent.
            raise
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
