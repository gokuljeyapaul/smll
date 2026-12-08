"""S2 unit tests — the synced Drive folder semantics (A25, A13, A14).

Every behaviour here is real: the real pinned embedder (sync may never be
stubbed), the real fixture mirror on disk, the real SQLite index. At RED time
these fail on the missing folderchat.drive capability (the probe below turns
the missing module into a behavioural failure naming the missing capability).
"""
from __future__ import annotations

import errno
import json
import os
import pathlib
import sqlite3

import pytest

from tests.conftest import DRIVE_MIRROR

SHARED_REL = "My Drive/Shared with me/acme_msa.md"
QUESTION_ACME = "When does the ACME master services agreement renew?"


def _drive():
    try:
        from folderchat import drive
    except ModuleNotFoundError:
        pytest.fail(
            "folderchat.drive is missing: the Google Drive capability (issue #95 — synced "
            "folder by default, direct connection optional, respect sharing) does not exist, "
            "so `folderchat drive add/sync` and the Drive source semantics cannot work")
    return drive


def _open(data_dir, dim):
    from folderchat import db

    return db.open_db(data_dir, dim=dim)


def _rows(conn, sql, args=()):
    conn.row_factory = sqlite3.Row
    return conn.execute(sql, args).fetchall()


class _CountingEmbedder:
    """Instrumentation, not a stub: the real encoder runs; we only count calls."""

    def __init__(self, inner):
        self.inner = inner
        self.batches = 0
        self.texts: list[str] = []

    def encode_passages(self, texts):
        self.batches += 1
        self.texts.extend(list(texts))
        return self.inner.encode_passages(texts)

    @property
    def dim(self):
        return self.inner.dim


@pytest.fixture
def counting(shared_embedder):
    return _CountingEmbedder(shared_embedder)


# ---------------------------------------------------------------- shortcut files
def test_shortcut_valid_gdoc(drive_root):
    drive = _drive()
    info = drive.parse_shortcut(drive_root / "My Drive" / "notes.gdoc")
    assert info is not None, "a valid documented-format .gdoc must parse"
    assert info.doc_id == "1v4rS9pYCuBbq4fEeOaYcOQ2WlIhjKxLmNpQrStUvW"
    assert info.drive_link == (
        "https://drive.google.com/file/d/1v4rS9pYCuBbq4fEeOaYcOQ2WlIhjKxLmNpQrStUvW/view")


def test_shortcut_email_field_never_leaks(drive_root):
    """The shortcut's embedded email is untrusted content: parse may expose the
    doc id (to build a Drive link) but NEVER the account email."""
    drive = _drive()
    info = drive.parse_shortcut(drive_root / "My Drive" / "budget.gsheet")
    assert info is not None
    dumped = json.dumps(vars(info)) if not hasattr(info, "__slots__") else str(info.__dict__) \
        if hasattr(info, "__dict__") else json.dumps(info.__dict__)
    assert "contractor@example.com" not in dumped, "the untrusted email field leaked from the shortcut"
    assert "old.account@example.com" not in dumped
    assert info.doc_id == "2w5sT0qZDvCcR5gFfPbZdPR3XmJiKLyMnOrQsTtVw"


def test_shortcut_malformed_listed_not_crashed(drive_root):
    drive = _drive()
    assert drive.parse_shortcut(drive_root / "My Drive" / "roadmap.gslides") is None
    reason, info = drive.shortcut_reason(drive_root / "My Drive" / "roadmap.gslides")
    assert info is None and "malformed" in reason.lower(), \
        f"the malformed shortcut must be listed with a specific reason: {reason}"


def test_shortcut_zero_bytes_listed(drive_root):
    drive = _drive()
    assert drive.parse_shortcut(drive_root / "My Drive" / "empty.gdoc") is None
    reason, info = drive.shortcut_reason(drive_root / "My Drive" / "empty.gdoc")
    assert info is None and ("zero" in reason.lower() or "empty" in reason.lower()), reason


