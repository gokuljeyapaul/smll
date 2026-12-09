"""I149 (issue #149, the local-web-security skill): localhost is not a trust
boundary, so the local web UI must refuse the web.

A page in the user's browser can submit a plain HTML form to
http://127.0.0.1:<port>/... (no CORS preflight applies); a DNS-rebinding page
can also read GET responses. Every seeded attack below therefore runs against
the REAL served app (a serve subprocess) with the local fake IMAP test server
as the "mailbox is unchanged" control:

  * a cross-origin POST (foreign Origin, no token) to EVERY mutating route is
    refused with 403 and changes nothing (store row counts, the fake IMAP
    command log);
  * a request whose Host header is not 127.0.0.1/localhost (DNS rebinding) is
    refused;
  * a request with no Origin and no Referer at all is refused;
  * GET on every route leaves the store's row counts unchanged (opening a
    thread must not write proposals);
  * approve and execute are two steps: the confirmation screen renders the
    exact effect and its payload digest; the execute POST must carry that
    digest, is refused without it or with a different one, and the effect
    happens exactly once;
  * the per-session CSRF token is in every rendered form and in the HTMX
    request header (a same-origin POST with it still works);
  * a route-inventory check fails when any mutating route lacks the CSRF guard
    (later slices cannot forget it).

RED on the pre-fix tree: every test below fails on the TODAY behaviour — the
cross-origin POST is accepted and executes (the fake server receives the
APPEND), the foreign Host is honoured, GET /thread/{id} writes draft proposals,
approve+execute is one request, no form carries a token, no guard exists.
"""
from __future__ import annotations

import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from conftest import DEMO_MBOX, PROJECT_ROOT

pytestmark = pytest.mark.fast

_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_CSRF_FIELD = "csrf_token"
_CSRF_HEADER = "X-CSRF-Token"


# ---------------------------------------------------------------- helpers
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Server:
    def __init__(self, proc, port, base):
        self.proc, self.port, self.base = proc, port, base

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            self.proc.kill()


