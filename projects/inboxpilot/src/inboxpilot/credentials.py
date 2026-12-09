"""The credential store (D3/G3, S3): the mailbox app password lives in the OS
keyring (macOS Keychain / Windows Credential Manager / a Linux desktop keyring
via the `keyring` package) - never in git, logs, the store file or any report.
Non-secret settings (host/port/user/ssl) persist in the store's meta table;
the password does NOT. On a headless host keyring resolves to its fail backend
and the product refuses to store credentials - VISIBLY, by design (the
folderchat lesson: no silent plaintext fallback). The INBOXPILOT_IMAP_PASSWORD
env var stays the documented test/CI path (the synthetic contract pair only)
and is read, never written, by this module."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

KEYRING_SERVICE = "inboxpilot"

PASSWORD_ENV = "INBOXPILOT_IMAP_PASSWORD"


class MailboxCredentialsError(RuntimeError):
    """The visible fail-closed credential error (no usable keyring backend)."""


def _keyring() -> Any:
    import keyring  # deferred: RED-time suites must not import this at module level

    return keyring


def _backend_name(backend: object) -> str:
    return type(backend).__module__ + "." + type(backend).__name__


def keyring_backend_name() -> str:
    """Which backend keyring resolved on THIS machine (doctor/report surface)."""
    return _backend_name(_keyring().get_keyring())


def _keyring_usable() -> bool:
    backend = _keyring().get_keyring()
    name = _backend_name(backend).lower()
    return "fail" not in name and "null" not in name


def store_mailbox_password(user: str, password: str) -> str:
    """Store the app password in the OS keyring under the inboxpilot service.
    Fails CLOSED and visibly when no usable backend exists (headless host):
    nothing is written anywhere else."""
    if not user or not password:
        raise MailboxCredentialsError("refusing to store an empty credential")
    if not _keyring_usable():
        raise MailboxCredentialsError(
            "no usable OS keyring backend on this machine - the mailbox password is "
            "NOT stored (it never falls back to a plaintext file). Set it in the "
            "environment or run `connect --no-keyring` on headless machines.")
    _keyring().set_password(KEYRING_SERVICE, user, password)
    return f"OS keyring ({keyring_backend_name()})"


def get_mailbox_password(user: str, allow_env: bool = True) -> str:
    """The mailbox app password: the OS keyring first, then the documented env
    fallback. LookupError (visible) when neither holds a credential - callers
    fail closed with their own message."""
    if user and _keyring_usable():
        found: str | None = _keyring().get_password(KEYRING_SERVICE, user)
        if found:
            return str(found)
    if allow_env:
        env_pw = os.environ.get(PASSWORD_ENV, "").strip()
        if env_pw:
            return env_pw
    raise LookupError(f"no mailbox password for {user!r} in the OS keyring or "
                       f"{PASSWORD_ENV} (G3: credentials live there, never in git)")


def delete_mailbox_password(user: str) -> None:
    """Remove the stored credential (idempotent; disconnects the mailbox)."""
    if user and _keyring_usable():
        try:
            _keyring().delete_password(KEYRING_SERVICE, user)
        except Exception:  # noqa: BLE001 - a missing entry must never raise
            pass


def password_source(user: str) -> str:
    """Where the password would come from right now: keyring | env | none."""
    if user and _keyring_usable():
        try:
            if _keyring().get_password(KEYRING_SERVICE, user):
                return "keyring"
        except Exception:  # noqa: BLE001 - backend probe failures mean 'not here'
            pass
    if os.environ.get(PASSWORD_ENV, "").strip():
        return "env"
    return "none"


def connect_mailbox(store_path: Path | str, store_password_in_keyring: bool = True,
                    retry_attempts: int = 3, retry_delay: float = 1.0,
                    folders: str | None = None,
                    settings: dict[str, object] | None = None,
                    password: str | None = None
                    ) -> dict[str, Any]:
    """The `connect` product path: verify the mailbox by connecting (bounded
    retries) and listing folders, persist the NON-secret settings in the
    store's meta, and store the password in the OS keyring (refused visibly on
    a headless host unless --no-keyring chose the env path). Returns the report
    the CLI prints (the password itself never appears in it - G3).

    I150 (issue #150): the WEB path passes the validated request settings and
    the password EXPLICITLY (``settings=``/``password=``) - no request value
    ever reaches the process environment; the CLI keeps the env/terminal
    path (both None). The settings persist in ONE store transaction so two
    concurrent connects can never interleave into a mixed row."""
    from inboxpilot.config import imap_settings
    from inboxpilot.imapconn import connect_imap
    from inboxpilot.store import Store

    settings = dict(settings) if settings is not None else dict(imap_settings())
    user = str(settings["user"])
    if password is not None:
        password = str(password).strip()
        if not password:
            raise MailboxCredentialsError("no app password provided - connect refused")
    else:
        password = os.environ.get(PASSWORD_ENV, "").strip()
        if not password and not sys.stdin.isatty():
            raise MailboxCredentialsError(
                f"no app password available: set {PASSWORD_ENV} or run connect on a "
                "terminal to be prompted (credentials never appear on the command line)")
        if not password and sys.stdin.isatty():
            import getpass

            password = getpass.getpass(f"App password for {user}: ").strip()
        if not password:
            raise MailboxCredentialsError("no app password provided - connect refused")
    settings["password"] = password

    stored_note = "environment (INBOXPILOT_IMAP_PASSWORD) - not stored in the OS keyring"
    if store_password_in_keyring:
        stored_note = store_mailbox_password(user, password)

    conn, _used = connect_imap(settings, attempts=retry_attempts, delay=retry_delay)
    folder_list: list[str] = []
    try:
        folder_list = conn.list_folders()
    finally:
        conn.logout()

    store = Store(store_path)
    store.init_schema()
    meta = {"imap_host": str(settings["host"]),
            "imap_port": str(settings["port"]),
            "imap_user": user,
            "imap_ssl": "1" if settings["ssl"] else "0",
            # I151: the optional custom CA bundle path persists with the other
            # non-secret settings (the same one-transaction write)
            "imap_ca_bundle": str(settings.get("ca_bundle") or "")}
    if folders:
        meta["sync_folders"] = folders
    store.meta_set_many(meta)
    store.record_audit("connect", f"mailbox {user}@{settings['host']}:{settings['port']} "
                                   f"verified; password stored in: {stored_note}")
    return {"folders": folder_list, "password_stored_in_keyring": store_password_in_keyring,
            "password_home": stored_note, "settings": dict(settings),
            "keyring_backend": keyring_backend_name()}


def mailbox_status() -> dict[str, Any]:
    """Doctor/report surface: the credential state without any secret."""
    user = os.environ.get("INBOXPILOT_IMAP_USER", "").strip()
    return {"keyring_backend": keyring_backend_name(),
            "keyring_usable": _keyring_usable(),
            "password_source": password_source(user) if user else "none",
            "user": user or "(not connected)"}
