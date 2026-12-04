"""S2 integration — the Drive surface of the web UI over real HTTP.

Drives `folderchat serve` as a subprocess (never imports the app in-process)
with stdlib http.client, exactly like tests/integration/test_webapp_http.py — so
at RED time every test fails on the missing Drive behaviour (no Drive card, 404
endpoints), never on an import.
"""
from __future__ import annotations

import pathlib
import shutil
import urllib.parse

import pytest

from tests.conftest import DRIVE_MIRROR
from tests.helpers import cli_run, http_get, http_post, sse_events, start_server, stop_server

QUESTION = "What is the per-diem meal reimbursement limit?"
ACME_Q = "When does the ACME master services agreement renew?"


@pytest.fixture(scope="module")
def drive_server(tmp_path_factory):
    """One server whose data dir has the synced mirror indexed once."""
    state: dict = {}

    def start():
        if "srv" not in state:
            data_dir = tmp_path_factory.mktemp("drive-web") / "data"
            root = data_dir.parent / "GoogleDrive-fixture@example.com"
            shutil.copytree(DRIVE_MIRROR, root)
            r = cli_run(data_dir, ["drive", "add", str(root)])
            assert r.returncode == 0, f"drive add failed at fixture setup:\n{r.stdout}\n{r.stderr}"
            state["root"] = root
            state["srv"] = start_server(data_dir)
        return state

    class Lazy:
        def __getattr__(self, name):
            return getattr(start()["srv"], name)

    yield Lazy()
    if "srv" in state:
        stop_server(state["srv"])


def _post(srv, path, form: dict, timeout: float = 600):
    body = urllib.parse.urlencode(form).encode()
    return http_post(srv.url(path), body, "application/x-www-form-urlencoded",
                     headers={"X-Folderchat": "1"}, timeout=timeout)


def test_sources_page_offers_synced_drive_and_hides_direct(drive_server):
    status, body, _ = http_get(drive_server.url("/sources"))
    assert status == 200, body[:400]
    assert "Google Drive" in body and "Add folder" in body and "no sign-in" in body, \
        "the synced Drive folder is the default, zero-setup way in (D3(a))"
    assert "Connect Drive directly" not in body, \
        "with no OAuth client config the direct option must be hidden (A25)"
    assert "no client config" in body.lower() or "synced" in body.lower(), body[:800]


def test_sources_page_lists_shortcuts_with_reason_and_link(drive_server):
    status, body, _ = http_get(drive_server.url("/sources"))
    assert "Google-native file: connect Drive directly" in body, body[:800]
    assert "https://drive.google.com/file/d/1v4rS9pYCuBbq4fEeOaYcOQ2WlIhjKxLmNpQrStUvW/view" in body
    assert "contractor@example.com" not in body, "the untrusted email must never be shown"


def test_sync_now_updates_status(drive_server):
    status, body, _ = http_get(drive_server.url("/sources"))
    assert "Last synced" in body or "last synced" in body, body[:800]
    status, body, _ = _post(drive_server, "/drive/sync", {})
    assert status == 200, body[:400]
    assert "unchanged" in body.lower() or "synced" in body.lower(), body[:600]
    status, body, _ = http_get(drive_server.url("/sources"))
    assert "last synced" in body.lower(), body[:800]


def test_ask_cites_synced_drive_file_with_readable_location(drive_server):
    q = urllib.parse.quote(QUESTION)
    events = list(sse_events(drive_server.url(f"/ask/stream?q={q}&mode=passages"), timeout=180))
    kinds = [e[0] for e in events]
    assert "done" in kinds, kinds
    done = "".join(e[1] for e in events if e[0] == "done")
    share = "".join(e[1] for e in events if e[0] == "passage")
    assert "expense_policy.md" in share or "expense_policy.md" in done, done[:600]
    assert "Google Drive › My Drive › Policies › expense_policy.md" in done, \
        "the share text must use the readable Drive location for synced files (D4)"
    assert "file://" not in done, "a synced Drive file is not a machine-local file:// link"


