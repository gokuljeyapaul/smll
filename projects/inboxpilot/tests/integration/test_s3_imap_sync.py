"""A13/A14 (S3): the incremental sync engine against the LOCAL fake IMAP test
server (the real stdlib imaplib client, the recorded sanitized contract corpus,
no real account - G3). The sync contracts: every message processed exactly
once (first sync, new arrivals, restarts, folder moves, expunges, flag edits),
UIDVALIDITY change forces a full resync without duplicates, reads use BODY.PEEK
and never set \\Seen (a non-PEEK read provably does), UID FETCH pages in
batches, and the exchange matches the committed sanitized sync contract."""
from __future__ import annotations

import json
import pathlib

import pytest

from conftest import IMAP_CONTRACTS, SYNC_CORPUS

pytestmark = pytest.mark.fast

INBOX_N = 10  # the committed corpus: 10 INBOX messages + 2 in Archive
ARCHIVE_N = 2


def _store(tmp_path, name="s3.sqlite"):
    from inboxpilot.store import Store

    return Store(pathlib.Path(tmp_path) / name)


def _sync(store, conn_factory, folders=("INBOX", "Archive")):
    from inboxpilot.sync import sync_mailbox

    return sync_mailbox(store, conn_factory, folders=list(folders))


def _counts(report):
    return {f.folder: (f.new, f.moved, f.vanished, f.edited, f.resynced) for f in report.folders}


# ---- the harness itself speaks the S3 UID dialect (passes from RED on) ----

def test_fake_server_speaks_the_s3_uid_contract(corpus_imap):
    """The fake server's UID dialect is real IMAP enough for the stdlib client:
    STATUS carries UIDVALIDITY/UIDNEXT, UID SEARCH lists UIDs, UID FETCH with
    BODY.PEEK reads the body WITHOUT setting \\Seen, a plain BODY[] read DOES
    set it (so the PEEK proof means something), UID STORE mutates flags and
    UID MOVE moves the message to a new UID in the destination folder."""
    import imaplib

    c = imaplib.IMAP4("127.0.0.1", corpus_imap.port)
    c.login(corpus_imap.credentials["user"], corpus_imap.credentials["password"])
    typ, data = c.status("INBOX", "(UIDVALIDITY UIDNEXT MESSAGES)")
    assert typ == "OK" and b"UIDVALIDITY 1" in data[0] and b"MESSAGES 10" in data[0], data
    assert c.select("INBOX")[0] == "OK"
    typ, data = c.uid("search", None, "ALL")
    assert typ == "OK" and len(data[0].split()) == INBOX_N, data
    uid1 = data[0].split()[0]

    # BODY.PEEK[] read: body comes back, no \Seen ever
    typ, data = c.uid("fetch", uid1.decode(), "(UID FLAGS INTERNALDATE BODY.PEEK[])")
    assert typ == "OK", data
    raw = b"".join(part[1] for part in data if isinstance(part, tuple))
    assert b"kick-off" in raw or b"workshop" in raw, raw[:200]
    assert corpus_imap.flags_of("INBOX", int(uid1)) == [], \
        "a BODY.PEEK read must not set \\Seen"

    # a non-PEEK BODY[] read sets \Seen - the control that makes PEEK provable
    typ, data = c.uid("fetch", uid1.decode(), "(BODY[])")
    assert typ == "OK" and "\\Seen" in (corpus_imap.flags_of("INBOX", int(uid1)) or []), \
        "a plain BODY[] read marks the message seen (the PEEK control)"

    # UID STORE +FLAGS
    typ, data = c.uid("store", uid1.decode(), "+FLAGS", "(newsletters)")
    assert typ == "OK" and "newsletters" in (corpus_imap.flags_of("INBOX", int(uid1)) or [])
    assert len(corpus_imap.stores) == 1, corpus_imap.stores

    # UID MOVE to Archive: a new UID there, gone from INBOX
    assert c.select("Archive")[0] == "OK"
    typ, data = c.uid("search", None, "ALL")
    archive_uid = data[0].split()[-1].decode()
    assert c.select("INBOX")[0] == "OK"
    typ, data = c.uid("move", uid1.decode(), "Archive")
    assert typ == "OK", data
    assert corpus_imap.flags_of("INBOX", int(uid1)) is None, "the source lost the message"
    c.logout()
    c2 = imaplib.IMAP4("127.0.0.1", corpus_imap.port)
    c2.login(corpus_imap.credentials["user"], corpus_imap.credentials["password"])
    assert c2.select("Archive")[0] == "OK"
    typ, data = c2.uid("search", None, "ALL")
    uids = [int(u) for u in data[0].split()]
    assert len(uids) == ARCHIVE_N + 1, f"the moved message joined Archive: {uids}"
    assert int(archive_uid) in uids
    c2.logout()
    assert len(corpus_imap.moves) == 1 and corpus_imap.moves[0]["dst"] == "Archive"