def test_shortcut_reason_is_the_google_native_notice(drive_root):
    drive = _drive()
    reason, info = drive.shortcut_reason(drive_root / "My Drive" / "notes.gdoc")
    assert drive.GOOGLE_NATIVE_REASON in reason and info is not None


# ---------------------------------------------------------------- location text
def test_drive_location_my_drive():
    drive = _drive()
    loc = drive.drive_location("My Drive/Policies/expense_policy.md")
    assert loc == "Google Drive › My Drive › Policies › expense_policy.md", loc


def test_drive_location_shared_drives_both_shapes():
    drive = _drive()
    a = drive.drive_location("Shared drives/Marketing Team/launch_plan.md")
    b = drive.drive_location("My Drive/Shared drives/Marketing Team/launch_plan.md")
    assert a == b == "Google Drive › Shared drives › Marketing Team › launch_plan.md", (a, b)


# ---------------------------------------------------------------- auto-detection
def test_detect_synced_folder_macos_fake_home(tmp_path):
    drive = _drive()
    home = tmp_path / "home"
    mount = home / "Library" / "CloudStorage" / "GoogleDrive-owner@example.com"
    (mount / "My Drive").mkdir(parents=True)
    found = drive.detect_synced_drive_folders(home)
    assert [p.name for p in found] == ["GoogleDrive-owner@example.com"], found
    assert drive.is_drive_for_desktop_root(mount)


def test_detect_two_accounts_picks_both(tmp_path):
    drive = _drive()
    home = tmp_path / "home"
    for acct in ("a@example.com", "b@example.com"):
        (home / "Library" / "CloudStorage" / f"GoogleDrive-{acct}" / "My Drive").mkdir(parents=True)
    found = drive.detect_synced_drive_folders(home)
    assert len(found) == 2, found


def test_detect_offers_nothing_when_absent(tmp_path):
    drive = _drive()
    assert drive.detect_synced_drive_folders(tmp_path / "home") == [], \
        "with no Drive for desktop folder at the default location, nothing must be offered"


def test_detect_ignores_non_drive_cloudstorage(tmp_path):
    drive = _drive()
    home = tmp_path / "home"
    (home / "Library" / "CloudStorage" / "Dropbox-personal").mkdir(parents=True)
    assert drive.detect_synced_drive_folders(home) == [], "Dropbox under CloudStorage is not a Drive mount"


def test_windows_drive_roots_filter(tmp_path):
    drive = _drive()
    g = tmp_path / "G"
    (g / "My Drive").mkdir(parents=True)
    e = tmp_path / "E"
    (e / "regular").mkdir(parents=True)
    found = drive.windows_drive_roots([g, e])
    assert [p.name for p in found] == ["G"], \
        "a Windows Drive for desktop drive letter contains 'My Drive'; a regular drive does not"


# ---------------------------------------------------------------- add semantics
def test_add_synced_indexes_and_lists_shortcuts(data_dir, drive_root, shared_embedder):
    drive = _drive()
    from folderchat.config import load_limits

    conn = _open(data_dir, shared_embedder.dim)
    report = drive.add_synced_source(conn, shared_embedder, drive_root, load_limits())

    indexed = {rel for rel, _ in report.skipped}  # skipped == listed with reasons
    assert indexed == {"My Drive/notes.gdoc", "My Drive/budget.gsheet",
                       "My Drive/roadmap.gslides", "My Drive/empty.gdoc"}, indexed
    assert report.indexed == 6, report
    # every listed shortcut carries the Google-native reason, and the parsed
    # ones carry the Drive link built from the doc id
    reasons = dict(report.skipped)
    assert drive.GOOGLE_NATIVE_REASON in reasons["My Drive/notes.gdoc"]
    assert drive.GOOGLE_NATIVE_REASON in reasons["My Drive/budget.gsheet"]
    assert "https://drive.google.com/file/d/1v4rS9pYCuBbq4fEeOaYcOQ2WlIhjKxLmNpQrStUvW/view" \
        in reasons["My Drive/notes.gdoc"], "a shortcut's id must become a Drive link"
    # the untrusted email must never be stored anywhere in the index
    dump = "\n".join(str(r) for r in _rows(conn, "SELECT * FROM files"))
    assert "contractor@example.com" not in dump, "the shortcut's email field was stored"
    # drive metadata recorded on the indexed files
    row = _rows(conn, "SELECT drive_id, drive_location, status FROM files WHERE relpath=?",
                ("My Drive/Policies/expense_policy.md",))[0]
    assert row["drive_location"] == "Google Drive › My Drive › Policies › expense_policy.md"
    assert row["status"] == "indexed"
    conn.close()


