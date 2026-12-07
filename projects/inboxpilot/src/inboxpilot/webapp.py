"""The inboxpilot approval UI (A10): FastAPI + HTMX, plain kit screens (tokens
from docs/personality.json via static/tokens.css, every visible string from
static/copy.json). The S2 screens: the inbox (threads by bucket, needs-reply
first), a thread with the proposed draft (an editor, the EXACT IMAP preview,
approve - never a send affordance), and the approvals queue. Nothing touches
the mailbox until the user approves (the executor is the only code that does)."""
from __future__ import annotations

import json
import pathlib
from typing import Any

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from inboxpilot import __version__
from inboxpilot.langs import disabled_notice, enabled_languages, sender_language
from inboxpilot.store import Store

BASE = pathlib.Path(__file__).resolve().parent
COPY: dict[str, Any] = json.loads((BASE / "static" / "copy.json").read_text(encoding="utf-8"))


def create_app(db_path: pathlib.Path | str, imap_configured: bool = True) -> FastAPI:
    app = FastAPI(title="inboxpilot", version=__version__)
    app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")
    templates = Jinja2Templates(directory=str(BASE / "templates"))
    state: dict[str, Any] = {"db_path": str(db_path), "imap_configured": imap_configured}

    def _store() -> Store:
        return Store(str(state["db_path"]))

    @app.get("/healthz", response_class=HTMLResponse)
    def healthz() -> HTMLResponse:
        return HTMLResponse(f"inboxpilot {__version__} healthy (never sends)")

    @app.get("/", response_class=HTMLResponse)
    def inbox(request: Request) -> HTMLResponse:
        store = _store()
        store.init_schema()
        threads = store.threads()
        groups: dict[str, list[Any]] = {}
        for t in threads:
            groups.setdefault(t.bucket or "unsorted", []).append(t)
        order = [b for b in ("needs_reply", "action", "waiting", "fyi",
                            "newsletter", "promotion") if b in groups]
        empty = not threads
        return templates.TemplateResponse(request, "inbox.html", {
            "copy": COPY, "groups": groups, "order": order, "empty": empty,
            "counts": {b: len(v) for b, v in groups.items()}, "imap": state["imap_configured"]})

    def _thread_ctx(tid: int) -> dict[str, Any]:
        store = _store()
        store.init_schema()
        matches = [t for t in store.threads() if t.id == tid]
        if not matches:
            raise HTTPException(status_code=404, detail=COPY["states"]["not_found"]["title"])
        t = matches[0]
        msgs = store.thread_messages(t.id)
        summary = store.output_for(t.id, "summary") or {}
        actions = store.output_for(t.id, "actions") or {}
        proposal = None
        for p in store.proposals():
            if p.kind == "save_draft" and p.thread_id == tid:
                proposal = p
        draft_body = ""
        if proposal is not None:
            raw = proposal.payload.get("rfc822") or b""
            if isinstance(raw, bytes) and raw:
                # S5/A17: the stored draft is a full MIME message - multilingual
                # draft bodies are base64-encoded parts, so the screen must
                # DECODE the message (email.policy.default), not split the raw
                # bytes on the header/body separator (which shows the encoded
                # text for every non-ASCII draft). English drafts are unchanged.
                import email
                from email import policy

                try:
                    parsed = email.message_from_bytes(raw, policy=policy.default)
                    draft_body = str(parsed.get_content()).strip()
                except Exception:  # noqa: BLE001 - degrade to the raw text, visible
                    _, _, body = raw.partition(b"\r\n\r\n")
                    draft_body = body.decode("utf-8", "replace").strip()
        draft_out = store.output_row(t.id, "draft") or {}
        draft_refused = "injection_blocked_draft" in (draft_out.get("flag") or "")
        # S5/A17: the thread's language surfaces visibly - a below-bar or
        # unknown language carries the D5 notice (never a silent fallback)
        lang = sender_language(msgs)
        lang_unsupported = lang != "en" and lang not in enabled_languages()
        language_notice = disabled_notice(lang) if lang_unsupported else ""
        return {"t": t, "msgs": msgs, "summary": summary.get("summary", ""),
                "actions": actions.get("actions", []), "proposal": proposal,
                "draft_body": draft_body, "draft_refused": draft_refused,
                "language": lang, "language_unsupported": lang_unsupported,
                "language_notice": language_notice,
                "copy": COPY, "imap": state["imap_configured"]}

    @app.get("/thread/{tid}", response_class=HTMLResponse)
    def thread_view(request: Request, tid: int) -> HTMLResponse:
        """Opening a needs-reply thread proposes the draft automatically (a
        PROPOSAL through the measured default engine - never a mailbox effect)."""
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

                draft_db(str(state["db_path"]), engine="default", thread_id=tid)
                propose_drafts(store)
        ctx = _thread_ctx(tid)
        return templates.TemplateResponse(request, "thread.html", ctx)

    @app.post("/thread/{tid}/draft", response_class=HTMLResponse)
    def propose_draft(request: Request, tid: int) -> HTMLResponse:
        """Propose (or re-propose) the draft for a needs-reply thread through the
        measured default engine - a proposal only, never an effect."""
        from inboxpilot.approve.proposer import propose_drafts
        from inboxpilot.drafts.engine import draft_db

        draft_db(str(state["db_path"]), engine="default", thread_id=tid)
        propose_drafts(_store())
        ctx = _thread_ctx(tid)
        return templates.TemplateResponse(request, "thread.html", ctx)

    @app.post("/thread/{tid}/draft/edit", response_class=HTMLResponse)
    def draft_edit(request: Request, tid: int, text: str = Form(...)) -> HTMLResponse:
        from inboxpilot.approve.proposer import update_draft_text

        store = _store()
        for p in store.proposals():
            if p.kind == "save_draft" and p.thread_id == tid and p.status == "proposed":
                update_draft_text(store, p.id, text)
                break
        ctx = _thread_ctx(tid)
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
            raise HTTPException(status_code=404, detail=COPY["states"]["not_found"]["title"])
        if target.status == "executed":
            result = {"id": target.id, "status": "refused",
                      "reason": "already executed - exactly once"}
        else:
            if target.status == "proposed":
                do_approve(store, [target.id])
            conn_factory = (ImapConn.from_env if state["imap_configured"] else (lambda: None))
            result = execute(store, target.id, imap_conn=conn_factory)
        ctx = _thread_ctx(tid)
        ctx["result"] = result
        return templates.TemplateResponse(request, "thread.html", ctx)

    @app.get("/approvals", response_class=HTMLResponse)
    def approvals(request: Request) -> HTMLResponse:
        store = _store()
        store.init_schema()
        props = store.proposals()
        return templates.TemplateResponse(request, "approvals.html", {
            "copy": COPY, "proposals": props, "imap": state["imap_configured"],
            "open": [p for p in props if p.status == "proposed"]})

    @app.post("/approvals/{pid}/approve", response_class=HTMLResponse)
    def approve_one(request: Request, pid: int) -> HTMLResponse:
        from inboxpilot.approve.executor import approve as do_approve
        from inboxpilot.approve.executor import execute
        from inboxpilot.imapconn import ImapConn

        store = _store()
        p = store.proposal(pid)
        if p is None:
            raise HTTPException(status_code=404, detail=COPY["states"]["not_found"]["title"])
        if p.status == "proposed":
            do_approve(store, [pid])
        if state["imap_configured"]:
            conn_factory: Any = ImapConn.from_env
        else:
            conn_factory = lambda: None  # noqa: E731 - no mailbox: fail closed, visibly
        execute(store, pid, imap_conn=conn_factory)
        return approvals(request)

    @app.get("/briefing", response_class=HTMLResponse)
    def briefing_view(request: Request) -> HTMLResponse:
        """The daily briefing (UC13/A18): needs-reply, deadlines, waiting-on,
        every entry linked to its thread, Share copying the plain text.
        READ-ONLY by construction: no proposal is created here, nothing is
        drafted, nothing executes (D4 - open drafts only ever wait for
        approval)."""
        from inboxpilot.briefing import briefing_data, briefing_text

        store = _store()
        store.init_schema()
        data = briefing_data(str(state["db_path"]))
        plain = briefing_text(str(state["db_path"]))
        return templates.TemplateResponse(request, "briefing.html", {
            "copy": COPY, "b": data, "plain": plain, "imap": state["imap_configured"]})

    return app