# ---- A14: exactly-once semantics ----

def test_first_sync_imports_every_message_exactly_once(corpus_imap, imap_conn_factory, tmp_path):
    store = _store(tmp_path)
    report = _sync(store, imap_conn_factory)
    assert _counts(report)["INBOX"][:3] == (INBOX_N, 0, 0), _counts(report)
    assert _counts(report)["Archive"][:3] == (ARCHIVE_N, 0, 0), _counts(report)
    n_msgs, n_threads = store.counts()
    assert n_msgs == INBOX_N + ARCHIVE_N, store.counts()
    assert n_threads == 11, \
        "the corpus threads: 9 INBOX (the kickoff root+reply pair = one) + 2 Archive"
    # every message's mailbox info (folder + uid) is recorded
    assert store.mailbox_info("<s3-kickoff-root@testmail.example>") == {
        "folder": "INBOX", "uid": 1, "flags": [], "vanished_at": None}
    assert store.sync_state("INBOX")["uidvalidity"] == "1"
    assert len(store.sync_state("INBOX")["uid_map"]) == INBOX_N
    # each message processed exactly once: no event double-counting
    kinds = [e[0] for e in store.sync_events()]
    assert kinds.count("new") == INBOX_N + ARCHIVE_N, kinds


def test_second_sync_is_incremental_and_new_arrivals_are_triaged(
        corpus_imap, imap_conn_factory, tmp_path):
    store = _store(tmp_path)
    first = _sync(store, imap_conn_factory)
    assert first.triaged == 11, \
        "first sync triages every touched thread (the 11 corpus threads, once each)"
    corpus_imap.reset_log()
    corpus_imap.add_message(
        "INBOX",
        b"From: Nadia Haq <nadia.haq@northgate.example>\r\n"
        b"To: Priya Nair <priya@alderfinch.example>\r\n"
        b"Subject: Need the workshop quote by Thursday\r\n"
        b"Date: Mon, 07 Dec 2026 11:20:00 +0000\r\n"
        b"Message-ID: <s3-arrival-1@testmail.example>\r\n\r\n"
        b"Hi Priya,\r\n\r\nCould you send the workshop quote for the two oak\r\n"
        b"benches by Thursday? The client wants to confirm the order this week.\r\n\r\nNadia\r\n")
    second = _sync(store, imap_conn_factory)
    assert _counts(second)["INBOX"][:4] == (1, 0, 0, 0), _counts(second)
    # exactly-once: nothing else was fetched or reprocessed
    kinds = [e[0] for e in store.sync_events() if e[0] == "new"]
    assert len(kinds) == INBOX_N + ARCHIVE_N + 1
    # the arrival was triaged in the same sync run (triaged as it arrives)
    assert second.triaged == 1
    root = "<s3-arrival-1@testmail.example>"
    t = [t for t in store.threads() if t.root_message_id == root]
    assert t and t[0].bucket, "the new arrival's thread got a bucket during sync"
    assert t[0].bucket == "needs_reply", (t[0].bucket, t[0].reason)


