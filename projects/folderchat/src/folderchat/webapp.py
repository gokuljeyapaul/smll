"""The folderchat web UI (S1): FastAPI + HTMX over the S0 engine.

The shipped default answer mode is the measured one (passages — see
docs/evidence/S0); the SLM stays an explicit opt-in in the mode selector.

Security posture (D10, A21, A26):
  * default bind: localhost only (`folderchat serve`);
  * `--lan`: a fresh random token per serve session is required by EVERY request
    (the QR code in the terminal carries it; the entry URL sets a cookie);
  * the viewer serves only chunks that are in the index (no path parameters);
  * mutating requests need the app's own X-Folderchat header (cross-site forms
    cannot set it), on top of the token in --lan mode;
  * every rendered string is HTML-escaped; documents are content, never commands.
"""
from __future__ import annotations

import html
import pathlib
import queue
import re
import threading
import urllib.parse
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from folderchat import db
from folderchat.config import ConfigError, load_limits, load_manifest
from folderchat.share import render_share_text

STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"
_SPECIAL_TOKEN = re.compile(r"<\|[^<>|]*\|>")
# the one attribute value that carries JSON: built without escapes
_HXH = "hx-headers='" '{"X-Folderchat":"1"}' "'"


def _esc(s: Any) -> str:
    return html.escape(str(s), quote=True)


@dataclass(frozen=True)
class WebSettings:
    data_dir: pathlib.Path
    lan: bool = False
    token: str | None = None


# --------------------------------------------------------------------------
# HTML fragments (hand-rolled and escaped — no template engine, no inline JS)
# --------------------------------------------------------------------------
def _page(title: str, body: str) -> str:
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{_esc(title)} — folderchat</title>"
        '<link rel="stylesheet" href="/static/app.css">'
        '<script src="/static/vendor/htmx.min.js" defer></script>'
        '<script src="/static/app.js" defer></script>'
        "</head><body><div class=\"wrap\">"
        '<header class="site"><div class="brand">folderchat'
        "<small>ask your documents — answers quote the source</small></div>"
        '<nav><a href="/">Ask</a><a href="/sources">Sources</a></nav></header>'
        f"<main>{body}</main>"
        "<footer class=\"site\">folderchat runs entirely on this machine. The default answer "
        "mode is &ldquo;find passages&rdquo; — the measured winner (docs/evidence/S0); the local "
        "model is an opt-in.</footer></div></body></html>")


def _loc_anchor(p: dict[str, Any]) -> str:
    if p.get("page") is not None:
        return f", p. {p['page']}"
    if p.get("heading"):
        return f" — {p['heading']}"
    return ""


def _passage_card(n: int, p: dict[str, Any]) -> str:
    return (
        f'<article class="passage" data-n="{n}">'
        f'<a class="cite-link" href="/view/{p["chunk_id"]}">[{n}] '
        f'{_esc(p["file"])}{_esc(_loc_anchor(p))}</a>'
        f"<blockquote>{_esc(p['text'])}</blockquote></article>")


def _citation_li(c: dict[str, Any]) -> str:
    return (
        f'<li><a class="cite-link" href="/view/{c["chunk_id"]}">[{c["n"]}] '
        f'{_esc(c["file"])}{_esc(_loc_anchor(c))}</a> — &ldquo;{_esc(c["quote"])}&rdquo;</li>')


def _final_block(share: str, *, mode_note: str, citations_html: str = "",
                 extra_html: str = "") -> str:
    return (
        f'<div class="result-block">{extra_html}{citations_html}'
        f'<p class="mode-note">{_esc(mode_note)}</p>'
        f'<pre id="share-text" class="share-text">{_esc(share)}</pre>'
        '<div class="share-actions">'
        '<button id="share-btn" class="btn primary" type="button">Share / copy answer</button>'
        '<button id="os-share-btn" class="btn ghost" type="button" hidden>Share via device&hellip;</button>'
        "</div></div>")


def _sse(event: str, data: str) -> str:
    lines = data.split("\n")
    return f"event: {event}\n" + "".join(f"data: {line}\n" for line in lines) + "\n"