def test_add_synced_twice_refuses(data_dir, drive_root, shared_embedder):
    drive = _drive()
    from folderchat.config import load_limits

    conn = _open(data_dir, shared_embedder.dim)
    drive.add_synced_source(conn, shared_embedder, drive_root, load_limits())
    with pytest.raises(drive.AddError, match="already"):
        drive.add_synced_source(conn, shared_embedder, drive_root, load_limits())
    conn.close()


# ---------------------------------------------------------------- sync semantics
def _synced_state(data_dir, drive_root, embedder):
    drive = _drive()
    from folderchat.config import load_limits

    conn = _open(data_dir, embedder.dim)
    report = drive.add_synced_source(conn, embedder, drive_root, load_limits())
    assert report.indexed == 6
    return conn, report


def test_sync_edit_reindexes_only_that_file(data_dir, drive_root, counting):
    drive = _drive()
    conn, first = _synced_state(data_dir, drive_root, counting)
    counting.batches = 0
    counting.texts.clear()
    (drive_root / "My Drive" / "Projects" / "aurora_kickoff.md").write_text(
        "# Aurora project kickoff\n\nThe Aurora project kickoff budget is now 15,900 dollars.\n",
        encoding="utf-8")
    rep = drive.sync_synced_source(conn, counting, first.source_id, drive_root, _limits())
    assert rep.reindexed == 1, rep.summary()
    assert rep.purged == 0 and rep.moved == 0
    assert rep.unchanged == 9, rep.summary()  # 5 untouched indexed files + 4 listed shortcuts
    assert counting.batches >= 1, "the edited file must be re-embedded"
    assert all("15,900" in t or "kickoff" in t.lower() for t in counting.texts), \
        "no other file may be re-embedded (no full re-index)"
    row = _rows(conn, "SELECT text FROM chunks WHERE file_id=(SELECT id FROM files WHERE "
                     "relpath LIKE '%aurora_kickoff%')")[0]
    assert "15,900" in row["text"]
    conn.close()


def _limits():
    from folderchat.config import load_limits

    return load_limits()


def test_sync_rename_moves_without_reembed(data_dir, drive_root, counting):
    drive = _drive()
    conn, first = _synced_state(data_dir, drive_root, counting)
    old = drive_root / "My Drive" / "Policies" / "travel_policy.md"
    new = drive_root / "My Drive" / "Policies" / "travel_policy_2027.md"
    old.rename(new)
    counting.batches = 0
    rep = drive.sync_synced_source(conn, counting, first.source_id, drive_root, _limits())
    assert rep.moved == 1 and rep.reindexed == 0 and rep.purged == 0, rep.summary()
    assert counting.batches == 0, "a rename/move must not re-embed anything"
    rows = _rows(conn, "SELECT id, relpath, drive_location FROM files WHERE relpath LIKE '%travel_policy%'")
    assert len(rows) == 1 and rows[0]["relpath"].endswith("travel_policy_2027.md"), rows
    assert rows[0]["drive_location"].endswith("travel_policy_2027.md"), \
        "the readable Drive location must follow the rename"
    n = _rows(conn, "SELECT COUNT(*) c FROM chunks WHERE file_id=?", (rows[0]["id"],))[0]["c"]
    assert n > 0, "the moved file keeps its chunks (no re-embed, no purge)"
    conn.close()