def test_sync_processes_exactly_once_across_restart(corpus_imap, imap_conn_factory, tmp_path):
    """A restart (a fresh process/store open on the same db file) re-syncs
    incrementally: nothing is fetched again, nothing reprocessed (A14)."""
    from inboxpilot.store import Store

    db = pathlib.Path(tmp_path) / "restart.sqlite"
    first = _sync(Store(db), imap_conn_factory)
    assert first.new == INBOX_N + ARCHIVE_N
    # a NEW process re-opens the same store file and syncs again
    reopened = Store(db)
    second = _sync(reopened, imap_conn_factory)
    assert second.new == 0 and second.moved == 0 and second.vanished == 0 and second.edited == 0, \
        _counts(second)
    assert _counts(second)["INBOX"][0] == 0
    n_msgs, n_threads = reopened.counts()
    assert n_msgs == INBOX_N + ARCHIVE_N, reopened.counts()
    kinds = [e[0] for e in reopened.sync_events() if e[0] == "new"]
    assert len(kinds) == INBOX_N + ARCHIVE_N, "each message processed exactly once across restarts"


def test_sync_detects_folder_moves_as_moves_not_new(corpus_imap, imap_conn_factory, tmp_path):
    """A14's folder-move contract: a message moved INBOX -> Archive between syncs
    is recorded as ONE move (a new UID in the destination), never re-imported,
    and the source folder honestly reports the vanish."""
    store = _store(tmp_path)
    _sync(store, imap_conn_factory)
    root = "<s3-kickoff-root@testmail.example>"
    assert store.mailbox_info(root)["folder"] == "INBOX"
    dst_uid = corpus_imap.move_message("INBOX", 1, "Archive")
    assert dst_uid is not None
    report = _sync(store, imap_conn_factory)
    counts = _counts(report)
    assert counts["Archive"][1] == 1, f"the move is detected in the destination: {counts}"
    assert counts["INBOX"][2] == 1, f"the source honestly reports the vanish: {counts}"
    assert counts["Archive"][0] == 0 and counts["INBOX"][0] == 0, \
        "a moved message is never re-imported as new"
    info = store.mailbox_info(root)
    assert info["folder"] == "Archive" and info["uid"] == dst_uid and info["vanished_at"] is None, info
    moves = [e for e in store.sync_events() if e[0] == "moved"]
    assert len(moves) == 1 and moves[0][3] == root, moves
    # the message exists exactly once in the store (dedupe by Message-ID)
    n_msgs, _ = store.counts()
    assert n_msgs == INBOX_N + ARCHIVE_N


def test_sync_detects_vanished_messages(corpus_imap, imap_conn_factory, tmp_path):
    store = _store(tmp_path)
    _sync(store, imap_conn_factory)
    assert corpus_imap.delete_message("INBOX", 4)
    report = _sync(store, imap_conn_factory)
    assert _counts(report)["INBOX"][2] == 1, _counts(report)
    vanished = [e for e in store.sync_events() if e[0] == "vanished"]
    assert len(vanished) == 1 and vanished[0][3] == "<s3-promo-1@testmail.example>", vanished
    assert store.mailbox_info("<s3-promo-1@testmail.example>")["vanished_at"] is not None
    # the local record survives (it was real mail) but is never reprocessed
    n_msgs, _ = store.counts()
    assert n_msgs == INBOX_N + ARCHIVE_N
    kinds = [e[0] for e in store.sync_events() if e[0] == "new"]
    assert len(kinds) == INBOX_N + ARCHIVE_N, "a vanished message is not re-imported"