def test_viewer_shows_drive_location(drive_server):
    import sqlite3

    data_dir = pathlib.Path(drive_server.data_dir)
    conn = sqlite3.connect(str(data_dir / "index.db"))
    chunk_id = conn.execute(
        "SELECT c.id FROM chunks c JOIN files f ON c.file_id=f.id "
        "WHERE f.relpath LIKE '%expense_policy%' LIMIT 1").fetchone()
    conn.close()
    assert chunk_id, "the synced drive file must be indexed"
    status, body, _ = http_get(drive_server.url(f"/view/{chunk_id[0]}"))
    assert status == 200, body[:300]
    assert "Google Drive › My Drive › Policies › expense_policy.md" in body, body[:800]


def test_unshared_file_gone_from_web_after_sync(drive_server):
    root = pathlib.Path(drive_server.data_dir).parent / "GoogleDrive-fixture@example.com"
    acme = root / "My Drive" / "Shared with me" / "acme_msa.md"
    assert acme.is_file()
    acme.unlink()
    status, body, _ = _post(drive_server, "/drive/sync", {})
    assert status == 200, body[:400]
    assert "purged 1" in body and "Synced your Drive folders" in body, body[:600]
    q = urllib.parse.quote(ACME_Q)
    events = list(sse_events(drive_server.url(f"/ask/stream?q={q}&mode=passages"), timeout=180))
    done = "".join(e[1] for e in events if e[0] in ("done", "passage"))
    assert "acme_msa" not in done, "the unshared file must never be cited again after sync"


def test_remove_synced_source_purges(drive_server):
    import sqlite3

    data_dir = pathlib.Path(drive_server.data_dir)
    conn = sqlite3.connect(str(data_dir / "index.db"))
    sid = conn.execute("SELECT id FROM sources WHERE kind='drive_synced'").fetchone()[0]
    before = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    conn.close()
    status, body, _ = _post(drive_server, f"/sources/{sid}/remove", {})
    assert status == 200, body[:300]
    conn = sqlite3.connect(str(data_dir / "index.db"))
    after = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    gone = conn.execute("SELECT COUNT(*) FROM sources WHERE kind='drive_synced'").fetchone()[0]
    conn.close()
    assert after == 0 and gone == 0, (before, after)


def test_add_synced_via_http_and_later_reset(tmp_path):
    """The whole web loop on a fresh server: add the synced folder through the
    UI, see the source, reset everything from the UI, and the app is fresh."""
    data_dir = tmp_path / "data"
    srv = start_server(data_dir)
    try:
        root = tmp_path / "GoogleDrive-fixture@example.com"
        shutil.copytree(DRIVE_MIRROR, root)
        status, body, _ = http_get(srv.url("/sources"))
        assert "Google Drive" in body and "Add folder" in body and "no sign-in" in body
        status, body, _ = _post(srv, "/drive/add-synced", {"path": str(root)})
        assert status == 200, body[:400]
        assert "Google Drive (synced folder)" in body and "expense_policy.md" in body.lower(), body[:600]
        assert "Google-native file: connect Drive directly" in body
        status, body, _ = _post(srv, "/reset", {})
        assert status == 200, body[:400]
        assert "cleared" in body.lower(), body[:600]
        status, body, _ = http_get(srv.url("/sources"))
        # the always-present Drive OFFER card may remain (it is the way in),
        # but the source itself must be gone: no files, no rows, no sync status
        assert "expense_policy.md" not in body.lower(), "reset must leave no sources behind"
        assert "Last synced" not in body and "Remove folder" not in body, \
            "reset must leave no source rows behind"
        assert not (data_dir / "index.db").exists() or _sources_empty(data_dir)
    finally:
        stop_server(srv)


def _sources_empty(data_dir) -> bool:
    import sqlite3

    conn = sqlite3.connect(str(data_dir / "index.db"))
    n = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
    conn.close()
    return n == 0


def test_direct_connect_hidden_even_when_posted_without_config(tmp_path):
    """A25, negative: the connect endpoint refuses without the OAuth client
    config even if someone posts to it directly."""
    data_dir = tmp_path / "data"
    srv = start_server(data_dir)
    try:
        status, body, _ = _post(srv, "/drive/connect", {})
        assert status == 403, (status, body[:300])
        assert "isn't set up" in body.lower() and "synced" in body.lower(), \
            "the refusal must name the config and point to the synced-folder option"
    finally:
        stop_server(srv)