def test_sync_new_file_indexes_it(data_dir, drive_root, counting):
    drive = _drive()
    conn, first = _synced_state(data_dir, drive_root, counting)
    (drive_root / "My Drive" / "Policies" / "sick_leave.md").write_text(
        "# Sick leave\n\nSick leave allows up to 10 days per year with a doctor's note.\n",
        encoding="utf-8")
    rep = drive.sync_synced_source(conn, counting, first.source_id, drive_root, _limits())
    assert rep.indexed == 1 and rep.purged == 0, rep.summary()
    row = _rows(conn, "SELECT status FROM files WHERE relpath='My Drive/Policies/sick_leave.md'")
    assert row and row[0]["status"] == "indexed"
    conn.close()


def test_sync_unshared_file_purged_and_never_cited(data_dir, drive_root, counting):
    """A25/A14: a file that vanishes from the mirrored folder (unshared or
    deleted upstream — Drive for desktop removes it locally) is purged on the
    next sync and never cited again."""
    drive = _drive()
    conn, first = _synced_state(data_dir, drive_root, counting)
    assert _cites(data_dir, QUESTION_ACME, SHARED_REL), "precondition: the shared file is cited"
    (drive_root / SHARED_REL).unlink()
    rep = drive.sync_synced_source(conn, counting, first.source_id, drive_root, _limits())
    assert rep.purged == 1, rep.summary()
    assert not _rows(conn, "SELECT 1 FROM files WHERE relpath=?", (SHARED_REL,)), "the file row must be gone"
    conn.close()
    assert not _cites(data_dir, QUESTION_ACME, SHARED_REL), \
        "the unshared file must never be cited again after sync"


def _cites(data_dir, question, relpath_fragment):
    from folderchat.retrieve import retrieve

    hits = retrieve(question, k=8, mode="hybrid", data_dir=data_dir)
    return any(relpath_fragment in (h.get("file") or "") for h in hits)


def _is_root() -> bool:
    """True when this process ignores file mode bits (POSIX euid=0; issue #147:
    chmod(0) cannot deny root)."""
    return hasattr(os, "geteuid") and os.geteuid() == 0


# the exact read failures a mirrored streaming file produces when the OS cannot
# hand its bytes to the sync path's `Path.read_bytes` (D3a): a denied read (the
# chmod(0) symptom on permission-enforcing hosts) and the Drive for desktop
# streaming-fetch failures (EIO / ETIMEDOUT)
_STREAMING_READ_FAILURES = [
    pytest.param(PermissionError(errno.EACCES, "Permission denied"), id="permission-denied"),
    pytest.param(OSError(errno.EIO, "Input/output error: streaming fetch failed"), id="eio"),
    pytest.param(OSError(errno.ETIMEDOUT, "Connection timed out: streaming fetch failed"),
                 id="etimedout"),
]


