"""S2 contract tests (A12): the direct-connection Drive adapter against the
recorded, sanitized Drive API fixtures — served by a local fake Drive API
server over real HTTP so the adapter's real transport runs.

No real Google account, no credentials, no network beyond 127.0.0.1. The
scenario is fixtures/drive_contracts (see its README). A11 (the live sign-in
on the owner's real account) is a separate, owner-gated live row.
"""
from __future__ import annotations

import pathlib
import sqlite3

import pytest

from tests.fake_drive import FakeDriveServer

ACCOUNT = "fixture@example.com"
AURORA_ID = "1v4rS9pYCuBbq4fEeOaYcOQ2WlIhjKxLmNpQrStUvW"
LAUNCH_ID = "2w5sT0qZDvCcR5gFfPbZdPR3XmJiKLyMnOrQsTtVw"
DECK_ID = "3x6uU1rAEwDdS6hGgQcAeQS4YnKjLMzNoPsRuUuW"
BRIEF_ID = "4y7vV2sBFxEeT7iIhRdBfRT5ZoLkMNzOpQsTtVw"
Q1_ID = "9b2zZ6wEFyDdS0kKgVFaHT3ZqNmOPbPcQrTtVvWx"


def _drive():
    try:
        from folderchat import drive
    except ModuleNotFoundError:
        pytest.fail(
            "folderchat.drive is missing: the direct Drive connection (D3(b), A12) "
            "— adapter, pagination, export, canDownload, token refresh, backoff — "
            "does not exist yet")
    return drive


@pytest.fixture(scope="module")
def server():
    srv = FakeDriveServer().start()
    yield srv
    srv.stop()


class _Sleeper:
    """Records backoff sleeps instead of sleeping (deterministic backoff test)."""

    def __init__(self):
        self.sleeps: list[float] = []

    def __call__(self, seconds):
        self.sleeps.append(seconds)


@pytest.fixture
def sleeper():
    return _Sleeper()


def _client(server, token_store, sleeper=None):
    drive = _drive()
    return drive.DriveClient(token_store, ACCOUNT, base_url=server.url,
                             token_uri=f"{server.url}/o/oauth2/token",
                             sleeper=sleeper if sleeper is not None else (lambda s: None))


def _store_with_token(mem_keyring):
    drive = _drive()
    store = drive.TokenStore(ACCOUNT)
    store.store("ya29.stale-access-token", "1//fixture-refresh-token")
    return store


# ---------------------------------------------------------------- files.list
def test_files_list_paginates_every_file_once(server, mem_keyring):
    client = _client(server, _store_with_token(mem_keyring))
    files = client.list_files()
    ids = [f["id"] for f in files]
    assert len(ids) == len(set(ids)) == 5, "both pages, every file exactly once"
    assert set(ids) == {AURORA_ID, LAUNCH_ID, DECK_ID, BRIEF_ID, "5z8wW3tCGyFfU8jJiSEcGSU6ApMlNOaNpRtUuWvX"}
    assert any(p.startswith("/drive/v3/files") and "page-2-token" in p for p in server.paths()), \
        "the adapter must follow the nextPageToken"


# ---------------------------------------------------------------- export
def test_export_google_doc_sheet_slides(server, mem_keyring):
    client = _client(server, _store_with_token(mem_keyring))
    by_id = {f["id"]: f for f in client.list_files()}
    doc = client.export(by_id[AURORA_ID])
    assert "12,400 dollars" in doc, doc
    sheet = client.export(by_id[LAUNCH_ID])
    assert "spring launch,8000" in sheet, sheet
    deck = client.export(by_id[DECK_ID])
    assert "March 2 to March 20" in deck, deck


def test_download_plain_file(server, mem_keyring):
    client = _client(server, _store_with_token(mem_keyring))
    by_id = {f["id"]: f for f in client.list_files()}
    raw = client.download(by_id[BRIEF_ID])
    assert b"renews on 2027-03-01" in raw


def test_permissions_recorded(server, mem_keyring):
    client = _client(server, _store_with_token(mem_keyring))
    perms = client.list_permissions(BRIEF_ID)
    roles = {p["role"] for p in perms}
    assert roles == {"owner", "reader"}, perms


