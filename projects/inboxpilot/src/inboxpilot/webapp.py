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

The ``?ui-state=`` / ``?ui-theme=`` hook exists ONLY in test builds
(``INBOXPILOT_UI_STATES=1``, read per request, the import lazy);
tests/unit/test_personality_static.py asserts both the behaviour and the
source shape (A23: the hook is absent from the production build).
"""
from __future__ import annotations

import os
import pathlib
from typing import Any

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from inboxpilot import __version__
from inboxpilot.langs import enabled_languages, is_configured_candidate, language_name, sender_language
from inboxpilot.store import Store
from inboxpilot.uicopy import COPY, tf

BASE = pathlib.Path(__file__).resolve().parent
_UI_STATES_ENV = "INBOXPILOT_UI_STATES"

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
    return {"copy": COPY, "proposals": props, "imap": imap_configured,
            "first_open_id": first_open_id,
            "open": [p for p in props if p.status == "proposed"]}


def _connect_ctx(store: Store, connect_result: str = "") -> dict[str, Any]:
    """The connect screen's context: the recorded non-secret settings (never
    the password — G3) when a mailbox is connected; the form otherwise. The
    server settings and the password home live behind disclosures (§8/§9)."""
    store.init_schema()
    host = store.meta_get("imap_host") or ""
    connected = bool(host) and connect_result != "error"
    user = store.meta_get("imap_user") or ""
    port = store.meta_get("imap_port") or "993"
    settings_line = f"{user}@{host}:{port}" if connected else ""
    return {"copy": COPY, "connected": connected,
            "settings_line": settings_line,
            "connect_error": connect_result == "error"}


def create_app(db_path: pathlib.Path | str, imap_configured: bool = True) -> FastAPI:
    app = FastAPI(title="inboxpilot", version=__version__)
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
        """Opening a needs-reply thread proposes the draft automatically (a
        PROPOSAL through the measured default engine - never a mailbox effect)."""
        canned = _ui_state(request, "thread")
        if canned is not None:
            return canned
        store = _store()
        store.init_schema()
        matches = [t for t in store.threads() if t.id == tid]
        if matches and matches[0].bucket == "needs_reply":
            has_open = any(p.kind == "save_draft" and p.thread_id == tid
                          and p.status in ("proposed", "approved", "executed")
                          for p in store.proposals())
            if not has_open:
                from inboxpilot.approve.proposer import propose_drafts
                from inboxpilot.drafts.engine import draft_db

                draft_db(str(server_state["db_path"]), engine="default", thread_id=tid)
                propose_drafts(store)
        try:
            ctx = _thread_ctx(store, tid, bool(server_state["imap_configured"]))
        except LookupError:
            raise HTTPException(status_code=404,
                                detail=COPY["states"]["not_found"]["title"]) from None
        return templates.TemplateResponse(request, "thread.html", ctx)

    @app.post("/thread/{tid}/draft", response_class=HTMLResponse)
    def propose_draft(request: Request, tid: int) -> HTMLResponse:
        """Propose (or re-propose) the draft for a needs-reply thread through the
        measured default engine - a proposal only, never an effect."""
        from inboxpilot.approve.proposer import propose_drafts
        from inboxpilot.drafts.engine import draft_db

        draft_db(str(server_state["db_path"]), engine="default", thread_id=tid)
        propose_drafts(_store())
        ctx = _thread_ctx(_store(), tid, bool(server_state["imap_configured"]))
        return templates.TemplateResponse(request, "thread.html", ctx)

    @app.post("/thread/{tid}/draft/edit", response_class=HTMLResponse)
    def draft_edit(request: Request, tid: int, text: str = Form(...)) -> HTMLResponse:
        from inboxpilot.approve.proposer import update_draft_text

        store = _store()
        for p in store.proposals():
            if p.kind == "save_draft" and p.thread_id == tid and p.status == "proposed":
                update_draft_text(store, p.id, text)
                break
        ctx = _thread_ctx(store, tid, bool(server_state["imap_configured"]))
        return templates.TemplateResponse(request, "thread.html", ctx)

    @app.post("/thread/{tid}/approve", response_class=HTMLResponse)
    def approve_thread(request: Request, tid: int) -> HTMLResponse:
        from inboxpilot.approve.executor import approve as do_approve
        from inboxpilot.approve.executor import execute
        from inboxpilot.imapconn import ImapConn

        store = _store()
        target = None
        for p in store.proposals():
            if p.kind == "save_draft" and p.thread_id == tid:
                target = p  # any status; an executed one is refused below
        if target is None:
            raise HTTPException(status_code=404,
                                detail=COPY["states"]["not_found"]["title"])
        if target.status == "executed":
            result = {"id": target.id, "status": "refused",
                      "reason": "already executed - exactly once"}
        else:
            if target.status == "proposed":
                do_approve(store, [target.id])
            conn_factory = (ImapConn.from_env if server_state["imap_configured"]
                            else (lambda: None))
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

    @app.post("/approvals/{pid}/approve", response_class=HTMLResponse)
    def approve_one(request: Request, pid: int) -> HTMLResponse:
        from inboxpilot.approve.executor import approve as do_approve
        from inboxpilot.approve.executor import execute
        from inboxpilot.imapconn import ImapConn

        store = _store()
        p = store.proposal(pid)
        if p is None:
            raise HTTPException(status_code=404,
                                detail=COPY["states"]["not_found"]["title"])
        if p.status == "proposed":
            do_approve(store, [pid])
        if server_state["imap_configured"]:
            conn_factory: Any = ImapConn.from_env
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

    @app.post("/connect", response_class=RedirectResponse)
    def connect_submit(host: str = Form(...), user: str = Form(...),
                       port: int = Form(993), ssl: str | None = Form(None),
                       folders: str = Form("INBOX")) -> RedirectResponse:
        """Verify and record the mailbox through the product's own connect
        path (bounded retries, LIST check; the NON-secret settings persist in
        the store, the password only in the keyring/env — G3). Failures are
        the visible error state, never silent."""
        from inboxpilot.credentials import MailboxCredentialsError, connect_mailbox
        from inboxpilot.imapconn import MailboxUnreachable

        os.environ["INBOXPILOT_IMAP_HOST"] = host
        os.environ["INBOXPILOT_IMAP_PORT"] = str(port)
        os.environ["INBOXPILOT_IMAP_USER"] = user
        os.environ["INBOXPILOT_IMAP_SSL"] = "1" if ssl else "0"
        try:
            connect_mailbox(str(server_state["db_path"]),
                             store_password_in_keyring=True,
                             folders=folders or None)
        except (MailboxCredentialsError, MailboxUnreachable, RuntimeError, ValueError):
            return RedirectResponse("/connect?connect=error", status_code=303)
        return RedirectResponse("/connect?connect=ok", status_code=303)

    @app.post("/sync", response_class=RedirectResponse)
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

    @app.post("/archive/{bucket}", response_class=RedirectResponse)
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
