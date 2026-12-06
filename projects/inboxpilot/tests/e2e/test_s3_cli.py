"""S3's observable result, driven through the real CLI as a subprocess against
the LOCAL fake IMAP server: `inboxpilot connect` verifies and records the
mailbox (settings in the store, the password only ever in the OS keyring or
the environment - G3), `inboxpilot sync` syncs incrementally and triages
arrivals, and every fail-closed path (no mailbox, unreachable server, no
usable keyring, disabled Gmail source) exits 1 with a visible message."""
from __future__ import annotations

import json

import pytest

from conftest import SYNC_CORPUS

pytestmark = pytest.mark.fast


def _env(fake_imap):
    from fake_imap import CONTRACT_CREDENTIALS

    return {"INBOXPILOT_IMAP_HOST": "127.0.0.1", "INBOXPILOT_IMAP_PORT": str(fake_imap.port),
            "INBOXPILOT_IMAP_USER": CONTRACT_CREDENTIALS["user"],
            "INBOXPILOT_IMAP_PASSWORD": CONTRACT_CREDENTIALS["password"],
            "INBOXPILOT_IMAP_SSL": "0"}


def test_connect_then_sync_then_incremental_sync_cli(corpus_env, cli, tmp_path):
    corpus_imap = corpus_env
    db = tmp_path / "flow.sqlite"
    first = cli(["connect", "--db", str(db), "--no-keyring"])
    assert first.returncode == 0, first.stderr
    assert "password home:" in first.stdout.lower() and "not stored in the os keyring" \
        in first.stdout.lower(), "the credential's home is stated visibly"
    assert "synthetic-app-password-000" not in first.stdout, "G3: never the password itself"

    sync1 = cli(["sync", "--db", str(db), "--folders", "INBOX", "--folders", "Archive", "--json"])
    assert sync1.returncode == 0, sync1.stderr
    report = json.loads(sync1.stdout)
    folders = {f["folder"]: f for f in report["folders"]}
    assert folders["INBOX"]["new"] == 10 and folders["Archive"]["new"] == 2, report
    assert report["triaged"] == 11, "arrivals are triaged during the sync run (per thread)"

    # a new message arrives: exactly it is picked up incrementally
    corpus_imap.add_message(
        "INBOX",
        b"From: Nadia Haq <nadia.haq@northgate.example>\r\n"
        b"To: Priya Nair <priya@alderfinch.example>\r\n"
        b"Subject: Need the workshop quote by Thursday\r\n"
        b"Date: Mon, 07 Dec 2026 11:20:00 +0000\r\n"
        b"Message-ID: <s3-cli-arrival@testmail.example>\r\n\r\n"
        b"Could you send the workshop quote for the two oak benches by\r\n"
        b"Thursday? The client wants to confirm the order this week.\r\n\r\nNadia\r\n")
    sync2 = cli(["sync", "--db", str(db), "--folders", "INBOX", "--folders", "Archive", "--json"])
    assert sync2.returncode == 0, sync2.stderr
    report2 = json.loads(sync2.stdout)
    folders2 = {f["folder"]: f for f in report2["folders"]}
    assert folders2["INBOX"]["new"] == 1, report2
    assert folders2["Archive"]["new"] == 0, report2
    assert report2["triaged"] == 1, "the arrival was triaged in the same run"

    # the arrival's thread carries a bucket in the plain (non-json) report too
    sync3 = cli(["sync", "--db", str(db), "--folders", "INBOX"])
    assert sync3.returncode == 0 and "new: 0" in sync3.stdout, sync3.stdout


def test_sync_uses_the_connected_settings_when_env_is_absent(
        corpus_env, cli, tmp_path, monkeypatch):
    """After `connect` recorded the non-secret settings in the store, `sync`
    connects from them (the password still comes from the env/keyring, G3)."""
    db = tmp_path / "meta.sqlite"
    assert cli(["connect", "--db", str(db), "--no-keyring"]).returncode == 0
    for var in ("INBOXPILOT_IMAP_HOST", "INBOXPILOT_IMAP_PORT", "INBOXPILOT_IMAP_USER"):
        monkeypatch.delenv(var, raising=False)
    result = cli(["sync", "--db", str(db), "--folders", "INBOX", "--json"])
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["folders"][0]["new"] == 10