@pytest.mark.parametrize("read_error", _STREAMING_READ_FAILURES)
def test_sync_unreadable_streaming_file_listed(data_dir, drive_root, shared_embedder,
                                               monkeypatch, read_error):
    """D3(a): a mirrored file the OS cannot read (streaming fetch failed) is
    listed with a reason, never a crash.

    The read failure is INJECTED at the exact read call the sync path uses for
    the file (`Path.read_bytes`), so the behaviour is proven identically as
    root and as non-root — the previous chmod(0) simulation silently proved
    nothing on root runners (mode bits do not deny euid=0; issue #147)."""
    drive = _drive()
    conn, first = _synced_state(data_dir, drive_root, shared_embedder)
    unreadable = drive_root / "My Drive" / "Policies" / "travel_policy.md"
    original_read_bytes = pathlib.Path.read_bytes

    def _read_bytes_or_fail(self, *args, **kwargs):
        if self == unreadable:
            raise read_error
        return original_read_bytes(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_bytes", _read_bytes_or_fail)
    rep = drive.sync_synced_source(conn, shared_embedder, first.source_id, drive_root, _limits())
    reasons = dict(rep.skipped)
    assert any("read" in r.lower() for r in reasons.values()), reasons
    assert rep.indexed == 0 and rep.purged == 0, rep.summary()
    row = _rows(conn, "SELECT status, skip_reason FROM files WHERE relpath=?",
                ("My Drive/Policies/travel_policy.md",))
    assert row and row[0]["status"] == "listed", row
    assert "read" in (row[0]["skip_reason"] or "").lower(), row
    conn.close()


def test_sync_unreadable_chmod_only_where_os_enforces(data_dir, drive_root, shared_embedder):
    """The chmod(0) variant of D3(a) — an EXTRA case, meaningful only where the
    OS enforces file permissions. It is guarded by the measured os.geteuid()
    capability and asserts the ONE exact outcome for the measured environment
    (never a blind either/or): where mode bits are enforced the unreadable file
    is listed with a read reason; where they are not (root) that incapability
    is recorded and the file is asserted NOT skipped — the injected-failure
    test above is the D3(a) proof there (issue #147)."""
    drive = _drive()
    conn, first = _synced_state(data_dir, drive_root, shared_embedder)
    unreadable = drive_root / "My Drive" / "Policies" / "travel_policy.md"
    unreadable.chmod(0)
    try:
        rep = drive.sync_synced_source(conn, shared_embedder, first.source_id, drive_root, _limits())
        reasons = dict(rep.skipped)
        if not _is_root():
            assert any("read" in r.lower() for r in reasons.values()), reasons
            row = _rows(conn, "SELECT status, skip_reason FROM files WHERE relpath=?",
                        ("My Drive/Policies/travel_policy.md",))
            assert row and row[0]["status"] == "listed", row
        else:
            assert "My Drive/Policies/travel_policy.md" not in reasons, reasons
            row = _rows(conn, "SELECT status FROM files WHERE relpath=?",
                        ("My Drive/Policies/travel_policy.md",))
            assert row and row[0]["status"] == "indexed", \
                "measured capability: os.geteuid()==0 — chmod(0) does not deny root on this host"
    finally:
        unreadable.chmod(0o644)
        conn.close()


def test_sync_unchanged_full_run_reembeds_nothing(data_dir, drive_root, counting):
    drive = _drive()
    conn, first = _synced_state(data_dir, drive_root, counting)
    counting.batches = 0
    rep = drive.sync_synced_source(conn, counting, first.source_id, drive_root, _limits())
    assert rep.unchanged == 10 and rep.indexed == 0 and rep.reindexed == 0 \
        and rep.purged == 0 and rep.moved == 0, rep.summary()
    assert counting.batches == 0, "an unchanged folder must not re-embed anything (no full re-index)"


def test_direct_connection_wins_no_double_index(data_dir, drive_root, shared_embedder):
    """D3: with both the synced folder and a direct connection configured for
    the same files, the direct connection wins and the synced copies are not
    indexed twice."""
    drive = _drive()
    conn = _open(data_dir, shared_embedder.dim)
    from folderchat.indexer import ensure_source

    direct = ensure_source(conn, "drive_direct", "drive://fixture@example.com")
    shared_size = (DRIVE_MIRROR / "My Drive" / "Projects" / "aurora_kickoff.md").stat().st_size
    conn.execute(
        "INSERT INTO files(source_id, relpath, size_bytes, sha256, status, drive_id) VALUES(?,?,?,?,?,?)",
        (direct, "aurora_kickoff.md", shared_size, "deadbeef" * 8, "indexed",
         "1v4rS9pYCuBbq4fEeOaYcOQ2WlIhjKxLmNpQrStUvW"))
    conn.commit()
    report = drive.add_synced_source(conn, shared_embedder, drive_root, _limits())
    reasons = dict(report.skipped)
    assert "My Drive/Projects/aurora_kickoff.md" in reasons, reasons
    assert "direct Drive connection" in reasons["My Drive/Projects/aurora_kickoff.md"]
    assert report.indexed == 5, "the direct-indexed copy must not be indexed twice"
    rows = _rows(conn, "SELECT COUNT(*) c FROM files WHERE relpath LIKE '%aurora_kickoff%'")
    assert rows[0]["c"] == 2, "one row per source (the direct row + the synced listed row)"
    conn.close()