class _StreamError(Exception):
    """Retrieval failed inside a pumped stream (surfaced as a notice, never a dropped response)."""


def _retrieve_pumped(data_dir: pathlib.Path, question: str, k: int) -> Generator[
        str, None, list[dict[str, Any]]]:
    """Retrieve on a worker thread while yielding SSE heartbeats.

    The embedder's first load takes minutes under co-tenant load and the
    stream must not go silent meanwhile: a read-timeout client dies on the
    old silent-retrieval behaviour (measured 2026-11-28: a 30 s read-timeout
    client was killed by the silence). Returns the hits via StopIteration
    value — use `hits = yield from _retrieve_pumped(...)`.
    """
    out: queue.Queue[tuple[str, Any]] = queue.Queue()

    def work() -> None:
        from folderchat.retrieve import retrieve
        try:
            out.put(("hits", retrieve(question, k=k, mode="hybrid", data_dir=data_dir)))
        except Exception as e:  # noqa: BLE001 — surfaced as a visible notice
            out.put(("error", f"{type(e).__name__}: {e}"))

    threading.Thread(target=work, daemon=True).start()
    while True:
        try:
            kind, payload = out.get(timeout=0.5)
        except queue.Empty:
            yield ": keep-alive\n\n"  # SSE comment heartbeat
            continue
        if kind == "hits":
            hits: list[dict[str, Any]] = payload
            return hits
        raise _StreamError(str(payload))


# --------------------------------------------------------------------------
# engine + index helpers
# --------------------------------------------------------------------------
_ENGINES: dict[tuple[Any, ...], Any] = {}
_ASK_ACTIVE: set[tuple[Any, ...]] = set()  # engine keys with a live SLM generation (single-flight)


class _AskCancelled(Exception):
    """Raised inside on_token once the stream's client is gone — the engine's
    generation loop catches (its broad except) and returns, so the worker
    thread ends instead of burning CPU on an unread queue."""


def _engine(limits: Any) -> Any:
    from folderchat.answer import AnswerEngine
    from folderchat.config import resolve_model_path

    key = (limits.answer_timeout_s, limits.answer_max_tokens, limits.reserved_answer_tokens)
    eng = _ENGINES.get(key)
    if eng is None:
        manifest = load_manifest()
        entry = manifest["roles"].get("answer")
        if entry is None or entry.get("url") is None:
            return None
        eng = AnswerEngine(manifest, resolve_model_path(entry),
                           timeout_s=limits.answer_timeout_s, max_tokens=limits.answer_max_tokens,
                           reserved_answer_tokens=limits.reserved_answer_tokens)
        _ENGINES[key] = eng
    return eng


