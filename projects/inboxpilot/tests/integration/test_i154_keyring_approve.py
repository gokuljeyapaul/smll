"""I154 (issue #154): the two approval-path correctness bugs from the
2026-12-08 review, each proven here on the pre-fix tree.

1. THE KEYRING PASSWORD IS IGNORED ON APPROVALS. The documented `connect`
   flow stores the app password in the OS keyring and persists only the
   NON-secret settings in the store's meta - but every approval execution
   built its IMAP connection from ENV VARS ONLY (``ImapConn.from_env`` ->
   ``config.imap_settings`` reads INBOXPILOT_IMAP_PASSWORD and nothing
   else). With no env password the approval failed to log in although the
   password was stored. The fix is ONE settings resolver
   (``credentials.resolve_mailbox(store)``): the non-secret settings from
   the recorded connect state (the env override kept - the CI shape), the
   password from the OS KEYRING first, then the env var - used by sync,
   the web approval path and the CLI.

2. THE CLI CRASH AFTER A SUCCESSFUL LABEL/ARCHIVE. ``inboxpilot approve``
   printed ``APPEND to {payload['folder']}`` for EVERY executed proposal;
   label payloads carry mailbox/label and archive payloads carry
   mailbox/archive_folder - so the mailbox effect HAPPENED and the command
   then died with ``KeyError: 'folder'`` and a non-zero exit. The fix
   prints the per-kind success line from the executor's own describe text
   (APPEND to <folder> / UID STORE <uid> +FLAGS ("<label>") on <folder> /
   UID MOVE <uid> to <archive_folder> (from <folder>)) so the CLI and the
   executor can never drift apart.

Every test fails on the pre-fix tree for the behavioural reason named in
its docstring - no test imports a symbol that does not exist yet (the RED
rule; the resolver and the describe helper are exercised through the
existing surfaces: execute(), sync_mailbox(), the CLI subprocess and the
web routes). The negative rows prove the fail-closed posture: with NEITHER
the keyring NOR the env holding a password, the refusal is visible, names
the password, and nothing connects or executes.
"""
from __future__ import annotations

import pytest

from conftest import DEMO_MBOX

pytestmark = pytest.mark.fast