def test_sync_cli_refuses_without_a_mailbox(cli, tmp_path, monkeypatch):
    for var in ("INBOXPILOT_IMAP_HOST", "INBOXPILOT_IMAP_PORT", "INBOXPILOT_IMAP_USER",
                "INBOXPILOT_IMAP_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    result = cli(["sync", "--db", str(tmp_path / "none.sqlite")])
    assert result.returncode == 1, (result.returncode, result.stdout)
    assert "no mailbox is connected" in result.stderr or "no mailbox is connected" in result.stdout, \
        result


def test_connect_refuses_an_unreachable_server_after_bounded_retries(
        cli, corpus_env, tmp_path, monkeypatch):
    monkeypatch.setenv("INBOXPILOT_IMAP_HOST", "127.0.0.1")
    monkeypatch.setenv("INBOXPILOT_IMAP_PORT", "1")  # nothing listens there
    result = cli(["connect", "--db", str(tmp_path / "dead.sqlite"), "--no-keyring",
                  "--retry-attempts", "2", "--retry-delay", "0.01"])
    assert result.returncode == 1, (result.returncode, result.stdout)
    assert "unreachable" in result.stderr.lower() or "unreachable" in result.stdout.lower(), result
    assert "after 2 attempts" in result.stderr or "after 2 attempts" in result.stdout, result


def test_connect_refuses_without_a_usable_keyring_by_default(cli, corpus_env, tmp_path):
    """On a headless host the default `connect` FAILS CLOSED: without a usable
    OS keyring backend it refuses to store the password, visibly (the
    folderchat design: no silent fallback to a plaintext file)."""
    result = cli(["connect", "--db", str(tmp_path / "keyring.sqlite")])
    assert result.returncode == 1, (result.returncode, result.stdout)
    assert "keyring" in result.stderr.lower() or "keyring" in result.stdout.lower(), result
    assert "--no-keyring" in result.stderr or "--no-keyring" in result.stdout, \
        "the refusal names the documented headless path"


def test_sync_cli_reports_uidvalidity_resync_and_moves(corpus_env, cli, tmp_path):
    corpus_imap = corpus_env
    db = tmp_path / "validity.sqlite"
    assert cli(["connect", "--db", str(db), "--no-keyring"]).returncode == 0
    assert cli(["sync", "--db", str(db), "--folders", "INBOX", "--folders", "Archive",
                "--json"]).returncode == 0
    corpus_imap.set_uidvalidity("INBOX", "38741")
    corpus_imap.move_message("INBOX", 1, "Archive")
    result = cli(["sync", "--db", str(db), "--folders", "INBOX", "--folders", "Archive", "--json"])
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    inbox = [f for f in report["folders"] if f["folder"] == "INBOX"][0]
    archive = [f for f in report["folders"] if f["folder"] == "Archive"][0]
    assert inbox["uidvalidity_changed"] is True and inbox["resynced"] == 9, \
        (report, "the moved message already left INBOX: 9 to relearn")
    assert archive["moved"] == 1 and inbox["new"] == 0 and archive["new"] == 0, report
    assert inbox["new"] == 0 and archive["new"] == 0, "a UIDVALIDITY change duplicates nothing"


def test_sync_cli_gmail_source_refuses_visibly_while_disabled(cli, tmp_path):
    result = cli(["sync", "--db", str(tmp_path / "g.sqlite"), "--source", "gmail"])
    assert result.returncode == 1, (result.returncode, result.stdout)
    assert "gmail" in result.stderr.lower() and "disabled" in result.stderr.lower(), result


def test_the_sync_cli_never_prints_the_password(corpus_env, cli, tmp_path):
    from fake_imap import CONTRACT_CREDENTIALS

    db = tmp_path / "g3.sqlite"
    r1 = cli(["connect", "--db", str(db), "--no-keyring"])
    r2 = cli(["sync", "--db", str(db), "--folders", "INBOX"])
    assert r1.returncode == 0 and r2.returncode == 0, (r1.stderr, r2.stderr)
    for out in (r1.stdout + r1.stderr, r2.stdout + r2.stderr):
        assert CONTRACT_CREDENTIALS["password"] not in out, "G3: never the password"


def test_the_corpus_is_loadable_by_the_server(corpus_imap):
    assert len(corpus_imap.messages_in("INBOX")) == 10
    assert len(corpus_imap.messages_in("Archive")) == 2
    assert corpus_imap.next_uid["INBOX"] == 11
    assert SYNC_CORPUS.is_file()