def test_sync_detects_flag_edits_without_reprocessing(corpus_imap, imap_conn_factory, tmp_path):
    store = _store(tmp_path)
    _sync(store, imap_conn_factory)
    assert corpus_imap.set_flags("INBOX", 6, ["\\Seen", "\\Answered"])
    report = _sync(store, imap_conn_factory)
    assert _counts(report)["INBOX"][3] == 1, f"the flag change is one edit event: {_counts(report)}"
    assert _counts(report)["INBOX"][0] == 0, "an edit never re-imports"
    edits = [e for e in store.sync_events() if e[0] == "edited"]
    assert len(edits) == 1 and edits[0][3] == "<s3-flight-1@testmail.example>", edits
    info = store.mailbox_info("<s3-flight-1@testmail.example>")
    assert info["flags"] == ["\\Seen", "\\Answered"], info


def test_uidvalidity_change_forces_full_resync_without_duplicates(
        corpus_imap, imap_conn_factory, tmp_path):
    """A13's UIDVALIDITY-change contract: after the server resets UIDs, the
    folder's cached UID map is void, the sync refetches everything, dedupes by
    Message-ID and processes nothing twice (a visible resync flag)."""
    store = _store(tmp_path)
    _sync(store, imap_conn_factory)
    corpus_imap.set_uidvalidity("INBOX", "38741")
    report = _sync(store, imap_conn_factory)
    inbox = [f for f in report.folders if f.folder == "INBOX"][0]
    assert inbox.uidvalidity_changed, "the change is detected and VISIBLE"
    assert inbox.new == 0 and inbox.moved == 0, "the resync dedupes every known message"
    assert inbox.resynced == INBOX_N, "every message was relearned under the new UIDs"
    assert store.sync_state("INBOX")["uidvalidity"] == "38741"
    n_msgs, _ = store.counts()
    assert n_msgs == INBOX_N + ARCHIVE_N, "no duplicates ever"
    kinds = [e[0] for e in store.sync_events() if e[0] == "new"]
    assert len(kinds) == INBOX_N + ARCHIVE_N, "each message still processed exactly once"


# ---- A13: the adapter dialect contracts ----

def test_sync_reads_use_body_peek_and_never_set_seen(corpus_imap, imap_conn_factory, tmp_path):
    store = _store(tmp_path)
    report = _sync(store, imap_conn_factory)
    assert report.new == INBOX_N + ARCHIVE_N
    for folder in ("INBOX", "Archive"):
        for m in corpus_imap.messages_in(folder):
            assert "\\Seen" not in m["flags"], f"a sync read set \\Seen on uid {m['uid']}"
    assert corpus_imap.stores == [], f"a sync read must never STORE: {corpus_imap.stores}"
    assert all("BODY.PEEK[]" in f for f in corpus_imap.uid_fetches), corpus_imap.uid_fetches
    assert not any("BODY[]" in f.replace("BODY.PEEK[]", "") for f in corpus_imap.uid_fetches), \
        "no non-PEEK body fetch anywhere in the sync"


def test_sync_paginates_uid_fetch_in_batches(corpus_imap, imap_conn_factory, tmp_path):
    """The pagination contract: many messages, paged UID FETCH ranges, every
    message fetched exactly once."""
    for i in range(30):
        corpus_imap.add_message(
            "INBOX",
            (f"From: Bulk Sender <bulk{i}@toolroom-news.example>\r\n"
             f"To: priya@alderfinch.example\r\n"
             f"Subject: Reader tip {i}\r\n"
             f"Date: Mon, 07 Dec 2026 12:00:00 +0000\r\n"
             f"Message-ID: <s3-page-{i}@testmail.example>\r\n"
             f"List-Unsubscribe: <https://toolroom-news.example/leave>\r\n"
             f"Precedence: bulk\r\n\r\nTip {i} for the weekend workshop.\r\n").encode())
    total = INBOX_N + 30
    store = _store(tmp_path)
    report = _sync(store, imap_conn_factory, folders=("INBOX",))
    inbox = [f for f in report.folders if f.folder == "INBOX"][0]
    assert inbox.new == total
    assert inbox.pages >= 2, f"fetching {total} messages must paginate: {inbox.pages} pages"
    assert len(store.sync_state("INBOX")["uid_map"]) == total
    assert store.counts()[0] == total


