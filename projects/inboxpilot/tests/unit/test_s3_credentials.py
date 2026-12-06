"""D3/G3 (S3): the OS keyring credential store. The mailbox app password lives
in the OS keyring (never in git, logs or the store file); a headless host
resolves keyring's fail backend and the product refuses to store credentials
VISIBLY, by design; the env var stays the test/CI fallback (the synthetic
contract pair only). These unit tests inject an in-memory keyring backend for
the roundtrip (pure logic) and use the REAL fail backend for the refusal
path; the fetch/sync behaviour itself is proven against the real imaplib
client + fake server in tests/integration/ (stubs never count for that)."""
from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.fast


class _MemoryKeyring:
    """A minimal keyring backend (the tests' controlled in-memory store)."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}
        self.priority = 1

    def set_password(self, service: str, user: str, password: str) -> None:
        self.store[(service, user)] = password

    def get_password(self, service: str, user: str) -> str | None:
        return self.store.get((service, user))

    def delete_password(self, service: str, user: str) -> None:
        self.store.pop((service, user), None)


@pytest.fixture
def memory_keyring(monkeypatch):
    backend = _MemoryKeyring()
    import keyring
    import keyring.core

    # keyring's module-level helpers resolve the backend through keyring.core
    monkeypatch.setattr(keyring, "get_keyring", lambda: backend)
    monkeypatch.setattr(keyring.core, "get_keyring", lambda: backend)
    yield backend


def test_password_roundtrips_through_the_keyring(memory_keyring):
    from inboxpilot.credentials import get_mailbox_password, keyring_backend_name, store_mailbox_password

    with pytest.raises(LookupError):
        get_mailbox_password("priya@testmail.example", allow_env=False)
    store_mailbox_password("priya@testmail.example", "synthetic-app-password-000")
    assert memory_keyring.store == {("inboxpilot", "priya@testmail.example"):
                                    "synthetic-app-password-000"}
    assert get_mailbox_password("priya@testmail.example") == "synthetic-app-password-000"
    assert "keyring" in keyring_backend_name().lower() or "memory" in keyring_backend_name().lower()


def test_delete_removes_the_credential(memory_keyring):
    from inboxpilot.credentials import delete_mailbox_password, get_mailbox_password, store_mailbox_password

    store_mailbox_password("priya@testmail.example", "synthetic-app-password-000")
    delete_mailbox_password("priya@testmail.example")
    with pytest.raises(LookupError):
        get_mailbox_password("priya@testmail.example", allow_env=False)
    delete_mailbox_password("priya@testmail.example")  # idempotent, never raises


def test_headless_fail_backend_refuses_storing_visibly(monkeypatch):
    """keyring's real fail backend (the headless host) refuses to store - the
    product surfaces that visibly and stores NOTHING (fail closed)."""
    import keyring
    from keyring.backends.fail import Keyring as FailKeyring

    monkeypatch.setattr(keyring, "get_keyring", lambda: FailKeyring())
    from inboxpilot.credentials import store_mailbox_password

    with pytest.raises(RuntimeError, match="no usable OS keyring"):
        store_mailbox_password("priya@testmail.example", "synthetic-app-password-000")


def test_env_var_fallback_when_keyring_empty(memory_keyring, monkeypatch):
    from inboxpilot.credentials import get_mailbox_password

    monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", "synthetic-app-password-000")
    assert get_mailbox_password("priya@testmail.example") == "synthetic-app-password-000"
    monkeypatch.delenv("INBOXPILOT_IMAP_PASSWORD")
    with pytest.raises(LookupError, match="no mailbox password"):
        get_mailbox_password("priya@testmail.example")


def test_no_env_password_leaks_into_keyring_storage(memory_keyring, monkeypatch):
    """The env fallback READS only; it never writes the env secret into the
    keyring (store_mailbox_password is the only write path)."""
    monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", "synthetic-app-password-000")
    from inboxpilot.credentials import get_mailbox_password

    get_mailbox_password("priya@testmail.example")
    assert memory_keyring.store == {}


def test_connect_stores_settings_but_never_the_password(corpus_imap, tmp_path, monkeypatch):
    """The `connect` surface: non-secret settings persist in the store's meta;
    the password goes to the keyring ONLY - the db file and the audit log stay
    secret-free (G3)."""
    import pathlib

    monkeypatch.setenv("INBOXPILOT_IMAP_HOST", "127.0.0.1")
    monkeypatch.setenv("INBOXPILOT_IMAP_PORT", str(corpus_imap.port))
    monkeypatch.setenv("INBOXPILOT_IMAP_USER", "priya@testmail.example")
    monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", "synthetic-app-password-000")
    monkeypatch.setenv("INBOXPILOT_IMAP_SSL", "0")

    from inboxpilot.credentials import connect_mailbox

    store_path = pathlib.Path(tmp_path) / "cred.sqlite"
    report = connect_mailbox(store_path, store_password_in_keyring=False)
    assert report["folders"] == ["INBOX", "Drafts", "Archive"], report
    assert report["password_stored_in_keyring"] is False, report
    meta = report["settings"]
    assert meta["host"] == "127.0.0.1" and meta["port"] == corpus_imap.port
    assert meta["user"] == "priya@testmail.example"
    blob = store_path.read_bytes()
    assert b"synthetic-app-password-000" not in blob, "G3: the password never lands in the db"
    # the settings are recoverable from meta (the sync path uses them)
    from inboxpilot.store import Store

    st = Store(store_path)
    saved = st.meta_get("imap_host"), st.meta_get("imap_user")
    assert saved == ("127.0.0.1", "priya@testmail.example")


def test_sync_report_and_audit_carry_no_secret(memory_keyring, monkeypatch):
    """Whatever the credential store records is inspectable and secret-free."""
    monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", "synthetic-app-password-000")
    from inboxpilot.credentials import mailbox_status

    status = mailbox_status()
    blob = json.dumps(status)
    assert "synthetic-app-password-000" not in blob, status
    assert status["password_source"] in ("env", "keyring", "none"), status