# ---------------------------------------------------------------- token refresh
def test_401_refreshes_token_and_retries(server, mem_keyring):
    server.fail_mode = "401_once"
    try:
        client = _client(server, _store_with_token(mem_keyring))
        files = client.list_files()
        assert len(files) == 5, "after the one-time 401 the request must succeed"
        assert any(p == "/o/oauth2/token" for _, p, _ in server.requests), \
            "the adapter must refresh the token at the OAuth endpoint"
        assert "ya29.fixture-refreshed-access-token" in server.tokens_seen, \
            "the refreshed access token must be used on the retry"
    finally:
        server.fail_mode = None


# ---------------------------------------------------------------- backoff
def test_429_backoff_honours_retry_after(server, mem_keyring, sleeper):
    server.fail_mode = "429_twice"
    try:
        client = _client(server, _store_with_token(mem_keyring), sleeper=sleeper)
        assert len(client.list_files()) == 5
        assert sleeper.sleeps == [1.0, 2.0], \
            f"backoff must honour Retry-After then back off exponentially: {sleeper.sleeps}"
    finally:
        server.fail_mode = None


def test_persistent_403_fails_closed(server, mem_keyring, sleeper):
    server.fail_mode = "403_forever"
    try:
        drive = _drive()
        client = drive.DriveClient(_store_with_token(mem_keyring), ACCOUNT,
                                   base_url=server.url, sleeper=sleeper, max_retries=4)
        with pytest.raises(drive.DriveError, match="403"):
            client.list_files()
        assert len(sleeper.sleeps) == 4, "bounded retries, then a visible failure — never a silent skip"
    finally:
        server.fail_mode = None


# ---------------------------------------------------------------- the direct source
@pytest.fixture
def direct_state(tmp_path, shared_embedder, server, mem_keyring):
    """A fresh data dir whose direct source has been synced once (full list)."""
    drive = _drive()
    from folderchat import db
    from folderchat.config import load_limits

    data_dir = tmp_path / "data"
    conn = db.open_db(data_dir, dim=shared_embedder.dim)
    store = drive.TokenStore(ACCOUNT)
    store.store("ya29.stale-access-token", "1//fixture-refresh-token")
    client = drive.DriveClient(store, ACCOUNT, base_url=server.url, sleeper=lambda s: None)
    report = drive.sync_direct_source(conn, shared_embedder, client, load_limits(), data_dir)
    return data_dir, conn, client, report


def test_direct_sync_indexes_exports_and_lists(direct_state):
    data_dir, conn, client, report = direct_state
    conn.row_factory = sqlite3.Row
    rows = {r["relpath"]: r for r in conn.execute(
        "SELECT relpath, status, skip_reason, drive_id, drive_link, drive_shared, drive_owner, "
        "drive_can_download FROM files").fetchall()}
    assert set(rows) == {"Aurora Notes", "Launch Tracker", "Strategy Deck", "shared_brief.md",
                         "confidential_report.pdf"}, sorted(rows)
    for name in ("Aurora Notes", "Launch Tracker", "Strategy Deck", "shared_brief.md"):
        assert rows[name]["status"] == "indexed", (name, dict(rows[name]))
        assert rows[name]["drive_link"].startswith("https://drive.google.com/file/d/")
    conf = rows["confidential_report.pdf"]
    assert conf["status"] == "listed", "canDownload=false files are listed, never indexed (D7)"
    assert "cannot be downloaded" in (conf["skip_reason"] or "").lower()
    assert conf["drive_can_download"] == 0, "capabilities.canDownload is recorded (D7)"
    brief = rows["shared_brief.md"]
    assert brief["drive_shared"] == 1 and brief["drive_owner"] == "owner@acme.example", \
        "owner + sharing state are recorded (D7)"
    chunk = conn.execute(
        "SELECT c.text FROM chunks c JOIN files f ON c.file_id=f.id WHERE f.relpath='Aurora Notes'").fetchone()
    assert chunk and "12,400 dollars" in chunk[0], "the exported Google Doc text must be indexed"
    # D9: downloaded/exported content lives only in the index — no temp leftovers
    tmp_dir = data_dir / "tmp"
    leftovers = list(tmp_dir.rglob("*")) if tmp_dir.is_dir() else []
    assert leftovers == [], f"temp files must be deleted after text extraction (D9): {leftovers}"


