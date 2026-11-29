"""S2 unit tests — the direct-connection option (D3(b)).

The live sign-in on the owner's real account is A11 (a live row, owner-gated,
NOT_RUN without the owner's OAuth client config and test account). Everything
deterministic around it is tested here: the refusal without a client config,
the read-only auth URL shape, the code exchange (against the fake OAuth
endpoint), and the token store (keyring) semantics.
"""
from __future__ import annotations

import json
import urllib.parse

import pytest


def _drive():
    try:
        from folderchat import drive
    except ModuleNotFoundError:
        pytest.fail(
            "folderchat.drive is missing: the direct Drive connection option "
            "(D3(b)) does not exist yet — connect, the OAuth flow and the token "
            "store cannot be refused/offered as the plan requires")
    return drive


FAKE_SECRETS = {
    "installed": {
        "client_id": "fixture-client-id.apps.googleusercontent.com",
        "project_id": "fixture-project",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "client_secret": "fixture-client-secret",
        "redirect_uris": ["http://localhost"],
    }
}


@pytest.fixture
def secrets_file(tmp_path, monkeypatch):
    p = tmp_path / "client_secrets.json"
    p.write_text(json.dumps(FAKE_SECRETS), encoding="utf-8")
    monkeypatch.setenv("FOLDERCHAT_GOOGLE_CLIENT_SECRETS", str(p))
    return p


def test_load_client_secrets_env(secrets_file):
    drive = _drive()
    secrets = drive.load_client_secrets()
    assert secrets and secrets["installed"]["client_id"] == "fixture-client-id.apps.googleusercontent.com"


def test_load_client_secrets_absent(monkeypatch):
    drive = _drive()
    monkeypatch.delenv("FOLDERCHAT_GOOGLE_CLIENT_SECRETS", raising=False)
    assert drive.load_client_secrets() is None


def test_connect_refused_without_client_config(monkeypatch):
    """D3(b): without the owner's OAuth client config the direct connection is
    refused with the synced-folder alternative named — the option may never
    half-work or ask for anything else."""
    drive = _drive()
    monkeypatch.delenv("FOLDERCHAT_GOOGLE_CLIENT_SECRETS", raising=False)
    with pytest.raises(drive.DriveUnavailable) as exc:
        drive.run_connect_flow(None)
    msg = str(exc.value)
    assert "FOLDERCHAT_GOOGLE_CLIENT_SECRETS" in msg, msg
    assert "synced" in msg.lower(), f"the refusal must point to the synced-folder option: {msg}"


def test_auth_url_requests_read_only_scope(secrets_file):
    drive = _drive()
    secrets = drive.load_client_secrets()
    url = drive.build_auth_url(secrets, redirect_uri="http://localhost:53682", state="st4te")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert url.startswith("https://accounts.google.com/o/oauth2/auth")
    assert q["client_id"] == ["fixture-client-id.apps.googleusercontent.com"]
    assert q["scope"] == ["https://www.googleapis.com/auth/drive.readonly"], \
        "only the read-only Drive scope may be requested (A15)"
    assert q["access_type"] == ["offline"] and q["prompt"] == ["consent"], \
        "offline access + consent are required to obtain a refresh token"
    assert q["redirect_uri"] == ["http://localhost:53682"]
    assert "drive.file" not in url and "auth/drive\"" not in url


def test_code_exchange_stores_token(secrets_file, mem_keyring):
    """The code exchange runs against the fake OAuth endpoint (recorded
    fixture token_exchange.json) and the token lands in the keyring — never on
    disk."""
    from tests.fake_drive import FakeDriveServer

    drive = _drive()
    srv = FakeDriveServer().start()
    try:
        secrets = drive.load_client_secrets()
        # point the token exchange at the fake OAuth endpoint
        secrets["installed"]["token_uri"] = f"{srv.url}/o/oauth2/token"
        token = drive.exchange_code(secrets, "4/fixture-auth-code", "http://localhost:53682")
        assert token["access_token"] == "ya29.fixture-first-access-token"
        assert token["refresh_token"] == "1//fixture-refresh-token"
        store = drive.TokenStore("fixture@example.com")
        store.store(token["access_token"], token["refresh_token"])
        got = store.get()
        assert got and got["refresh_token"] == "1//fixture-refresh-token"
        assert got["access_token"] == "ya29.fixture-first-access-token"
    finally:
        srv.stop()


def test_token_store_requires_usable_keyring():
    """D3: tokens live in the OS keyring. With no usable backend the store
    fails closed — a token is never written anywhere else."""
    import keyring
    from keyring.backends import fail

    keyring.set_keyring(fail.Keyring())  # type: ignore[attr-defined]
    drive = _drive()
    with pytest.raises(drive.DriveUnavailable, match="keyring"):
        drive.TokenStore("fixture@example.com").store("t", "r")


def test_token_store_roundtrip_and_delete(mem_keyring):
    drive = _drive()
    store = drive.TokenStore("roundtrip@example.com")
    store.store("access-1", "refresh-1")
    assert store.get() == {"access_token": "access-1", "refresh_token": "refresh-1"}
    store.update_access("access-2")
    got = store.get()
    assert got is not None and got["access_token"] == "access-2"
    assert got["refresh_token"] == "refresh-1", "a refresh survives an access-token update"
    store.delete()
    assert store.get() is None


def test_reset_purges_stored_tokens(mem_keyring, data_dir):
    """A23: `folderchat reset` deletes every stored token (OS keyring entries
    included) — every account the app ever registered, plus every direct
    source still in the index."""
    drive = _drive()
    # tokens are only ever created by flows that also register the account
    # (connect / direct sync) — mirror that here for both accounts
    drive.TokenStore("purge@example.com").store("a", "r")
    from folderchat import db

    conn = db.open_db(data_dir)
    drive.register_account(conn, "purge@example.com")
    conn.close()
    drive.TokenStore("another@example.com").store("a", "r")
    conn = db.open_db(data_dir)
    drive.register_account(conn, "another@example.com")
    conn.close()
    drive.purge_all_tokens()  # the reset path
    assert drive.TokenStore("purge@example.com").get() is None
    assert drive.TokenStore("another@example.com").get() is None
