"""S2 e2e — the folderchat CLI's Drive surface, run as real subprocesses (the
issue #95 observable result): add the synced folder with no setup, ask across
local + Drive, and an unshared file disappears from answers after sync.

RED-safe by construction: at RED time `folderchat drive …` does not exist, so
argparse exits 2 with 'invalid choice: drive' surfaced verbatim in each
assertion — a behavioural failure, never an import error.
"""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys

import pytest

from tests.conftest import DRIVE_MIRROR

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
PER_DIEM_Q = "What is the per-diem meal reimbursement limit?"
ACME_Q = "When does the ACME master services agreement renew?"


def _run(data_dir, args, timeout=900):
    env = dict(os.environ)
    env["FOLDERCHAT_DATA_DIR"] = str(data_dir)
    return subprocess.run([sys.executable, "-m", "folderchat", *args],
                          cwd=str(PROJECT_ROOT), env=env, capture_output=True, text=True,
                          timeout=timeout)


@pytest.fixture(scope="module")
def work(tmp_path_factory):
    """One mutable mirror copy + one data dir for the whole module (the tests
    tell one continuous story, in order)."""
    data = tmp_path_factory.mktemp("drive-cli") / "data"
    root = tmp_path_factory.mktemp("drive-cli") / "GoogleDrive-fixture@example.com"
    shutil.copytree(DRIVE_MIRROR, root)
    return data, root


def test_drive_detect_fake_home(tmp_path):
    home = tmp_path / "home"
    mount = home / "Library" / "CloudStorage" / "GoogleDrive-owner@example.com"
    (mount / "My Drive").mkdir(parents=True)
    r = _run(tmp_path / "data", ["drive", "detect", "--home", str(home)])
    assert r.returncode == 0, r.stderr
    assert "GoogleDrive-owner@example.com" in r.stdout, r.stdout


def test_drive_detect_offers_nothing_when_absent(tmp_path):
    r = _run(tmp_path / "data", ["drive", "detect", "--home", str(tmp_path / "nohome")])
    assert r.returncode == 0, r.stderr
    assert "no synced Google Drive folder" in r.stdout.lower(), r.stdout


def test_drive_add_indexes_and_lists_shortcuts(work):
    data, root = work
    r = _run(data, ["drive", "add", str(root)])
    assert r.returncode == 0, r.stderr
    out = r.stdout
    assert "Google Drive (synced folder)" in out, out
    assert "Indexed 6 files" in out, out
    assert "My Drive/notes.gdoc" in out and "Google-native file: connect Drive directly" in out, out
    assert "https://drive.google.com/file/d/1v4rS9pYCuBbq4fEeOaYcOQ2WlIhjKxLmNpQrStUvW/view" in out, \
        "a shortcut's id must become a Drive link in the listing"
    assert "malformed" in out.lower() and "zero" in out.lower(), out
    assert "contractor@example.com" not in out, "the untrusted email field must never be shown"


def test_drive_add_refuses_missing_folder(tmp_path):
    r = _run(tmp_path / "data", ["drive", "add", str(tmp_path / "nope")])
    assert r.returncode == 1, (r.returncode, r.stdout, r.stderr)
    assert "not found" in (r.stdout + r.stderr).lower()


def test_drive_add_auto_detect_absent(tmp_path):
    r = _run(tmp_path / "data", ["drive", "add"])
    assert r.returncode == 1, (r.returncode, r.stdout)
    assert "synced" in r.stdout.lower() or "drive" in r.stdout.lower(), \
        "with nothing detected the user must be told how to add the folder by hand"


def test_drive_status_shows_source(work):
    data, root = work
    r = _run(data, ["drive", "status"])
    assert r.returncode == 0, r.stderr
    assert "Google Drive (synced folder)" in r.stdout and "last synced" in r.stdout.lower(), r.stdout