def test_direct_sync_no_copy_of_drive_content_in_data_dir(direct_state):
    data_dir, conn, client, report = direct_state
    allowed = {"index.db", "index.db-wal", "index.db-shm"}  # sqlite's own WAL sidecars
    for p in pathlib.Path(data_dir).rglob("*"):
        if p.is_file() and p.name not in allowed:
            pytest.fail(f"unexpected file in the data dir (D9 — only the index lives here): {p}")


def _counting(client_embedder):
    return client_embedder


def test_direct_sync_changes_update_only_affected_files(server, direct_state, shared_embedder):
    """A13 via the Changes API fixtures: an edit re-exports only that file, a new
    file is indexed, an unshared file is purged — no full re-index."""
    drive = _drive()
    from folderchat.config import load_limits

    data_dir, conn, client, report = direct_state

    class Counting:
        def __init__(self, inner):
            self.inner, self.batches, self.texts = inner, 0, []

        def encode_passages(self, texts):
            self.batches += 1
            self.texts.extend(texts)
            return self.inner.encode_passages(texts)

        @property
        def dim(self):
            return self.inner.dim

    counting = Counting(shared_embedder)
    rep = drive.sync_direct_source(conn, counting, client, load_limits(), data_dir)
    assert rep.reindexed == 1 and rep.indexed == 1 and rep.purged == 1, rep.summary()
    assert rep.unchanged == 3, rep.summary()
    assert counting.batches >= 1
    assert all("wrap-up" in t or "Q1 plan" in t or "hiring" in t for t in counting.texts), \
        "only the changed/new files may be re-embedded"
    row = conn.execute("SELECT text FROM chunks c JOIN files f ON c.file_id=f.id "
                       "WHERE f.relpath='Launch Tracker'").fetchone()
    assert row and "winter wrap-up" in row[0], "the edited sheet's revision 2 must be indexed"
    gone = conn.execute("SELECT COUNT(*) FROM files WHERE drive_id=?", (AURORA_ID,)).fetchone()[0]
    assert gone == 0, "the unshared (removed) file must be purged and never cited again"
    new = conn.execute("SELECT COUNT(*) FROM chunks c JOIN files f ON c.file_id=f.id "
                       "WHERE f.relpath='Q1 plan'").fetchone()[0]
    assert new > 0, "the new file from the change stream must be indexed"


def test_direct_source_requests_are_read_only(server, direct_state, shared_embedder):
    """A15, dynamic: every request the adapter actually made during the sync
    was a GET to a Drive endpoint, or the POST to the OAuth token endpoint —
    the app never issues a Drive write call."""
    from folderchat.config import load_limits

    drive = _drive()
    data_dir, conn, client, report = direct_state
    server.reset_requests()
    drive.sync_direct_source(conn, shared_embedder, client, load_limits(), data_dir)
    assert server.requests, "the sync must have spoken to the fake Drive API"
    for method, path, _ in server.requests:
        if path == "/o/oauth2/token":
            assert method == "POST", "only the OAuth token endpoint may be a POST"
            continue
        assert method == "GET", f"a Drive write call was issued: {method} {path}"
        assert "/upload" not in path, "the Drive multipart upload endpoint must never be used"


def test_disconnect_direct_purges_chunks_and_token(server, direct_state, mem_keyring):
    drive = _drive()
    data_dir, conn, client, report = direct_state
    sid = conn.execute("SELECT id FROM sources WHERE kind='drive_direct'").fetchone()[0]
    before = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    assert before > 0
    drive.disconnect_source(conn, int(sid))
    assert conn.execute("SELECT COUNT(*) FROM sources WHERE kind='drive_direct'").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0, \
        "'Disconnect Drive' purges every chunk of the source (D9)"
    assert drive.TokenStore(ACCOUNT).get() is None, "the cached token is deleted from the keyring"
    conn.close()