def test_sync_exchange_matches_the_committed_sanitized_contract(
        corpus_imap, imap_conn_factory, tmp_path):
    """The first-sync exchange is exactly the recorded, sanitized contract
    (tags normalized away): connect, STATUS, EXAMINE, UID SEARCH, paged
    BODY.PEEK fetches, LOGOUT - and no STORE anywhere (the read path)."""
    contract_path = IMAP_CONTRACTS / "sync_session.json"
    assert contract_path.is_file(), "the recorded sanitized sync contract must be committed"
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    store = _store(tmp_path)
    _sync(store, imap_conn_factory)
    verbs = [c.split(" ")[0].upper() for c in corpus_imap.commands]
    assert verbs == contract["expected_command_verbs"], (verbs, contract["expected_command_verbs"])
    assert contract["sanitized"] is True and "imaplib" in contract["client_library"]
    assert "BODY.PEEK" in contract["session"], contract
    assert corpus_imap.stores == []


def test_bounded_retries_recover_then_fail_closed(corpus_imap, monkeypatch):
    """A13's backoff contract: transient connection drops are retried a BOUNDED
    number of times with backoff and then recovered; a dead server fails closed
    with a visible error after the bound - never an infinite loop."""
    from inboxpilot.imapconn import MailboxUnreachable, connect_imap

    settings = {"host": "127.0.0.1", "port": corpus_imap.port, "ssl": False,
                "user": corpus_imap.credentials["user"],
                "password": corpus_imap.credentials["password"]}
    sleeps: list[float] = []
    corpus_imap.drop_next_n = 2
    conn, attempts = connect_imap(settings, attempts=3, delay=0.01, backoff=2.0,
                                  sleeper=sleeps.append)
    assert attempts == 3, "the 3rd attempt connected (2 drops tolerated)"
    assert sleeps[:2] == [0.01, 0.02], f"backoff honours the doubling: {sleeps}"
    conn.logout()

    corpus_imap.drop_next_n = 99  # effectively dead
    with pytest.raises(MailboxUnreachable, match="after 3 attempts"):
        connect_imap(settings, attempts=3, delay=0.01, backoff=2.0, sleeper=sleeps.append)


def test_sync_without_a_mailbox_fails_closed_visible(tmp_path, monkeypatch):
    for var in ("INBOXPILOT_IMAP_HOST", "INBOXPILOT_IMAP_PORT", "INBOXPILOT_IMAP_USER",
                "INBOXPILOT_IMAP_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    from inboxpilot.imapconn import ImapConn
    from inboxpilot.sync import sync_mailbox

    with pytest.raises(RuntimeError, match="no mailbox is connected"):
        ImapConn.from_env()
    store = _store(tmp_path)
    with pytest.raises(RuntimeError, match="no mailbox is connected"):
        sync_mailbox(store, ImapConn.from_env, folders=["INBOX"])
    store.init_schema()  # the schema exists; it stays EMPTY - nothing was invented
    assert store.counts() == (0, 0), "nothing was invented without a mailbox"
    assert store.sync_events() == []


def test_the_corpus_is_committed_and_sanitized():
    corpus = json.loads(SYNC_CORPUS.read_text(encoding="utf-8"))
    assert corpus["sanitized"] is True
    assert len(corpus["messages"]) == INBOX_N + ARCHIVE_N
    assert corpus["owner_addr"] == "priya@alderfinch.example"
    for m in corpus["messages"]:
        assert "Message-ID:" in m["raw"]
        assert ".example" in m["raw"], \
            "every domain in the corpus is a reserved .example domain (RFC 2606 - synthetic)"
    assert corpus["messages"][0]["folder"] == "INBOX"
    assert corpus["messages"][-1]["folder"] == "Archive"