def _hits_enriched(data_dir: pathlib.Path, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add abs_path + source kind to each retrieved hit (for share links)."""
    if not hits:
        return hits
    conn = db.open_db(data_dir)
    try:
        marks = ",".join("?" * len(hits))
        rows = conn.execute(
            f"SELECT c.id, s.path, s.kind FROM chunks c JOIN files f ON c.file_id=f.id "
            f"JOIN sources s ON f.source_id=s.id WHERE c.id IN ({marks})",
            [h["chunk_id"] for h in hits]).fetchall()
        by_chunk = {int(r[0]): (r[1], r[2]) for r in rows}
    finally:
        conn.close()
    for h in hits:
        src_path, kind = by_chunk.get(h["chunk_id"], (None, None))
        h["abs_path"] = f"{src_path}/{h['file']}" if src_path else h["file"]
        h["source_kind"] = kind
    return hits


def _slm_citations(result: Any, included: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Map the engine's verified citations to their chunks (viewer links).

    The engine assigns source_id 1..N itself in assemble_prompt — over the
    passages we passed it, skipping any that do not fit the context budget —
    so OUR list is not indexed by source_id. Reading that field here
    (KeyError) killed every SLM stream after verification and before the done
    event (2026-11-28): the SSE response died mid-answer, the browser's
    EventSource auto-reconnected, and each retry re-ran a full generation —
    the observed endless token flood. The citation's quote is machine-verified
    to be a verbatim substring of its source chunk (A05), so match on that;
    fall back to the engine-resolved file/page/heading."""
    def _norm(s: Any) -> str:
        return re.sub(r"\s+", " ", str(s)).strip()

    out: list[dict[str, Any]] = []
    for c in result.citations:
        hit = None
        q = _norm(c.get("quote", ""))
        if q:
            for p in included:
                if q in _norm(p["text"]):
                    hit = p
                    break
        if hit is None:  # engine-resolved metadata fallback
            for p in included:
                if (p.get("file"), p.get("page"), p.get("heading")) == \
                        (c.get("file"), c.get("page"), c.get("heading")):
                    hit = p
                    break
        if hit is None:
            continue
        out.append({**c, "chunk_id": hit["chunk_id"], "abs_path": hit["abs_path"]})
    return out


# --------------------------------------------------------------------------
# the ask streams (sync generators: starlette pumps them in a worker thread)
# --------------------------------------------------------------------------
def _no_sources_block() -> str:
    return ("<div class=\"not-found\">No sources have been indexed yet. "
            "Run <code>folderchat add &lt;folder&gt;</code> or upload files from a phone.</div>")


def _stream_passages(data_dir: pathlib.Path, question: str, limits: Any) -> Iterator[str]:
    from folderchat.baseline import passages_answer

    yield _sse("status", "Searching your documents&hellip;")
    try:
        hits = yield from _retrieve_pumped(data_dir, question, limits.retrieve_top_k)
    except _StreamError as e:
        yield _sse("notice", f"Searching failed ({_esc(e)}) — no passages could be shown.")
        yield _sse("done", '<div class="not-found">The search failed — see the notice above.</div>')
        return
    if not hits:
        yield _sse("done", _no_sources_block())
        return
    hits = _hits_enriched(data_dir, hits)
    pa = passages_answer(question, hits)
    for s in pa["key_sentences"]:
        yield _sse("keysentence", f"<li>{_esc(s)}</li>")
    numbered = [{**p, "n": i, "quote": p["text"]} for i, p in enumerate(hits[:3], 1)]
    for p in numbered:
        yield _sse("passage", _passage_card(p["n"], p))
    answer_lines = ["Key passages:"]
    answer_lines += [f"- {s}" for s in pa["key_sentences"]]
    answer_lines.append("(passage mode: keyword search + best matching passages; no generated answer)")
    share = render_share_text(question, answer_lines, numbered)
    yield _sse("done", _final_block(share, mode_note=(
        "Passage mode (the measured default): keyword search + the best passages — "
        "no generated answer. The local model is an opt-in in the mode selector.")))


def _stream_passages_tail(question: str, hits: list[dict[str, Any]]) -> Iterator[str]:
    numbered = [{**p, "n": i, "quote": p["text"]} for i, p in enumerate(hits[:3], 1)]
    for p in numbered:
        yield _sse("passage", _passage_card(p["n"], p))
    answer_lines = ["Key passages:"]
    answer_lines += [f"- {p['text']}" for p in numbered]
    answer_lines.append("(passage mode: keyword search + best matching passages; no generated answer)")
    share = render_share_text(question, answer_lines, numbered)
    yield _sse("done", _final_block(share, mode_note=(
        "Passage mode (the measured default): keyword search + the best passages — "
        "no generated answer.")))


def _stream_slm(data_dir: pathlib.Path, question: str, limits: Any) -> Iterator[str]:
    yield _sse("status", "Searching your documents&hellip;")
    try:
        hits = yield from _retrieve_pumped(data_dir, question, limits.retrieve_top_k)
    except _StreamError as e:
        yield _sse("notice", f"Searching failed ({_esc(e)}) — no answer was generated.")
        yield _sse("done", '<div class="not-found">The search failed — see the notice above.</div>')
        return
    if not hits:
        yield _sse("done", _no_sources_block())
        return
    hits = _hits_enriched(data_dir, hits)
    included = hits[: limits.prompt_source_count]
    eng = _engine(limits)
    if eng is None:
        yield from _stream_passages(data_dir, question, limits)
        return
    yield _sse("status", "Consulting the local model — this can take a few minutes on CPU&hellip;")
    # Single-flight: llama-cpp is not thread-safe. Two concurrent generate()
    # calls on one Llama corrupt the context and degenerate into an endless
    # citation-repetition stream (observed 2026-11-28 under the reconnect
    # storm). One ask at a time; a second ask fails closed to passages with
    # a visible reason.
    key = (limits.answer_timeout_s, limits.answer_max_tokens, limits.reserved_answer_tokens)
    if key in _ASK_ACTIVE:
        yield _sse("notice", "Another SLM answer is already generating in this server — "
                             "showing passages instead (the local model answers one ask at a time).")
        yield from _stream_passages_tail(question, hits)
        return
    events: queue.Queue[tuple[str, Any]] = queue.Queue()
    cancel = threading.Event()

    def on_token(piece: str) -> None:
        if cancel.is_set():
            raise _AskCancelled()
        events.put(("token", piece))

    def worker() -> None:
        _ASK_ACTIVE.add(key)
        try:
            result = eng.ask(question, included, on_token=on_token)
            events.put(("result", result))
        except Exception as e:  # noqa: BLE001 — fail closed to passages, visible reason
            events.put(("error", f"{type(e).__name__}: {e}"))
        finally:
            _ASK_ACTIVE.discard(key)

    threading.Thread(target=worker, daemon=True).start()
    result: Any = None
    try:
        while True:
            try:
                kind, payload = events.get(timeout=0.5)
            except queue.Empty:
                yield ": keep-alive\n\n"  # SSE comment heartbeat (slow asks must not look dead)
                continue
            if kind == "token":
                shown = _SPECIAL_TOKEN.sub("", str(payload))
                if shown:
                    yield _sse("token", _esc(shown))
                continue
            if kind == "error":
                yield _sse("notice", f"The answer failed ({_esc(payload)}) — showing passages instead.")
                yield from _stream_passages_tail(question, hits)
                return
            result = payload
            break
    finally:
        cancel.set()  # the client is gone (GeneratorExit) — stop the generation
    try:
        yield from _render_slm_result(question, hits, included, result)
    except Exception as e:  # noqa: BLE001 — NEVER die mid-stream: a dropped response
        # makes the browser's EventSource reconnect and re-ask forever, and
        # every retry re-runs a full SLM generation (observed 2026-11-28).
        # Fail closed to passages with the visible reason instead.
        yield _sse("notice", f"Showing the answer failed ({_esc(f'{type(e).__name__}: {e}')}) "
                             "— showing passages instead.")
        yield from _stream_passages_tail(question, hits)
        return


def _render_slm_result(question: str, hits: list[dict[str, Any]],
                       included: list[dict[str, Any]], result: Any) -> Iterator[str]:
    """Yield the post-generation events (notices -> citations -> done)."""
    numbered = [{**p, "n": i, "quote": p["text"]} for i, p in enumerate(hits[:3], 1)]
    if result.not_found or not result.citations:
        if result.fallback_notice:
            yield _sse("notice", _esc(result.fallback_notice))
        elif result.notice:
            yield _sse("notice", _esc(result.notice))
        yield _sse("status", "Closest passages:")
        for p in numbered:
            yield _sse("passage", _passage_card(p["n"], p))
        answer_lines = ["Not found in your documents.", "", "Closest passages:"]
        answer_lines += [f"- {p['text']}" for p in numbered]
        if result.fallback_notice:
            answer_lines += ["", str(result.fallback_notice)]
        share = render_share_text(question, answer_lines, numbered)
        yield _sse("done", _final_block(share, mode_note=(
            "The model did not produce a verified answer — the closest passages are shown "
            "instead. No claim is displayed without a verified citation.")))
        return
    if result.notice:
        yield _sse("notice", _esc(result.notice))
    for c in result.unsupported_claims:
        yield _sse("notice", _esc(f"Unsupported claim removed: {c}"))
    citations = _slm_citations(result, included)
    citations_html = ('<ul class="citations-list">'
                      + "".join(_citation_li(c) for c in citations) + "</ul>")
    share = render_share_text(question, [result.answer_text], citations)
    yield _sse("done", _final_block(
        share,
        mode_note="Answered by the local model; every citation was machine-verified "
                  "against the indexed text (A05).",
        citations_html=citations_html,
        extra_html=f'<p class="answer-final">{_esc(result.answer_text)}</p>'))


# --------------------------------------------------------------------------
# sources + uploads fragments
# --------------------------------------------------------------------------
def _source_display(kind: str, path: str) -> str:
    return "Phone uploads" if kind == "uploads" else path


def _delete_form(target: str, confirm: str, label: str, area: str) -> str:
    return (f'<form hx-post="{target}" {_HXH} hx-target="#{area}" hx-swap="outerHTML" '
            f'hx-confirm="{_esc(confirm)}">'
            f'<button class="btn upload-delete" type="submit">{label}</button></form>')


def _sources_fragment(data_dir: pathlib.Path) -> str:
    conn = db.open_db(data_dir)
    try:
        rows = conn.execute(
            "SELECT id, kind, path, file_count, chunk_count FROM sources "
            "ORDER BY kind DESC, id").fetchall()
        parts = ['<section class="card" id="sources-area"><h2>Sources</h2>']
        if not rows:
            parts.append("<p>No sources yet. Run <code>folderchat add &lt;folder&gt;</code>.</p>")
        parts.append('<table class="sources"><tr><th>Source</th><th>Files</th>'
                     "<th>Chunks</th><th></th></tr>")
        for sid, kind, path, fcount, ccount in rows:
            name = _esc(_source_display(kind, path))
            action = ""
            if kind != "uploads":
                action = _delete_form(f"/sources/{sid}/remove",
                                      "Remove this folder from the index? Files on disk are kept.",
                                      "Remove folder", "sources-area")
            parts.append(f"<tr><td>{name}</td><td>{int(fcount)}</td><td>{int(ccount)}</td>"
                         f"<td>{action}</td></tr>")
        for sid, in conn.execute("SELECT id FROM sources WHERE kind='uploads'").fetchall():
            parts.append("<h3>Phone uploads</h3><ul>")
            for fid, rel, reason, ccount in conn.execute(
                    "SELECT id, relpath, skip_reason, "
                    "(SELECT COUNT(*) FROM chunks WHERE file_id=files.id) FROM files "
                    "WHERE source_id=? ORDER BY id DESC", (sid,)).fetchall():
                note = f" — {_esc(reason)}" if reason else ""
                parts.append(f'<li class="upload-file" data-file="{fid}">'
                             f"<span>{_esc(rel)} ({int(ccount)} chunks{note})</span>"
                             + _delete_form(f"/uploads/{fid}/delete",
                                            "Delete this upload and its indexed chunks?",
                                            "Delete", "sources-area") + "</li>")
            parts.append("</ul>")
        parts.append("</table></section>")
        return "".join(parts)
    finally:
        conn.close()


def _uploads_fragment(data_dir: pathlib.Path, flash: str = "", flash_kind: str = "ok") -> str:
    conn = db.open_db(data_dir)
    try:
        items = []
        for sid, in conn.execute("SELECT id FROM sources WHERE kind='uploads'").fetchall():
            for fid, rel, reason, ccount in conn.execute(
                    "SELECT id, relpath, skip_reason, "
                    "(SELECT COUNT(*) FROM chunks WHERE file_id=files.id) FROM files "
                    "WHERE source_id=? ORDER BY id DESC", (sid,)).fetchall():
                note = f" — {_esc(reason)}" if reason else ""
                items.append(f'<li class="upload-file" data-file="{fid}">'
                             f"<span>{_esc(rel)} ({int(ccount)} chunks{note})</span>"
                             + _delete_form(f"/uploads/{fid}/delete",
                                            "Delete this upload and its indexed chunks?",
                                            "Delete", "uploads-area") + "</li>")
        flash_html = (f'<div class="flash {flash_kind} upload-flash">{_esc(flash)}</div>'
                      if flash else "")
        return (
            '<section class="card" id="uploads-area"><h2>Phone uploads</h2>'
            f"{flash_html}"
            "<p>Supported: PDF, DOCX, Markdown, TXT, HTML — within the file-size limit.</p>"
            f'<form id="upload-form" hx-post="/upload" hx-encoding="multipart/form-data" '
            f'{_HXH} hx-target="#uploads-area" hx-swap="outerHTML">'
            '<input id="upload-input" type="file" name="file" '
            'accept=".pdf,.docx,.md,.markdown,.txt,.html,.htm" required>'
            '<button id="upload-btn" class="btn primary" type="submit">Upload</button>'
            "</form><ul>" + "".join(items) + "</ul></section>")
    finally:
        conn.close()


def _viewer_page(row: Any, siblings: list[Any]) -> str:
    _, text, page, heading, _, relpath, src_path, kind, _file_id = row
    meta = _esc(relpath)
    if page is not None:
        meta += f" — p. {int(page)}"
    elif heading:
        meta += f" — {_esc(heading)}"
    meta += f" &middot; source: {_esc(_source_display(kind, str(src_path)))}"
    cards = []
    for sib_id, sib_text, sib_page, sib_heading in siblings:
        cls = "chunk cited" if sib_id == row[0] else "chunk"
        ident = 'id="cited"' if sib_id == row[0] else ""
        anchor = f", p. {int(sib_page)}" if sib_page is not None else (
            f" — {_esc(sib_heading)}" if sib_heading else "")
        cards.append(f'<div class="{cls}" {ident}><a class="cite-link" href="/view/{sib_id}">'
                     f"[{_esc(relpath)}{_esc(anchor)}]</a>{_esc(sib_text)}</div>")
    body = (f'<p class="viewer-meta">{meta}</p>'
            '<p><a class="btn" href="/">Back to the answer</a></p>'
            + "".join(cards)
            + "<p class=\"viewer-meta\">Local path: <code class=\"path\">"
            + _esc(f"{src_path}/{relpath}") + "</code></p>")
    return _page("Source", body)


# --------------------------------------------------------------------------
# the app
# --------------------------------------------------------------------------
def create_app(settings: WebSettings) -> FastAPI:
    app = FastAPI(title="folderchat", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.middleware("http")
    async def _guard(request: Request, call_next: Callable[[Request], Any]) -> Any:
        if settings.lan:
            tok = request.query_params.get("token") or request.cookies.get("fc_lan")
            if tok != settings.token:
                return HTMLResponse(_page("Access refused", (
                    "<div class=\"not-found\"><h2>Token required</h2>"
                    "<p>This folderchat server is in phone-access (--lan) mode: every request "
                    "needs the one-time token shown by <code>folderchat serve --lan</code> "
                    "(scan the QR code on that machine).</p></div>")), status_code=403)
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if request.headers.get("X-Folderchat") != "1":
                return HTMLResponse(_page("Refused", (
                    "<div class=\"not-found\">Cross-site request refused. Mutating requests "
                    "must come from the folderchat UI itself.</div>")), status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'")
        if settings.lan and request.query_params.get("token") == settings.token \
                and "fc_lan" not in request.cookies:
            assert settings.token is not None
            response.set_cookie("fc_lan", settings.token, httponly=True, samesite="lax")
        return response

    def _ask_page_body() -> str:
        return (
            '<form id="ask-form" hx-get="/ask" hx-target="#answer-area" hx-swap="innerHTML">'
            '<textarea id="question" name="q" maxlength="1000" required '
            'aria-label="Your question" '
            'placeholder="Ask your documents — e.g. What is the travel reimbursement limit?">'
            "</textarea>"
            '<div class="row"><label for="mode">Mode</label>'
            '<select id="mode" name="mode">'
            '<option value="auto" selected>auto (measured default: passages)</option>'
            '<option value="passages">passages — keyword + best passages</option>'
            '<option value="slm">slm — the local model (slow, opt-in)</option>'
            "</select>"
            '<button id="ask-btn" class="btn primary" type="submit">Ask</button></div>'
            '<p class="mode-note">The measured default answer mode is &ldquo;find passages&rdquo; '
            "(docs/evidence/S0: the citation-native SLM did not beat the keyword baseline, so "
            "it ships as an explicit opt-in). The streamed SLM answer is citation-verified.</p>"
            "</form>"
            '<div id="answer-area" aria-live="polite"></div>'
            + _uploads_fragment(settings.data_dir))

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse(_page("Ask", _ask_page_body()))

    @app.get("/healthz")
    def healthz() -> PlainTextResponse:
        return PlainTextResponse("ok")

    @app.get("/sources", response_class=HTMLResponse)
    def sources() -> HTMLResponse:
        return HTMLResponse(_page("Sources", _sources_fragment(settings.data_dir)))

    @app.post("/sources/{sid}/remove", response_class=HTMLResponse)
    def remove_source(sid: int) -> HTMLResponse:
        conn = db.open_db(settings.data_dir)
        try:
            row = conn.execute("SELECT path, kind FROM sources WHERE id=?", (sid,)).fetchone()
            if row is not None and row[1] != "uploads":
                db.delete_source(conn, str(row[0]))
        finally:
            conn.close()
        return HTMLResponse(_sources_fragment(settings.data_dir))

    @app.get("/ask", response_class=HTMLResponse)
    def ask(q: str = "", mode: str = "auto") -> HTMLResponse:
        try:
            limits = load_limits()
        except ConfigError as e:
            return HTMLResponse(
                f'<div class="flash error">configuration refused: {_esc(e)}</div>', status_code=500)
        if len(q) > limits.max_question_chars:
            return HTMLResponse(
                '<div class="flash error">Question too long: '
                f"{len(q)} > {limits.max_question_chars} characters. Ask something shorter.</div>")
        if mode not in ("auto", "slm", "passages"):
            mode = "auto"
        if mode == "auto":
            mode = str(load_manifest().get("default_mode", "slm"))
        connect = f"/ask/stream?q={urllib.parse.quote(q)}&mode={mode}"
        return HTMLResponse(
            '<div hx-ext="sse" sse-connect="' + _esc(connect) + '">'
            '<p id="status" class="status" sse-swap="status">Asking&hellip;</p>'
            '<div id="answer-tokens" class="answer-tokens" sse-swap="token" '
            'hx-swap="beforeend"></div>'
            '<ul id="key-sentences" class="key-sentences" sse-swap="keysentence" '
            'hx-swap="beforeend"></ul>'
            '<div id="passages" sse-swap="passage" hx-swap="beforeend"></div>'
            '<p id="notice" class="notice" sse-swap="notice" hx-swap="innerHTML"></p>'
            '<div id="final" sse-swap="done" hx-swap="innerHTML"></div>'
            "</div>")

    @app.get("/ask/stream")
    def ask_stream(q: str, mode: str = "passages") -> Response:
        try:
            limits = load_limits()
        except ConfigError as e:
            return PlainTextResponse(f"configuration refused: {e}", status_code=500)
        if len(q) > limits.max_question_chars:
            return PlainTextResponse(
                f"Question too long: {len(q)} > {limits.max_question_chars} characters.",
                status_code=422)
        gen: Iterator[str]
        if mode == "slm":
            gen = _stream_slm(settings.data_dir, q, limits)
        else:
            gen = _stream_passages(settings.data_dir, q, limits)
        return StreamingResponse(gen, media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/view/{chunk_id}", response_class=HTMLResponse)
    def view(chunk_id: int) -> HTMLResponse:
        conn = db.open_db(settings.data_dir)
        try:
            row = conn.execute(
                "SELECT c.id, c.text, c.page, c.heading, c.ord, f.relpath, s.path, s.kind, "
                "c.file_id FROM chunks c JOIN files f ON c.file_id=f.id "
                "JOIN sources s ON f.source_id=s.id WHERE c.id=?", (chunk_id,)).fetchone()
            if row is None:
                return HTMLResponse(_page("Not found", (
                    "<div class=\"not-found\"><h2>Not in the index</h2>"
                    "<p>This source is not in the index (it may have been removed or deleted). "
                    "The viewer only serves indexed sources.</p></div>")), status_code=404)
            file_id = int(row[8])
            if row[2] is not None:
                sibs = conn.execute(
                    "SELECT id, text, page, heading FROM chunks WHERE file_id=? AND page=? "
                    "ORDER BY ord", (file_id, row[2])).fetchall()
            else:
                sibs = conn.execute(
                    "SELECT id, text, page, heading FROM chunks WHERE file_id=? "
                    "AND ord BETWEEN ? AND ? ORDER BY ord",
                    (file_id, int(row[4]) - 1, int(row[4]) + 1)).fetchall()
        finally:
            conn.close()
        return HTMLResponse(_viewer_page(row, sibs))

    @app.post("/upload", response_class=HTMLResponse)
    def upload(file: Annotated[UploadFile, File()]) -> HTMLResponse:
        """Phone upload (UC13, D11, A22). Sync def: starlette runs it in the
        worker threadpool, so the embedding pass never blocks the event loop."""
        from folderchat.indexer import ensure_source, index_file
        from folderchat.ingest import SUPPORTED_EXTENSIONS

        try:
            limits = load_limits()
        except ConfigError as e:
            return HTMLResponse(_uploads_fragment(
                settings.data_dir, flash=f"configuration refused: {e}", flash_kind="error"))
        name = pathlib.PurePosixPath(file.filename or "upload").name
        raw = file.file.read()
        ext = pathlib.PurePosixPath(name).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            return HTMLResponse(_uploads_fragment(
                settings.data_dir,
                flash=f"Refused {name}: unsupported format: {ext or '(no extension)'} "
                      "(supported: PDF, DOCX, Markdown, TXT, HTML)",
                flash_kind="error"))
        if len(raw) > limits.max_file_bytes:
            return HTMLResponse(_uploads_fragment(
                settings.data_dir,
                flash=f"Refused {name}: too large: {len(raw) / (1024 * 1024):.1f} MB "
                      f"> {limits.max_file_mb} MB",
                flash_kind="error"))
        uploads_dir = settings.data_dir / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        target = uploads_dir / name
        i = 2
        while target.exists():
            stem = pathlib.PurePosixPath(name).stem
            target = uploads_dir / f"{stem} ({i}){ext}"
            i += 1
        try:
            from folderchat.embedder import load_embedder

            embedder = load_embedder()
            conn = db.open_db(settings.data_dir, dim=embedder.dim)
            try:
                sid = ensure_source(conn, "uploads", str(uploads_dir))
                target.write_bytes(raw)
                res = index_file(conn, embedder, sid, uploads_dir, target.name, limits)
                conn.commit()
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — a refused upload is a visible flash, never a crash
            target.unlink(missing_ok=True)
            return HTMLResponse(_uploads_fragment(
                settings.data_dir, flash=f"Refused {name}: {e}", flash_kind="error"))
        if res["status"] != "indexed":
            target.unlink(missing_ok=True)
            return HTMLResponse(_uploads_fragment(
                settings.data_dir, flash=f"Refused {name}: {res['reason']}", flash_kind="error"))
        return HTMLResponse(_uploads_fragment(
            settings.data_dir,
            flash=f"Added {target.name} — indexed ({res['chunks']} chunks) under Phone uploads"))

    @app.post("/uploads/{fid}/delete", response_class=HTMLResponse)
    def delete_upload(fid: int) -> HTMLResponse:
        conn = db.open_db(settings.data_dir)
        try:
            row = conn.execute(
                "SELECT f.relpath, s.kind FROM files f JOIN sources s ON f.source_id=s.id "
                "WHERE f.id=?", (fid,)).fetchone()
            if row is None or row[1] != "uploads":
                return HTMLResponse(_uploads_fragment(
                    settings.data_dir, flash="No such upload.", flash_kind="error"))
            db.delete_file(conn, fid)
            (settings.data_dir / "uploads" / str(row[0])).unlink(missing_ok=True)
        finally:
            conn.close()
        return HTMLResponse(_uploads_fragment(settings.data_dir))

    return app