def test_drive_connect_refused_without_client_config(work, monkeypatch):
    data, _ = work
    env_home = data.parent  # keep the keyring default; no secrets anywhere
    r = _run(env_home, ["drive", "connect"])
    assert r.returncode == 2, (r.returncode, r.stdout, r.stderr)
    assert "FOLDERCHAT_GOOGLE_CLIENT_SECRETS" in r.stderr, r.stderr
    assert "synced" in r.stderr.lower(), "the refusal must point to the synced-folder option"


def test_ask_spans_local_and_drive(work):
    data, root = work
    r = _run(data, ["add", str(PROJECT_ROOT / "fixtures" / "corpus")])
    assert r.returncode == 0, r.stderr
    drive_q = _run(data, ["ask", PER_DIEM_Q])
    assert drive_q.returncode == 0, drive_q.stderr
    assert "expense_policy.md" in drive_q.stdout, drive_q.stdout
    assert "45 dollars" in drive_q.stdout
    local_q = _run(data, ["ask", "What is the travel reimbursement limit?"])
    assert local_q.returncode == 0, local_q.stderr
    assert "travel" in local_q.stdout.lower()


def test_unshared_file_disappears_from_answers_after_sync(work):
    """The S2 observable result: delete the shared file from the mirror
    (an upstream unshare does exactly this to a Drive for desktop folder),
    sync, and it is never cited again."""
    data, root = work
    before = _run(data, ["ask", ACME_Q])
    assert "acme_msa" in before.stdout, "precondition: the shared file is answerable"
    (root / "My Drive" / "Shared with me" / "acme_msa.md").unlink()
    s = _run(data, ["drive", "sync"])
    assert s.returncode == 0, s.stderr
    assert "purged 1" in s.stdout, s.stdout
    after = _run(data, ["ask", ACME_Q])
    assert after.returncode == 0, after.stderr
    assert "acme_msa" not in after.stdout, "the unshared file must never be cited again after sync"


def test_reset_clears_index_and_uploads_keeps_models(tmp_path):
    data = tmp_path / "data"
    fake_models = tmp_path / "models"
    fake_models.mkdir()
    (fake_models / "model.file").write_bytes(b"fake")
    r2 = _run(data, ["drive", "add", str(DRIVE_MIRROR)])
    assert r2.returncode == 0, r2.stderr
    env = dict(os.environ)
    env["FOLDERCHAT_DATA_DIR"] = str(data)
    env["FOLDERCHAT_MODEL_DIR"] = str(fake_models)
    rr = subprocess.run([sys.executable, "-m", "folderchat", "reset", "--yes"],
                        cwd=str(PROJECT_ROOT), env=env, capture_output=True, text=True, timeout=120)
    assert rr.returncode == 0, rr.stderr
    assert "cleared" in rr.stdout.lower(), rr.stdout
    assert not (data / "index.db").exists(), "the index must be gone"
    assert (fake_models / "model.file").exists(), "model files must be kept without --models"
    st = _run(data, ["drive", "status"])
    assert "no drive sources" in st.stdout.lower(), st.stdout
    fresh = _run(data, ["ask", PER_DIEM_Q])
    assert "No sources have been indexed yet" in fresh.stdout, \
        "after reset the app must behave like a fresh install"


def test_reset_models_flag_deletes_models(tmp_path):
    data = tmp_path / "data"
    fake_models = tmp_path / "models"
    fake_models.mkdir()
    (fake_models / "model.file").write_bytes(b"fake")
    env = dict(os.environ)
    env["FOLDERCHAT_DATA_DIR"] = str(data)
    env["FOLDERCHAT_MODEL_DIR"] = str(fake_models)
    rr = subprocess.run([sys.executable, "-m", "folderchat", "reset", "--yes", "--models"],
                        cwd=str(PROJECT_ROOT), env=env, capture_output=True, text=True, timeout=120)
    assert rr.returncode == 0, rr.stderr
    assert not (fake_models / "model.file").exists(), "--models must delete the model files"