class _MemoryKeyring:
    """A minimal keyring backend (the test_s3_credentials controlled
    in-memory store, the same patch points: keyring and keyring.core)."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, user: str, password: str) -> None:
        self.store[(service, user)] = password

    def get_password(self, service: str, user: str) -> str | None:
        return self.store.get((service, user))

    def delete_password(self, service: str, user: str) -> None:
        self.store.pop((service, user), None)


@pytest.fixture
def patched_keyring(monkeypatch):
    """An installed, USABLE keyring backend for this process (the owner's
    desktop-machine shape; the CI host resolves keyring's fail backend)."""
    backend = _MemoryKeyring()
    import keyring
    import keyring.core

    monkeypatch.setattr(keyring, "get_keyring", lambda: backend)
    monkeypatch.setattr(keyring.core, "get_keyring", lambda: backend)
    yield backend


def _record_connect_state(store, server) -> None:
    """The documented post-`connect` state: NON-secret settings persisted
    in the store's meta (the password lives in the keyring only, G3)."""
    store.meta_set_many({"imap_host": "127.0.0.1", "imap_port": str(server.port),
                         "imap_user": server.credentials["user"], "imap_ssl": "0"})


def _clear_imap_env(monkeypatch) -> None:
    """A fresh shell after `connect`: NO INBOXPILOT_* env vars at all."""
    for var in ("INBOXPILOT_IMAP_HOST", "INBOXPILOT_IMAP_PORT", "INBOXPILOT_IMAP_USER",
                "INBOXPILOT_IMAP_PASSWORD", "INBOXPILOT_IMAP_SSL",
                "INBOXPILOT_IMAP_CA_BUNDLE"):
        monkeypatch.delenv(var, raising=False)


def _point_env_at(monkeypatch, server, password: str | None) -> None:
    """Env vars naming the fake server; the password is set ONLY when given
    (None = the documented keyring-only shape: no env password at all)."""
    monkeypatch.setenv("INBOXPILOT_IMAP_HOST", "127.0.0.1")
    monkeypatch.setenv("INBOXPILOT_IMAP_PORT", str(server.port))
    monkeypatch.setenv("INBOXPILOT_IMAP_USER", server.credentials["user"])
    monkeypatch.setenv("INBOXPILOT_IMAP_SSL", "0")
    if password is None:
        monkeypatch.delenv("INBOXPILOT_IMAP_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", password)


def _synced(db, imap_conn_factory):
    """A store with the corpus mailbox synced (through the INJECTED factory:
    the seeding never depends on the resolution under test)."""
    from inboxpilot.store import Store
    from inboxpilot.sync import sync_mailbox

    store = Store(db)
    sync_mailbox(store, imap_conn_factory, folders=["INBOX", "Archive"])
    return store


def _needs_reply_thread(store):
    threads = [t for t in store.threads() if t.bucket == "needs_reply"]
    assert threads, "the corpus must surface a needs-reply thread"
    return threads[0]


def _store_keyring_password(patched_keyring, server) -> None:
    """The documented keyring state after `connect`: the app password lives
    in the OS keyring under the inboxpilot service for this user."""
    from inboxpilot.credentials import store_mailbox_password

    store_mailbox_password(server.credentials["user"], server.credentials["password"])
    assert ("inboxpilot", server.credentials["user"]) in patched_keyring.store


# ------------------------------------------------ bug 1: the ignored keyring
def test_the_keyring_stored_password_executes_the_approved_label(
        corpus_imap, imap_conn_factory, tmp_path, monkeypatch, patched_keyring):
    """The acceptance RED (a): with the password stored in the (patched)
    keyring and NO env password, ``execute()`` must log in and run the
    approved label exactly once - today the connection is built from env
    vars only, so the execution fails to log in although the password is
    stored."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store = _synced(tmp_path / "i154-keyring.sqlite", imap_conn_factory)
    _record_connect_state(store, corpus_imap)
    _store_keyring_password(patched_keyring, corpus_imap)
    _point_env_at(monkeypatch, corpus_imap, password=None)
    pid = propose_label(store, _needs_reply_thread(store), "needs-a-reply")
    approve(store, [pid])
    corpus_imap.reset_log()
    result = execute(store, pid)  # imap_conn=None: the product's own resolution
    assert result["status"] == "executed", result
    assert len(corpus_imap.stores) == 1 and "needs-a-reply" in corpus_imap.stores[0], \
        "the approved label applied exactly once through the keyring-sourced connection"
    assert store.proposal(pid).status == "executed"


def test_execute_resolves_the_settings_and_password_from_the_store_and_keyring(
        corpus_imap, imap_conn_factory, tmp_path, monkeypatch, patched_keyring):
    """The full documented flow's shape: `connect` persisted the non-secret
    settings and stored the password in the keyring; a FRESH shell (no
    INBOXPILOT_* env vars at all) approves and executes."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    _clear_imap_env(monkeypatch)
    store = _synced(tmp_path / "i154-store.sqlite", imap_conn_factory)
    _record_connect_state(store, corpus_imap)
    _store_keyring_password(patched_keyring, corpus_imap)
    pid = propose_label(store, _needs_reply_thread(store), "needs-a-reply")
    approve(store, [pid])
    corpus_imap.reset_log()
    result = execute(store, pid)
    assert result["status"] == "executed", result
    assert len(corpus_imap.stores) == 1, "the effect landed exactly once"


def test_the_keyring_password_wins_over_a_stale_env_password(
        corpus_imap, imap_conn_factory, tmp_path, monkeypatch, patched_keyring):
    """The resolver's order is KEYRING FIRST, then the env var: with the
    real password in the keyring and a stale one in the env, the keyring
    password is the one that logs in (env-first would send the stale one
    and fail)."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    store = _synced(tmp_path / "i154-order.sqlite", imap_conn_factory)
    _record_connect_state(store, corpus_imap)
    _store_keyring_password(patched_keyring, corpus_imap)
    _point_env_at(monkeypatch, corpus_imap, password="synthetic-stale-password-9d1e")
    pid = propose_label(store, _needs_reply_thread(store), "needs-a-reply")
    approve(store, [pid])
    result = execute(store, pid)
    assert result["status"] == "executed", result
    assert len(corpus_imap.stores) == 1


def test_the_sync_pass_resolves_the_store_and_keyring_without_env(
        corpus_imap, imap_conn_factory, tmp_path, monkeypatch, patched_keyring):
    """The sync caller is harmonized through the same resolver: with the
    recorded connect state and the keyring password, a sync pass with NO
    injected factory and NO env vars connects and runs."""
    from inboxpilot.sync import sync_mailbox

    _clear_imap_env(monkeypatch)
    store = _synced(tmp_path / "i154-sync.sqlite", imap_conn_factory)
    _record_connect_state(store, corpus_imap)
    _store_keyring_password(patched_keyring, corpus_imap)
    corpus_imap.reset_log()
    report = sync_mailbox(store, folders=["INBOX", "Archive"])
    assert sum(f.new for f in report.folders) == 0, \
        "the corpus is unchanged since the seeding pass - the pass only proves the connection"
    assert any("LOGIN" in raw for raw in corpus_imap.raw_commands), \
        "the pass really logged in through the resolved connection"


# --------------------------------------- bug 2: the CLI crash after the effect
def test_cli_approve_of_a_label_exits_zero_and_prints_the_store_line(
        corpus_imap, corpus_env, imap_conn_factory, cli, tmp_path):
    """The acceptance RED (b): approving a LABEL proposal against the fake
    IMAP server runs the STORE, prints the per-kind UID STORE line and
    exits 0 - today the effect lands and the command then dies with
    ``KeyError: 'folder'`` (the payload carries mailbox/label, not
    folder), a non-zero exit AFTER the mailbox was touched."""
    from inboxpilot.approve.proposer import propose_label

    db = tmp_path / "i154-cli-label.sqlite"
    store = _synced(db, imap_conn_factory)
    pid = propose_label(store, _needs_reply_thread(store), "needs-a-reply")
    corpus_imap.reset_log()
    proc = cli(["approve", str(pid), "--db", str(db)])
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert f"#{pid} approved and executed" in proc.stdout, proc.stdout
    assert "UID STORE" in proc.stdout and "+FLAGS" in proc.stdout \
        and "needs-a-reply" in proc.stdout, \
        f"the per-kind STORE line: {proc.stdout}"
    assert "never sent" in proc.stdout, "the CLI states the never-sends contract"
    assert len(corpus_imap.stores) == 1, "the label applied exactly once"


def test_cli_approve_of_an_archive_prints_the_move_line(
        corpus_imap, corpus_env, imap_conn_factory, cli, tmp_path):
    """The archive kind's per-kind line: approving an ARCHIVE proposal runs
    the MOVE and prints the UID MOVE line, exit 0 - today the same
    ``KeyError: 'folder'`` crash lands after the message was moved."""
    from inboxpilot.approve.proposer import propose_archive

    db = tmp_path / "i154-cli-archive.sqlite"
    store = _synced(db, imap_conn_factory)
    pid = propose_archive(store, _needs_reply_thread(store), archive_folder="Archive")
    corpus_imap.reset_log()
    proc = cli(["approve", str(pid), "--db", str(db)])
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "UID MOVE" in proc.stdout and "Archive" in proc.stdout, \
        f"the per-kind MOVE line: {proc.stdout}"
    assert len(corpus_imap.moves) == 1 and corpus_imap.moves[0]["dst"] == "Archive", \
        "the message moved exactly once"


def test_cli_approve_of_a_draft_keeps_the_append_line(
        corpus_imap, corpus_env, cli, tmp_path):
    """The save_draft kind keeps its per-kind line: APPEND to <folder> (the
    pre-fix shape for drafts, which never crashed - the fix must not
    change it)."""
    from inboxpilot.approve.proposer import propose_drafts
    from inboxpilot.drafts.engine import draft_db
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.triage.engine import triage_db

    db = tmp_path / "i154-cli-draft.sqlite"
    store = Store(db)
    store.import_messages(parse_mbox(DEMO_MBOX))
    triage_db(db, engine="rules")
    draft_db(db, engine="templates")
    pids = propose_drafts(store)
    assert pids, "the demo mailbox surfaces needs-reply threads to draft for"
    corpus_imap.reset_log()
    proc = cli(["approve", str(pids[0]), "--db", str(db)])
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "APPEND to Drafts" in proc.stdout, proc.stdout
    assert "never sent" in proc.stdout, "the CLI states the never-sends contract"
    assert len(corpus_imap.appends) == 1, "the draft APPENDed exactly once"


# ------------------------------------------- the negative: fail closed, visible
def test_no_password_anywhere_is_refused_visibly_and_nothing_connects(
        corpus_imap, imap_conn_factory, tmp_path, monkeypatch, patched_keyring):
    """The acceptance negative: NEITHER the keyring NOR the env holds a
    password -> the error is VISIBLE (it names the password problem, never
    a confusing login failure) and fail-closed: no connection is even
    opened, nothing executes, the approval stands."""
    from inboxpilot.approve.executor import approve, execute
    from inboxpilot.approve.proposer import propose_label

    _point_env_at(monkeypatch, corpus_imap, password=None)
    # patched_keyring is INSTALLED but EMPTY: no entry for this user
    store = _synced(tmp_path / "i154-neg.sqlite", imap_conn_factory)
    pid = propose_label(store, _needs_reply_thread(store), "needs-a-reply")
    approve(store, [pid])
    corpus_imap.reset_log()
    result = execute(store, pid)
    assert result["status"] == "error", result
    assert "no mailbox password" in result["reason"], \
        f"the visible fail-closed reason names the password: {result['reason']}"
    assert store.proposal(pid).status == "approved", \
        "fail closed: the approval stands, nothing executed"
    assert corpus_imap.commands == [] and corpus_imap.stores == [], \
        "no connection was opened and nothing touched the mailbox"


def test_cli_approve_without_any_password_fails_closed_with_the_visible_error(
        corpus_imap, imap_conn_factory, cli, tmp_path, monkeypatch):
    """The same negative through the CLI: the approval is recorded, the
    execution is refused with the visible password error, the exit is
    non-zero and the mailbox is never touched."""
    from inboxpilot.approve.proposer import propose_label

    _point_env_at(monkeypatch, corpus_imap, password=None)
    # the subprocess resolves the keyring on its own: the CI host's fail
    # backend holds nothing (the documented headless refusal)
    db = tmp_path / "i154-cli-neg.sqlite"
    store = _synced(db, imap_conn_factory)
    _record_connect_state(store, corpus_imap)
    pid = propose_label(store, _needs_reply_thread(store), "needs-a-reply")
    corpus_imap.reset_log()
    proc = cli(["approve", str(pid), "--db", str(db)])
    assert proc.returncode == 1, f"the refusal must be a visible failure:\n{proc.stdout}"
    assert "no mailbox password" in proc.stderr, proc.stderr
    assert f"#{pid} approved (recorded) - not executed" in proc.stderr, \
        "the CLI says the approval stands and nothing executed"
    assert corpus_imap.commands == [] and corpus_imap.stores == [], \
        "nothing connected or touched the mailbox"
    from inboxpilot.store import Store

    assert Store(db).proposal(pid).status == "approved"


# ------------------------------------------------- the web approval path
def test_the_web_execute_route_resolves_the_keyring_password(
        corpus_imap, imap_conn_factory, tmp_path, monkeypatch, patched_keyring):
    """The web approval path is harmonized through the same resolver: the
    execute POST builds its connection from the recorded settings + the
    keyring password (no env password), the effect lands exactly once, and
    the request writes NOTHING to os.environ (the I150 invariant)."""
    from test_web_connect_security import (  # the I150 in-process ASGI harness
        _assert_env_unchanged,
        _env_snapshot,
        _make_app,
        _RawSession,
        _seed_connected,
    )

    from inboxpilot.approve.proposer import payload_digest, propose_label

    _clear_imap_env(monkeypatch)
    db = tmp_path / "i154-web.sqlite"
    store = _synced(db, imap_conn_factory)
    _seed_connected(db, "127.0.0.1", corpus_imap.port, corpus_imap.credentials["user"])
    _store_keyring_password(patched_keyring, corpus_imap)
    pid = propose_label(store, _needs_reply_thread(store), "needs-a-reply")
    digest = payload_digest(store.proposal(pid).payload)
    app = _make_app(db)
    sess = _RawSession(app)
    status, body, _ = sess.get("/approvals")
    assert status == 200 and sess.cookie and sess.token, body[:400]
    env = _env_snapshot()
    status, body, _ = sess.post(f"/approvals/{pid}/approve", {"digest": digest})
    assert status == 200, body[:400]
    corpus_imap.reset_log()
    status, body, _ = sess.post(f"/approvals/{pid}/execute", {"digest": digest})
    _assert_env_unchanged(env, "the web execute request")
    assert status == 200, body[:400]
    from inboxpilot.store import Store

    assert Store(db).proposal(pid).status == "executed", \
        "the web execute landed through the resolver-sourced connection"
    assert len(corpus_imap.stores) == 1, "the effect landed exactly once"
