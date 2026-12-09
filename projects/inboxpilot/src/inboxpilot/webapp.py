"""The inboxpilot UI (A10/A18/A22/A23): FastAPI + HTMX over the ui-build kit
(``static/ui/tokens.css`` = docs/personality.json's approved palette verbatim,
``static/ui/components.css``, ``static/base.css`` layout only), every visible
string from ``static/copy.json`` via :mod:`inboxpilot.uicopy` (the single copy
file docs/personality.json names; A23). The screens: the inbox (threads by
bucket, needs-reply first, **Sync now** the one primary), a thread (the
summary, actions with dates, then the draft — approve = **Save to Drafts**,
never a send affordance), the approvals queue (the exact IMAP preview before
any approval — the executor stays the only code that touches the mailbox),
the daily briefing (read-only by construction; Share copies plain text) and
Connect (IMAP; Gmail disabled visibly per D3).

I149 (issue #149, the local-web-security skill): localhost is not a trust
boundary, so the app refuses the web. Every non-GET route carries the
``_csrf_guard`` dependency (a per-session signed CSRF token in every form +
the HTMX header, and an Origin/Referer check against the app's own origin —
missing or foreign is 403); ``TrustedHostMiddleware`` pins the Host header to
127.0.0.1/localhost (DNS rebinding cannot read or submit); GET never writes
(opening a thread proposes nothing); and approve is split from execute — the
confirmation screen renders the exact effect and its payload digest, and the
execute POST must carry that digest (a stale or forged screen is refused).

I150 (issue #150, the same skill's rule 5): no request value reaches
process-global config, and a stored password never travels to a new
endpoint. POST /connect writes NOTHING to ``os.environ`` — the submitted
host/port/user are validated (hostname syntax, port range) and passed
explicitly to ``connect_mailbox``, which persists the non-secret settings in
the store in one transaction. When the endpoint differs from the recorded
settings the password must be typed in the same form (the visible re-entry
refusal otherwise); TLS is the default and plaintext a loopback-only choice.

The ``?ui-state=`` / ``?ui-theme=`` hook exists ONLY in test builds
(``INBOXPILOT_UI_STATES=1``, read per request, the import lazy);
tests/unit/test_personality_static.py asserts both the behaviour and the
source shape (A23: the hook is absent from the production build).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import pathlib
import re
import secrets
from typing import Any

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from inboxpilot import __version__
from inboxpilot.langs import enabled_languages, is_configured_candidate, language_name, sender_language
from inboxpilot.store import Store
from inboxpilot.uicopy import COPY, tf

BASE = pathlib.Path(__file__).resolve().parent
_UI_STATES_ENV = "INBOXPILOT_UI_STATES"

# the cookie that carries the per-session id (no secret in it: the signature
# lives server-side; HttpOnly + SameSite=Strict per the local-web-security
# cookie rule) and the two surfaces the signed token travels on: the hidden
# input every form carries, and the header every HTMX request carries.
_CSRF_COOKIE = "ip_csrf_session"
_CSRF_FIELD = "csrf_token"
_CSRF_HEADER = "x-csrf-token"
_SID_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
# the Host allowlist: the app binds 127.0.0.1, so these two names (any port —
# TrustedHost matches the host part) are the only addresses it answers to.
_ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
# I150: the /connect form's TLS-off choice is legal only on these hosts (the
# fake test server's plaintext shape); every other host must keep TLS.
_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
_HOSTNAME_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")


def _valid_imap_host(host: str) -> bool:
    """A syntactically valid IMAP hostname (I150): an RFC 1123 name (each
    label alphanumeric/hyphen, no leading/trailing hyphen), an IPv4 literal,
    or an IPv6 literal - and nothing else. A value carrying a scheme, a
    slash, userinfo or an embedded port never names a host and is refused
    before any connection is attempted."""
    if not host or len(host) > 253:
        return False
    if ":" in host:  # an IPv6 literal: hex digits and colons, at least two colons
        return host.count(":") >= 2 and re.fullmatch(r"[0-9A-Fa-f:]+", host) is not None
    if _IPV4_RE.fullmatch(host):
        return all(0 <= int(octet) <= 255 for octet in host.split("."))
    return all(_HOSTNAME_LABEL_RE.fullmatch(label) for label in host.split("."))


class _CsrfSigner:
    """The per-app signing key: a CSRF token is the session id signed with
    HMAC-SHA256, so a token minted for one session cannot be replayed in
    another and the signature cannot be forged without the per-process
    secret."""

    def __init__(self, secret: bytes | None = None) -> None:
        self._secret = secret if secret is not None else secrets.token_bytes(32)

    def _sig(self, sid: str) -> str:
        return hmac.new(self._secret, sid.encode("utf-8"),
                        hashlib.sha256).hexdigest()[:32]

    def token(self, sid: str) -> str:
        return f"{sid}.{self._sig(sid)}"

    def verify(self, token: str, sid: str) -> bool:
        got_sid, sep, sig = token.partition(".")
        return (sep == "." and bool(sid) and bool(got_sid) and bool(sig)
                and hmac.compare_digest(got_sid, sid)
                and hmac.compare_digest(sig, self._sig(sid)))


class _CsrfSessionMiddleware:
    """Mints the per-session cookie and the signed CSRF token the templates
    render into every form (``request.state.csrf_token``). GETs and POSTs
    alike: the cookie lands on the first response, so the very next form post
    already carries a valid session."""

    def __init__(self, app: ASGIApp, signer: _CsrfSigner) -> None:
        self.app = app
        self.signer = signer

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        sid = HTTPConnection(scope).cookies.get(_CSRF_COOKIE, "")
        fresh = not _SID_RE.fullmatch(sid)
        if fresh:
            sid = secrets.token_urlsafe(24)
        state = scope.setdefault("state", {})
        state["csrf_sid"] = sid
        state["csrf_token"] = self.signer.token(sid)
        if not fresh:
            await self.app(scope, receive, send)
            return

        async def send_with_cookie(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).append(
                    "Set-Cookie",
                    f"{_CSRF_COOKIE}={sid}; Path=/; HttpOnly; SameSite=Strict")
            await send(message)

        await self.app(scope, receive, send_with_cookie)


async def _csrf_guard(request: Request) -> None:
    """The gate on EVERY non-GET route (the route-inventory test holds later
    slices to it):

    1. Origin — or Referer when Origin is absent — must be the app's own
       origin. A page in the user's browser cannot present it, and missing
       both is refused too: only the app's own origin is trusted.
    2. The signed per-session CSRF token must be presented, in the form field
       every form carries or the header every HTMX request carries, and must
       be signed for THIS session's cookie.

    Nothing is written on refusal (no store row, no audit entry, no mailbox):
    the request dies before the handler runs.
    """
    own = str(request.base_url).rstrip("/")
    origin = request.headers.get("origin", "").strip()
    referer = request.headers.get("referer", "").strip()
    if origin:
        if origin != own:
            raise HTTPException(status_code=403, detail="cross-origin request refused")
    elif referer:
        if referer != own and not referer.startswith(own + "/"):
            raise HTTPException(status_code=403, detail="foreign referer refused")
    else:
        raise HTTPException(status_code=403,
                            detail="no Origin or Referer header - refusing the request")
    signer: _CsrfSigner = request.app.state.csrf_signer
    sid = request.cookies.get(_CSRF_COOKIE, "")
    token = request.headers.get(_CSRF_HEADER, "")
    if not token:
        form = await request.form()
        value = form.get(_CSRF_FIELD, "")
        token = value if isinstance(value, str) else ""
    if not sid or not token or not signer.verify(token, sid):
        raise HTTPException(status_code=403, detail="missing or unknown CSRF token")

# the bucket order the inbox reads in: what needs the user, first
_BUCKET_ORDER = ("needs_reply", "action", "waiting", "fyi", "newsletter", "promotion")


def _inbox_ctx(store: Store) -> dict[str, Any]:
    """The inbox screen's context (the real builder the route AND the test
    states hook render through)."""
    store.init_schema()
    threads = store.threads()
    groups: dict[str, list[Any]] = {}
    for t in threads:
        groups.setdefault(t.bucket or "unsorted", []).append(t)
    order = [b for b in _BUCKET_ORDER if b in groups]
    return {"copy": COPY, "groups": groups, "order": order,
            "empty": not threads,
            "counts": {b: len(v) for b, v in groups.items()}}


def _language_screen_fields(store: Store, thread_id: int) -> dict[str, str]:
    """The language state's SCREEN fields (PERSONALITY §4/§9): the human phrase
    from the copy file is visible; the refusal code and the measured detail
    live behind the disclosure, never in the default view."""
    msgs = store.thread_messages(thread_id)
    lang = sender_language(msgs)
    if lang in ("en", "und") or lang in enabled_languages():
        return {"language_notice_text": "", "language_detail": ""}
    name = language_name(lang)
    if is_configured_candidate(lang):
        text = tf("thread.language_unsupported", lang=name)
        detail = (f"Refusal code: UNSUPPORTED_LANGUAGE. "
                  f"{name} measured below the bar for replies.")
    else:
        text = tf("thread.language_disabled", lang=name)
        detail = f"{name} has not been measured for replies yet."
    return {"language_notice_text": text, "language_detail": detail}


def _draft_body(proposal: Any) -> str:
    """The stored draft is a full MIME message - multilingual bodies are
    base64-encoded parts, so the screen DECODES it (email.policy.default),
    never splits the raw bytes (S5/A17)."""
    import email
    from email import policy

    raw = proposal.payload.get("rfc822") or b""
    if isinstance(raw, bytes) and raw:
        try:
            parsed = email.message_from_bytes(raw, policy=policy.default)
            return str(parsed.get_content()).strip()
        except Exception:  # noqa: BLE001 - degrade to the raw text, visible
            _, _, body = raw.partition(b"\r\n\r\n")
            return body.decode("utf-8", "replace").strip()
    return ""


def _thread_ctx(store: Store, tid: int, imap_configured: bool) -> dict[str, Any]:
    """The thread screen's context (the real builder). LookupError when the
    thread does not exist."""
    store.init_schema()
    matches = [t for t in store.threads() if t.id == tid]
    if not matches:
        raise LookupError(f"no thread {tid}")
    t = matches[0]
    msgs = store.thread_messages(t.id)
    summary = store.output_for(t.id, "summary") or {}
    actions = store.output_for(t.id, "actions") or {}
    proposal = None
    for p in store.proposals():
        if p.kind == "save_draft" and p.thread_id == tid:
            proposal = p
    draft_out = store.output_row(t.id, "draft") or {}
    draft_refused = "injection_blocked_draft" in (draft_out.get("flag") or "")
    ctx: dict[str, Any] = {
        "copy": COPY, "t": t, "msgs": msgs,
        "summary": summary.get("summary", ""), "actions": actions.get("actions", []),
        "proposal": proposal, "draft_body": _draft_body(proposal) if proposal else "",
        "draft_refused": draft_refused, "imap": imap_configured,
    }
    if proposal is not None:
        # I152: the approve form carries the RENDERED payload digest, so the
        # approve POST can prove the click matched the screen (a payload that
        # changed between rendering and clicking is refused)
        from inboxpilot.approve.proposer import payload_digest

        ctx["proposal_digest"] = payload_digest(proposal.payload)
    ctx.update(_language_screen_fields(store, t.id))
    return ctx


def _briefing_ctx(db_path: pathlib.Path | str) -> dict[str, Any]:
    """The briefing screen's context (read-only: no proposal is created here,
    nothing executes — D4)."""
    from inboxpilot.briefing import briefing_data, briefing_text

    store = Store(pathlib.Path(db_path))
    data = briefing_data(db_path)
    # the SCREEN copy for the language state (the human phrase from the copy
    # file; the machine notice in the CLI/plain text is briefing_data's own)
    for section in ("needs_reply", "waiting", "deadlines"):
        for e in data.get(section, []):
            fields = _language_screen_fields(store, int(e["thread_id"]))
            e["language_notice_text"] = fields["language_notice_text"]
    open_drafts = int(data["counts"].get("open_proposals", 0))
    note = ""
    if open_drafts > 1:
        note = tf("briefing.open_drafts_note", count=str(open_drafts))
    return {"copy": COPY, "b": data, "plain": briefing_text(db_path),
            "copy_briefing_open_drafts": note, "imap": True}


def _approvals_ctx(store: Store, imap_configured: bool,
                   all_executed: bool = False) -> dict[str, Any]:
    """The approvals screen's context. ``all_executed`` is the test states
    hook's canned post-execution shape (the rows read back executed, in the
    real DOM shape — never a mutation of the store)."""
    store.init_schema()
    props = store.proposals()
    if all_executed:
        synthetic: list[Any] = []
        for p in props:
            row = type("Row", (), {"id": p.id, "kind": p.kind, "thread_id": p.thread_id,
                                   "preview": p.preview, "status": "executed",
                                   "imap_response": (p.imap_response
                                                     or "UID STORE 42 +FLAGS (\\newsletters): OK")})()
            synthetic.append(row)
        props = synthetic
    first_open_id = next((p.id for p in props if p.status == "proposed"), None)
    from inboxpilot.approve.proposer import payload_digest

    # I152: every proposed row's approve form carries its RENDERED payload
    # digest (the POST must prove the click matched the screen)
    digests = {int(p.id): payload_digest(p.payload) for p in props
               if p.status == "proposed" and getattr(p, "payload", None) is not None}
    return {"copy": COPY, "proposals": props, "imap": imap_configured,
            "first_open_id": first_open_id,
            "digests": digests,
            "open": [p for p in props if p.status == "proposed"]}


def _connect_ctx(store: Store, connect_result: str = "") -> dict[str, Any]:
    """The connect screen's context: the recorded non-secret settings (never
    the password — G3) when a mailbox is connected; the form otherwise. The
    server settings and the password home live behind disclosures (§8/§9).
    I150: ``connect=reentry`` is the visible refusal for a changed endpoint
    without password re-entry — the form renders with it, so the user can
    type the password for the new server right there."""
    store.init_schema()
    host = store.meta_get("imap_host") or ""
    connected = bool(host) and connect_result not in ("error", "reentry")
    user = store.meta_get("imap_user") or ""
    port = store.meta_get("imap_port") or "993"
    settings_line = f"{user}@{host}:{port}" if connected else ""
    return {"copy": COPY, "connected": connected,
            "settings_line": settings_line,
            "connect_error": connect_result == "error",
            "connect_reentry": connect_result == "reentry"}


def create_app(db_path: pathlib.Path | str, imap_configured: bool = True) -> FastAPI:
    app = FastAPI(title="inboxpilot", version=__version__)
    # I149: the token machinery (inner) + the Host pin (outer — a rebound or
    # foreign Host is refused before anything else runs). Added in this order,
    # TrustedHostMiddleware wraps the CSRF middleware (Starlette builds the
    # stack outermost-first from the head of user_middleware).
    signer = _CsrfSigner()
    app.state.csrf_signer = signer
    app.add_middleware(_CsrfSessionMiddleware, signer=signer)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=_ALLOWED_HOSTS)
    app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")
    templates = Jinja2Templates(directory=str(BASE / "templates"))
    server_state: dict[str, Any] = {"db_path": str(db_path),
                                    "imap_configured": imap_configured}

    def _store() -> Store:
        return Store(str(server_state["db_path"]))

    def _ui_state(request: Request, screen_id: str) -> HTMLResponse | None:
        """A23: the ``?ui-state=``/``?ui-theme=`` hook exists ONLY in test
        builds (INBOXPILOT_UI_STATES=1, read per request); production builds
        never read the parameters. An unknown state is an honest 404."""
        requested = request.query_params.get("ui-state", "")
        if not requested or os.environ.get(_UI_STATES_ENV) != "1":
            return None
        from inboxpilot import uistates  # the lazy, env-gated import

        theme = request.query_params.get("ui-theme", "")
        try:
            tpl, ctx = uistates.render(screen_id, requested,
                                       pathlib.Path(str(server_state["db_path"])))
        except (LookupError, ValueError):
            raise HTTPException(status_code=404,
                                detail=COPY["states"]["not_found"]["title"]) from None
        ctx["ui_state"] = requested
        ctx["ui_theme"] = theme
        return templates.TemplateResponse(request, tpl, ctx)

    @app.exception_handler(StarletteHTTPException)
    async def _not_found_screen(request: Request, exc: StarletteHTTPException
                                ) -> HTMLResponse:
        """The designed not-found state (PERSONALITY §6): a styled screen,
        never a raw code dump."""
        return templates.TemplateResponse(
            request, "not_found.html", {"copy": COPY},
            status_code=exc.status_code)

    @app.get("/healthz", response_class=HTMLResponse)
    def healthz() -> HTMLResponse:
        return HTMLResponse(f"inboxpilot {__version__} healthy (never sends)")

    @app.get("/", response_class=HTMLResponse)
    def inbox(request: Request) -> HTMLResponse:
        canned = _ui_state(request, "inbox")
        if canned is not None:
            return canned
        ctx = _inbox_ctx(_store())
        sync = request.query_params.get("sync", "")
        ctx["synced"] = sync == "ok"
        ctx["sync_quiet"] = sync == "quiet"
        ctx["sync_error"] = sync == "error"
        ctx["archived"] = request.query_params.get("archived", "") in ("newsletter", "promotion")
        ctx["imap"] = bool(server_state["imap_configured"])
        return templates.TemplateResponse(request, "inbox.html", ctx)

    @app.get("/thread/{tid}", response_class=HTMLResponse)
    def thread_view(request: Request, tid: int) -> HTMLResponse:
        """The thread screen is a VIEW (I149: GET never writes): opening it —
        or prefetching it, or walking it with a crawler — proposes nothing.
        The draft proposal is an explicit POST (``/thread/{tid}/draft``)."""
        canned = _ui_state(request, "thread")
        if canned is not None:
            return canned
        store = _store()
        try:
            ctx = _thread_ctx(store, tid, bool(server_state["imap_configured"]))
        except LookupError:
            raise HTTPException(status_code=404,
                                detail=COPY["states"]["not_found"]["title"]) from None
        return templates.TemplateResponse(request, "thread.html", ctx)

    @app.post("/thread/{tid}/draft", response_class=HTMLResponse,
              dependencies=[Depends(_csrf_guard)])
    def propose_draft(request: Request, tid: int) -> HTMLResponse:
        """Propose (or re-propose) the draft for a needs-reply thread through the
        measured default engine - a proposal only, never an effect."""
        from inboxpilot.approve.proposer import propose_drafts
        from inboxpilot.drafts.engine import draft_db

        draft_db(str(server_state["db_path"]), engine="default", thread_id=tid)
        propose_drafts(_store())
        ctx = _thread_ctx(_store(), tid, bool(server_state["imap_configured"]))
        return templates.TemplateResponse(request, "thread.html", ctx)

    @app.post("/thread/{tid}/draft/edit", response_class=HTMLResponse,
              dependencies=[Depends(_csrf_guard)])
    def draft_edit(request: Request, tid: int, text: str = Form(...)) -> HTMLResponse:
        from inboxpilot.approve.proposer import update_draft_text

        store = _store()
        for p in store.proposals():
            if p.kind == "save_draft" and p.thread_id == tid and p.status == "proposed":
                update_draft_text(store, p.id, text)
                break
        ctx = _thread_ctx(store, tid, bool(server_state["imap_configured"]))
        return templates.TemplateResponse(request, "thread.html", ctx)

    @app.post("/thread/{tid}/approve", response_class=HTMLResponse,
              dependencies=[Depends(_csrf_guard)])
    def approve_thread(request: Request, tid: int, digest: str = Form("")) -> HTMLResponse:
        """Step 1 of the split (I149): record the approval and render the
        CONFIRMATION — the exact effect and its payload digest. Nothing
        executes here (D4); the execute POST must carry the rendered digest.
        I152: the approve POST itself is bound to the screen the user saw —
        it must carry the RENDERED digest, matching the CURRENT payload (a
        payload mutated between rendering and clicking is refused with 403)."""
        from inboxpilot.approve.executor import approve as do_approve
        from inboxpilot.approve.proposer import payload_digest

        store = _store()
        target = None
        for p in store.proposals():
            if p.kind == "save_draft" and p.thread_id == tid:
                target = p  # any status; an executed one is refused below
        if target is None:
            raise HTTPException(status_code=404,
                                detail=COPY["states"]["not_found"]["title"])
        if target.status == "executed":
            ctx = _thread_ctx(store, tid, bool(server_state["imap_configured"]))
            ctx["result"] = {"id": target.id, "status": "refused",
                             "reason": "already executed - exactly once"}
            return templates.TemplateResponse(request, "thread.html", ctx)
        if not digest or digest != payload_digest(target.payload):
            raise HTTPException(
                status_code=403,
                detail="the approve request does not match the screen shown - refusing")
        do_approve(store, [target.id], rendered_digests={target.id: digest})
        ctx = _thread_ctx(store, tid, bool(server_state["imap_configured"]))
        row = store.proposal(target.id)
        if row is None:
            raise HTTPException(status_code=404,
                                detail=COPY["states"]["not_found"]["title"])
        ctx["confirm"] = payload_digest(row.payload)
        return templates.TemplateResponse(request, "thread.html", ctx)

    @app.post("/thread/{tid}/execute", response_class=HTMLResponse,
              dependencies=[Depends(_csrf_guard)])
    def thread_execute(request: Request, tid: int, digest: str = Form("")) -> HTMLResponse:
        """Step 2 of the split: execute ONLY what the confirmation showed —
        the posted digest must match the proposal's payload exactly (a stale
        or forged screen is refused with 403), and the executor's own gates
        still apply (approval-gated, tamper-checked, exactly once)."""
        from inboxpilot.approve.executor import execute
        from inboxpilot.approve.proposer import payload_digest
        from inboxpilot.credentials import resolve_mailbox
        from inboxpilot.imapconn import ImapConn

        store = _store()
        target = None
        for p in store.proposals():
            if p.kind == "save_draft" and p.thread_id == tid:
                target = p
        if target is None:
            raise HTTPException(status_code=404,
                                detail=COPY["states"]["not_found"]["title"])
        if digest != payload_digest(target.payload):
            raise HTTPException(
                status_code=403,
                detail="the execute request does not match the confirmation shown - refusing")
        # I154: the connection resolves through the ONE settings resolver -
        # the recorded `connect` state + the keyring-first, env-second
        # password (READ only: nothing here ever writes os.environ, the
        # I150 invariant); no mailbox still fails closed, visibly
        conn_factory: Any = (
            (lambda: ImapConn.from_settings(resolve_mailbox(store)))
            if server_state["imap_configured"]
            else (lambda: None))  # no mailbox: fail closed, visibly
        result = execute(store, target.id, imap_conn=conn_factory)
        ctx = _thread_ctx(store, tid, bool(server_state["imap_configured"]))
        ctx["result"] = result
        return templates.TemplateResponse(request, "thread.html", ctx)

    @app.get("/approvals", response_class=HTMLResponse)
    def approvals(request: Request) -> HTMLResponse:
        canned = _ui_state(request, "approvals")
        if canned is not None:
            return canned
        ctx = _approvals_ctx(_store(), bool(server_state["imap_configured"]))
        return templates.TemplateResponse(request, "approvals.html", ctx)

    @app.post("/approvals/{pid}/approve", response_class=HTMLResponse,
              dependencies=[Depends(_csrf_guard)])
    def approve_one(request: Request, pid: int, digest: str = Form("")) -> HTMLResponse:
        """Step 1 of the split on the queue row (I149): record the approval and
        render the row's CONFIRMATION — its exact preview and payload digest.
        Nothing executes here; the execute POST must carry the digest.
        I152: the approve POST itself must carry the RENDERED digest, matching
        the CURRENT payload (a stale or forged screen is refused with 403)."""
        from inboxpilot.approve.executor import approve as do_approve
        from inboxpilot.approve.proposer import payload_digest

        store = _store()
        p = store.proposal(pid)
        if p is None:
            raise HTTPException(status_code=404,
                                detail=COPY["states"]["not_found"]["title"])
        if not digest or digest != payload_digest(p.payload):
            raise HTTPException(
                status_code=403,
                detail="the approve request does not match the screen shown - refusing")
        do_approve(store, [pid], rendered_digests={pid: digest})
        ctx = _approvals_ctx(store, bool(server_state["imap_configured"]))
        row = store.proposal(pid)
        if row is not None and row.status != "executed":
            ctx["confirm_pid"] = pid
            ctx["confirm_digest"] = payload_digest(row.payload)
        return templates.TemplateResponse(request, "approvals.html", ctx)

    @app.post("/approvals/{pid}/execute", response_class=HTMLResponse,
              dependencies=[Depends(_csrf_guard)])
    def approvals_execute(request: Request, pid: int, digest: str = Form("")) -> HTMLResponse:
        """Step 2 of the split: execute ONLY what the row's confirmation showed
        (the posted digest must match; a stale or forged screen is 403), with
        the executor's own gates intact — approval-gated, exactly once."""
        from inboxpilot.approve.executor import execute
        from inboxpilot.approve.proposer import payload_digest
        from inboxpilot.credentials import resolve_mailbox
        from inboxpilot.imapconn import ImapConn

        store = _store()
        p = store.proposal(pid)
        if p is None:
            raise HTTPException(status_code=404,
                                detail=COPY["states"]["not_found"]["title"])
        if digest != payload_digest(p.payload):
            raise HTTPException(
                status_code=403,
                detail="the execute request does not match the confirmation shown - refusing")
        # I154: the same ONE settings resolver as the thread screen and the
        # CLI (the recorded `connect` state + the keyring-first password;
        # env READ only, never written - the I150 invariant)
        if server_state["imap_configured"]:
            conn_factory: Any = (lambda: ImapConn.from_settings(resolve_mailbox(store)))  # noqa: E731 - the resolver factory, like the thread screen's
        else:
            conn_factory = lambda: None  # noqa: E731 - no mailbox: fail closed, visibly
        execute(store, pid, imap_conn=conn_factory)
        ctx = _approvals_ctx(store, bool(server_state["imap_configured"]))
        return templates.TemplateResponse(request, "approvals.html", ctx)

    @app.get("/briefing", response_class=HTMLResponse)
    def briefing_view(request: Request) -> HTMLResponse:
        """The daily briefing (UC13/A18): read-only by construction (D4)."""
        canned = _ui_state(request, "briefing")
        if canned is not None:
            return canned
        ctx = _briefing_ctx(str(server_state["db_path"]))
        ctx["imap"] = bool(server_state["imap_configured"])
        return templates.TemplateResponse(request, "briefing.html", ctx)

    @app.get("/connect", response_class=HTMLResponse)
    def connect_view(request: Request) -> HTMLResponse:
        """The connect screen (§8): IMAP or Gmail, one choice at a time; the
        server settings and the password home behind disclosures (§9)."""
        canned = _ui_state(request, "connect")
        if canned is not None:
            return canned
        result = request.query_params.get("connect", "")
        ctx = _connect_ctx(_store(), connect_result=result)
        return templates.TemplateResponse(request, "connect.html", ctx)

    @app.post("/connect", response_class=RedirectResponse,
              dependencies=[Depends(_csrf_guard)])
    def connect_submit(host: str = Form(...), user: str = Form(...),
                       port: int = Form(993), ssl: str | None = Form(None),
                       password: str = Form(""), folders: str = Form("INBOX")
                       ) -> RedirectResponse:
        """Verify and record the mailbox through the product's own connect
        path (bounded retries, LIST check; the NON-secret settings persist in
        the store, the password only in the keyring/env — G3). Failures are
        the visible error state, never silent.

        I150 (issue #150, the local-web-security rule 5 — behind the I149
        gate): NO request value ever reaches ``os.environ`` or a module
        global. The submitted host/port/user are VALIDATED (hostname syntax,
        port range), the settings travel EXPLICITLY to the connect path, and
        the recorded settings stay in the store. A stored password is never
        sent to a different endpoint: when the host, port or user differs
        from the recorded settings the password must be typed in this form —
        the refusal for a changed endpoint without it is the visible
        re-entry state. TLS is the default (the form's checkbox); turning it
        off is a loopback-only choice (the fake test server's plaintext
        shape)."""
        from inboxpilot.credentials import MailboxCredentialsError, connect_mailbox, get_mailbox_password
        from inboxpilot.imapconn import MailboxUnreachable

        host = host.strip().lower()
        user = user.strip()
        if not _valid_imap_host(host) or not user or not 1 <= port <= 65535:
            return RedirectResponse("/connect?connect=error", status_code=303)
        use_ssl = bool(ssl)
        if not use_ssl and host not in _LOOPBACK_HOSTS:
            return RedirectResponse("/connect?connect=error", status_code=303)
        store = _store()
        store.init_schema()
        recorded_host = (store.meta_get("imap_host") or "").strip().lower()
        recorded_port = (store.meta_get("imap_port") or "").strip()
        recorded_user = (store.meta_get("imap_user") or "").strip()
        endpoint_changed = bool(recorded_host) and (
            (host, str(port), user) != (recorded_host, recorded_port, recorded_user))
        typed = password.strip()
        if endpoint_changed and not typed:
            # never reuse a stored password for a new endpoint: refuse visibly
            return RedirectResponse("/connect?connect=reentry", status_code=303)
        if not typed:
            try:
                typed = str(get_mailbox_password(user)).strip()
            except LookupError:
                return RedirectResponse("/connect?connect=error", status_code=303)
        settings = {"host": host, "port": port, "user": user, "password": typed,
                    "ssl": use_ssl,
                    # I151: the optional CA bundle for self-hosted servers is
                    # READ from the environment (never written - the I150 rule
                    # holds); it travels explicitly with the other settings and
                    # persists as a non-secret `connect` setting.
                    "ca_bundle": os.environ.get("INBOXPILOT_IMAP_CA_BUNDLE", "").strip(),
                    "drafts_folder": os.environ.get("INBOXPILOT_DRAFTS_FOLDER", "Drafts")}
        try:
            connect_mailbox(str(server_state["db_path"]),
                            store_password_in_keyring=True,
                            folders=folders or None, settings=settings, password=typed)
        except (MailboxCredentialsError, MailboxUnreachable, RuntimeError, ValueError):
            return RedirectResponse("/connect?connect=error", status_code=303)
        return RedirectResponse("/connect?connect=ok", status_code=303)

    @app.post("/sync", response_class=RedirectResponse,
              dependencies=[Depends(_csrf_guard)])
    def sync_now() -> RedirectResponse:
        """**Sync now** (the inbox's primary): one incremental pass through the
        product's own sync path (reads never mark seen; arrivals triage as
        they land). No connected mailbox fails closed and visibly."""
        from inboxpilot.imapconn import MailboxUnreachable
        from inboxpilot.sync import sync_from_settings

        store = _store()
        store.init_schema()
        try:
            report = sync_from_settings(store)
        except (MailboxUnreachable, RuntimeError, LookupError):
            return RedirectResponse("/?sync=error", status_code=303)
        new = sum(f.new for f in report.folders)
        return RedirectResponse("/?sync=quiet" if new == 0 else "/?sync=ok",
                               status_code=303)

    @app.post("/archive/{bucket}", response_class=RedirectResponse,
              dependencies=[Depends(_csrf_guard)])
    def archive_bucket(bucket: str) -> RedirectResponse:
        """The bulk confirm (§6): archive PROPOSALS for one bucket's threads —
        proposal-only, approval-gated (A16's machinery; nothing executes here)."""
        from inboxpilot.approve.proposer import propose_archive

        if bucket not in ("newsletter", "promotion"):
            raise HTTPException(status_code=404,
                                detail=COPY["states"]["not_found"]["title"])
        store = _store()
        store.init_schema()
        for row in [t for t in store.threads() if t.bucket == bucket]:
            propose_archive(store, row)
        return RedirectResponse(f"/?archived={bucket}", status_code=303)

    return app