def _start_ui(fake_imap, db_path):
    """The real `inboxpilot serve` subprocess over a real socket (the e2e web
    pattern), pointed at the local fake IMAP test server."""
    port = _free_port()
    env = dict(os.environ)
    env.update({"INBOXPILOT_IMAP_HOST": "127.0.0.1", "INBOXPILOT_IMAP_PORT": str(fake_imap.port),
                "INBOXPILOT_IMAP_USER": fake_imap.credentials["user"],
                "INBOXPILOT_IMAP_PASSWORD": fake_imap.credentials["password"],
                "INBOXPILOT_IMAP_SSL": "0"})
    proc = subprocess.Popen(
        [sys.executable, "-m", "inboxpilot", "serve", "--port", str(port), "--db", str(db_path)],
        cwd=str(PROJECT_ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base}/healthz", timeout=2) as r:
                if r.status == 200:
                    return _Server(proc, port, base)
        except (urllib.error.URLError, OSError):
            pass
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise AssertionError(f"serve exited rc={proc.returncode} before /healthz:\n{out}")
        time.sleep(0.3)
    proc.terminate()
    raise AssertionError("serve did not become healthy in 90s")


def _http(method, url, data=None, headers=None, timeout=60):
    body = urllib.parse.urlencode(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if body is not None:
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace"), \
                {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), \
            {k.lower(): v for k, v in e.headers.items()}


class _Session:
    """The browser's same-origin posture over stdlib HTTP: the session cookie
    set by the first GET plus the CSRF token rendered into the page's forms."""

    def __init__(self, base):
        self.base, self.cookie, self.token = base, "", ""

    def get(self, path):
        status, body, headers = _http("GET", self.base + path)
        if status == 200 and not self.cookie:
            sc = headers.get("set-cookie", "")
            first = sc.split(";")[0]
            if "=" in first:
                self.cookie = first.strip()
        if status == 200 and not self.token:
            m = re.search(rf'name="{_CSRF_FIELD}" value="([^"]+)"', body)
            if m:
                self.token = m.group(1)
        return status, body, headers

    def post(self, path, data=None, headers=None, token_in="form"):
        d = dict(data or {})
        h = {"Origin": self.base, **(headers or {})}
        if self.cookie:
            h.setdefault("Cookie", self.cookie)
        if self.token and token_in == "form":
            d.setdefault(_CSRF_FIELD, self.token)
        if self.token and token_in == "header":
            h[_CSRF_HEADER] = self.token
        return _http("POST", self.base + path, data=d or None, headers=h)


def _counts(db_path) -> dict[str, int]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return {t: int(con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
                for t in ("threads", "messages", "outputs", "proposals",
                          "corrections", "audit_log")}
    finally:
        con.close()


def _mailbox_untouched(fake_imap) -> None:
    assert fake_imap.commands == [] and fake_imap.appends == [] \
        and fake_imap.stores == [] and fake_imap.moves == [], \
        "the fake IMAP server's log proves nothing touched the mailbox"


@pytest.fixture
def plain_db(tmp_path):
    """Demo mailbox imported and triaged, nothing else (the GET control)."""
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.triage.engine import triage_db

    db = tmp_path / "sec-plain.sqlite"
    store = Store(db)
    store.import_messages(parse_mbox(DEMO_MBOX))
    triage_db(db, engine="rules")
    return db


@pytest.fixture
def seeded_db(tmp_path):
    """Demo mailbox imported, triaged, with one draft proposal and one label
    proposal waiting (through the product's own engines - approval targets)."""
    from inboxpilot.approve.proposer import propose_drafts, propose_label
    from inboxpilot.drafts.engine import draft_db
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.triage.engine import triage_db

    db = tmp_path / "sec-seeded.sqlite"
    store = Store(db)
    store.import_messages(parse_mbox(DEMO_MBOX))
    triage_db(db, engine="rules")
    draft_db(db, engine="templates")
    propose_drafts(store)
    bulk = [t for t in store.threads() if t.bucket in ("newsletter", "promotion")]
    assert bulk, "the demo mailbox has bulk threads to label"
    propose_label(store, bulk[0], "newsletters")
    return db


def _ids(db):
    """The concrete ids the route templates need: a needs-reply thread, its
    draft proposal, and the label proposal."""
    from inboxpilot.store import Store

    store = Store(db)
    needs = next(t.id for t in store.threads() if t.bucket == "needs_reply")
    draft_pid = next(p.id for p in store.proposals() if p.kind == "save_draft")
    label_pid = next(p.id for p in store.proposals() if p.kind == "label")
    return needs, draft_pid, label_pid


def _mutating_paths(db, tid, pid) -> list[str]:
    """Every mutating route the app exposes, with concrete ids substituted
    (enumerated from the real app, so a new route joins the matrix by itself)."""
    from inboxpilot.webapp import create_app

    app = create_app(db, imap_configured=False)
    out = []
    for r in app.routes:
        methods = getattr(r, "methods", None) or set()
        if methods & _MUTATING_METHODS:
            out.append(r.path.replace("{tid}", str(tid)).replace("{pid}", str(pid))
                        .replace("{bucket}", "newsletter"))
    assert out, "the app must expose mutating routes to protect"
    return sorted(out)


def _attack_body(concrete_path) -> dict:
    """A plausible attacker body per route (the forged form a web page sends)."""
    if concrete_path.endswith("/draft/edit"):
        return {"text": "Forged from a web page."}
    if concrete_path == "/connect":
        return {"host": "evil.example", "user": "attacker@evil.example", "port": "993"}
    return {}


# ------------------------------------------------- the route inventory guard
def test_every_mutating_route_carries_the_csrf_guard_and_the_host_pin(tmp_path):
    """The inventory test: a mutating route without the CSRF guard FAILS here
    (so later slices cannot forget it), and the app is wrapped by the
    TrustedHost pin (DNS rebinding) plus the per-session token machinery."""
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    from inboxpilot import webapp
    from inboxpilot.webapp import create_app

    app = create_app(tmp_path / "inventory.sqlite", imap_configured=False)
    guarded = []
    for r in app.routes:
        methods = getattr(r, "methods", None) or set()
        if not (methods & _MUTATING_METHODS):
            continue
        deps = [getattr(d, "dependency", None) for d in getattr(r, "dependencies", [])]
        assert any(d is webapp._csrf_guard for d in deps), \
            f"{r.path} mutates without the CSRF guard - add dependencies=[Depends(_csrf_guard)]"
        guarded.append(r.path)
    assert guarded, "the app must have mutating routes for the guard to bind"
    mids = {getattr(m, "cls", None): m for m in app.user_middleware}
    assert TrustedHostMiddleware in mids, "the TrustedHost pin must wrap the app"
    assert mids[TrustedHostMiddleware].kwargs.get("allowed_hosts") \
        == ["127.0.0.1", "localhost"], "the Host allowlist is exactly the local bind"
    assert webapp._CsrfSessionMiddleware in mids, "the per-session token middleware must wrap the app"


# ----------------------------------------------- the cross-origin attack matrix
def test_a_cross_origin_post_to_every_mutating_route_is_refused_and_changes_nothing(
        fake_imap, seeded_db):
    """The attack: a page at evil.example submits a plain form POST to every
    mutating route (no CORS preflight, no cookie, no token). Every one must be
    refused with 403, and the store row counts + the fake IMAP command log
    must be untouched."""
    tid, draft_pid, label_pid = _ids(seeded_db)
    server = _start_ui(fake_imap, seeded_db)
    try:
        before = _counts(seeded_db)
        statuses = {}
        for concrete in _mutating_paths(seeded_db, tid, draft_pid):
            status, _, _ = _http("POST", server.base + concrete,
                                 data=_attack_body(concrete),
                                 headers={"Origin": "http://evil.example"})
            statuses[concrete] = status
        unrefused = {p: s for p, s in statuses.items() if s != 403}
        assert not unrefused, \
            f"every cross-origin POST must be refused with 403 (got: {statuses})"
        assert _counts(seeded_db) == before, \
            f"refused requests changed the store: {_counts(seeded_db)} != {before}"
        _mailbox_untouched(fake_imap)
    finally:
        server.stop()


def test_a_request_with_no_origin_and_no_referer_is_refused(fake_imap, seeded_db):
    """A forged POST stripped of both headers (the curl shape) is refused too:
    missing is not trusted, only the app's own origin is."""
    tid, draft_pid, _ = _ids(seeded_db)
    server = _start_ui(fake_imap, seeded_db)
    try:
        before = _counts(seeded_db)
        status, _, _ = _http("POST", server.base + f"/thread/{tid}/approve")
        assert status == 403, \
            f"a POST with no Origin/Referer must be refused with 403 (got {status})"
        assert _counts(seeded_db) == before
        _mailbox_untouched(fake_imap)
    finally:
        server.stop()


def test_a_foreign_host_header_is_refused(fake_imap, seeded_db):
    """DNS rebinding: the page's Host header (evil.example, resolving to
    127.0.0.1) must be refused on every route - that is what stops a rebound
    page from READING the mail summaries. localhost stays allowed (the app's
    own address)."""
    server = _start_ui(fake_imap, seeded_db)
    try:
        for path in ("/", "/approvals", "/briefing"):
            status, _, _ = _http("GET", server.base + path, headers={"Host": "evil.example"})
            assert status in (400, 403), \
                f"GET {path} with Host: evil.example must be refused (got {status})"
        status, _, _ = _http("GET", server.base + "/", headers={"Host": "localhost"})
        assert status == 200, "the app's own localhost Host is served"
        status, _, _ = _http("GET", server.base + "/")
        assert status == 200, "the app's own 127.0.0.1 Host is served"
    finally:
        server.stop()


# ------------------------------------------------------- GET never writes
def test_get_on_every_route_leaves_the_store_row_counts_unchanged(fake_imap, plain_db):
    """Side-effect-free GET: rendering every screen (a view, a prefetch, a
    crawler's walk) must not write proposals, outputs, threads or audit rows -
    opening a needs-reply thread proposes nothing anymore."""
    from inboxpilot.store import Store

    server = _start_ui(fake_imap, plain_db)
    try:
        tid = next(t.id for t in Store(plain_db).threads() if t.bucket == "needs_reply")
        before = _counts(plain_db)
        for path in ("/", f"/thread/{tid}", "/approvals", "/briefing",
                     "/connect", "/healthz"):
            status, _, _ = _http("GET", server.base + path)
            assert status == 200, f"GET {path} renders (got {status})"
        after = _counts(plain_db)
        assert after == before, \
            f"GET wrote to the store: {after} != {before} (proposals/outputs/audit grew)"
        _mailbox_untouched(fake_imap)
    finally:
        server.stop()


# ------------------------------------ approve and execute are two steps
def test_execute_is_a_separate_step_bound_to_the_rendered_digest(fake_imap, seeded_db):
    """The split: approving renders the exact effect and its payload digest and
    touches nothing; the execute POST must carry that digest - without it, or
    with a different one, it is refused - and the effect happens exactly once
    (a replay is refused with no second APPEND)."""
    tid, draft_pid, _ = _ids(seeded_db)
    server = _start_ui(fake_imap, seeded_db)
    try:
        sess = _Session(server.base)
        sess.get("/")
        assert sess.cookie and sess.token, "the page set the session cookie and rendered a token"
        # I152: the rendered thread screen embeds the payload digest into the
        # approve form itself - the approve POST carries what was shown
        _, screen, _ = sess.get(f"/thread/{tid}")
        m_approve = re.search(r'name="digest" value="([0-9a-f]{64})"', screen)
        assert m_approve, "the approve form carries the rendered payload digest"
        # step 1: approve renders the confirmation (the exact effect + digest)
        status, body, _ = sess.post(f"/thread/{tid}/approve",
                                    data={"digest": m_approve.group(1)})
        assert status == 200, f"the approve step renders (got {status})"
        m = re.search(r'name="digest" value="([^"]+)"', body)
        assert m, "the confirmation screen renders the payload digest into the execute form"
        digest = m.group(1)
        assert re.search(r'id="confirm-digest"[^>]*>\s*[0-9a-f]{16,}', body), \
            "the digest is VISIBLE on the confirmation screen"
        assert 'id="confirm-execute"' in body, "the confirmation carries the execute step"
        _mailbox_untouched(fake_imap)
        from inboxpilot.store import Store

        assert Store(seeded_db).proposal(draft_pid).status != "executed", \
            "the approve step did not execute anything"
        # execute without the rendered digest: refused, nothing happens
        status, _, _ = sess.post(f"/thread/{tid}/execute")
        assert status == 403, f"execute without the digest must be refused (got {status})"
        # execute with a DIFFERENT digest: refused, nothing happens
        status, _, _ = sess.post(f"/thread/{tid}/execute",
                                 data={"digest": "0" * 64})
        assert status == 403, f"execute with a different digest must be refused (got {status})"
        _mailbox_untouched(fake_imap)
        # the proper execute: the effect happens exactly once
        status, body, _ = sess.post(f"/thread/{tid}/execute", data={"digest": digest})
        assert status == 200, f"the execute step renders (got {status})"
        assert len(fake_imap.appends) == 1, "exactly one APPEND after the executed step"
        assert Store(seeded_db).proposal(draft_pid).status == "executed"
        # the replay is refused: exactly once, no second APPEND
        status, body, _ = sess.post(f"/thread/{tid}/execute", data={"digest": digest})
        assert status == 200 and "exactly once" in body, \
            "a replayed execute is refused visibly (the exactly-once gate)"
        assert len(fake_imap.appends) == 1, "no second APPEND ever"
    finally:
        server.stop()


def test_the_approvals_queue_confirms_with_the_digest_too(corpus_imap, tmp_path):
    """The same two-step on the approvals queue row, against a SYNCED label
    (the payload carries the mailbox info, so execution really STOREs): the
    approve step renders the row's confirmation (exact preview + digest);
    execute without or with a wrong digest is refused; with it, the label
    executes exactly once."""
    from inboxpilot.approve.proposer import propose_label
    from inboxpilot.imapconn import ImapConn
    from inboxpilot.store import Store
    from inboxpilot.sync import sync_mailbox

    db = tmp_path / "sec-queue.sqlite"
    store = Store(db)

    def _factory():
        return ImapConn("127.0.0.1", corpus_imap.port, corpus_imap.credentials["user"],
                        corpus_imap.credentials["password"], ssl=False)

    sync_mailbox(store, _factory, folders=["INBOX", "Archive"])
    thread = next(t for t in store.threads() if t.bucket == "needs_reply")
    label_pid = propose_label(store, thread, "needs-a-reply")
    row = store.proposal(label_pid)
    assert row is not None and row.payload["mailbox"]["uid"] > 0, \
        "the synced label carries the IMAP uid it will operate on"
    server = _start_ui(corpus_imap, db)
    try:
        sess = _Session(server.base)
        sess.get("/approvals")
        assert sess.token, "the approvals screen rendered a token"
        # I152: the row's approve form carries its rendered payload digest
        status, qbody, _ = sess.get("/approvals")
        assert status == 200
        m_row = re.search(r'name="digest" value="([0-9a-f]{64})"', qbody)
        assert m_row, "the queue's approve form carries the rendered digest"
        status, body, _ = sess.post(f"/approvals/{label_pid}/approve",
                                    data={"digest": m_row.group(1)})
        assert status == 200 and 'name="digest"' in body, \
            "the queue's approve step renders the digest-bound confirmation"
        m = re.search(r'name="digest" value="([^"]+)"', body)
        assert m, "the confirmation renders the payload digest"
        digest = m.group(1)
        assert corpus_imap.stores == [] and corpus_imap.moves == [], \
            "the approve step touched nothing"
        status, _, _ = sess.post(f"/approvals/{label_pid}/execute")
        assert status == 403, "execute without the digest is refused"
        status, _, _ = sess.post(f"/approvals/{label_pid}/execute",
                                 data={"digest": "f" * 64})
        assert status == 403, "execute with a different digest is refused"
        assert corpus_imap.stores == [], "the refused executes touched nothing"
        status, body, _ = sess.post(f"/approvals/{label_pid}/execute",
                                    data={"digest": digest})
        assert status == 200, "the executed step renders"
        assert Store(db).proposal(label_pid).status == "executed"
        assert len(corpus_imap.stores) == 1 and "+FLAGS" in corpus_imap.stores[0], \
            "exactly one STORE executed"
    finally:
        server.stop()


# ------------------------------------------- the token's positive surfaces
def test_the_token_flows_through_every_form_and_the_htmx_header(fake_imap, seeded_db):
    """The token reaches every form (plain HTML POST) and every HTMX request
    (the X-CSRF-Token header); a same-origin POST carrying it still works -
    the UI stays functional, only the web is locked out."""
    tid, draft_pid, _ = _ids(seeded_db)
    server = _start_ui(fake_imap, seeded_db)
    try:
        sess = _Session(server.base)
        for path in ("/", "/approvals"):
            status, body, _ = sess.get(path)
            assert status == 200
            forms = body.count("<form")
            tokens = re.findall(rf'name="{_CSRF_FIELD}" value="([^"]+)"', body)
            assert forms == len(tokens) and forms > 0, \
                f"every form on {path} carries the CSRF token ({len(tokens)} of {forms})"
            assert all(tokens), "no empty token is rendered"
        assert 'name="csrf-token"' in sess.get("/")[1], \
            "the HTMX header surface (the meta tag) is on every page"
        # the header surface: a same-origin POST with the token in the header works
        status, _, _ = sess.post(f"/thread/{tid}/draft", token_in="header")
        assert status == 200, "the HTMX header surface is accepted"
        # the form surface: the same POST through the form field works too
        sess.get(f"/thread/{tid}")  # re-render (a fresh token per page is fine)
        status, _, _ = sess.post(f"/thread/{tid}/draft/edit",
                                 data={"text": "Edited through the token-carrying form."})
        assert status == 200, "the form surface is accepted"
    finally:
        server.stop()
