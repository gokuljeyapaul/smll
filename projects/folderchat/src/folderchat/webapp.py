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
import secrets
import threading
import urllib.parse
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from folderchat import db
from folderchat.config import ConfigError, load_limits, load_manifest
from folderchat.conversation import Conversation, ConversationStore, Turn, resolve_followup
from folderchat.share import render_share_text

STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"
_SPECIAL_TOKEN = re.compile(r"<\|[^<>|]*\|>")
# the one attribute value that carries JSON: built without escapes
_HXH = "hx-headers='" '{"X-Folderchat":"1"}' "'"

# R2-ui (issue #111): the refusal pages (the --lan token gate and the
# cross-site mutation refusal) render on a server that refuses EVERY
# unauthenticated request — including their own stylesheet. This compact
# inline style (allowed by the CSP; zero remote) keeps those error states
# designed even under the closed gate, in both color schemes.
_REFUSAL_STYLE = (
    "<style>"
    ":root{color-scheme:light dark}"
    "body{font:16px/1.6 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;margin:0;"
    "padding:16px;background:#f7f6f2;color:#1d232b}"
    ".wrap{max-width:740px;margin:0 auto}"
    ".not-found{background:#fdf5e6;border:1px solid #ecdcbe;border-radius:16px;"
    "padding:20px 24px;margin:24px 0}"
    "h2{font-size:1.125rem;margin:0 0 12px}"
    "p{margin:0 0 12px;line-height:1.6}"
    "code{font-family:ui-monospace,Menlo,monospace;background:#ece9e1;"
    "padding:1px 6px;border-radius:6px}"
    "@media (prefers-color-scheme:dark){"
    "body{background:#14161b;color:#e9e7e2}"
    ".not-found{background:#2a2115;border-color:#4a3b21}"
    "code{background:#2c313b;color:#e9e7e2}}"
    "</style>")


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
def _page(title: str, body: str, head_extra: str = "") -> str:
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<meta name=\"color-scheme\" content=\"light dark\">"
        "<meta name=\"theme-color\" media=\"(prefers-color-scheme: light)\" content=\"#f7f6f2\">"
        "<meta name=\"theme-color\" media=\"(prefers-color-scheme: dark)\" content=\"#14161b\">"
        f"<title>{_esc(title)} — folderchat</title>"
        '<link rel="stylesheet" href="/static/app.css">'
        '<script src="/static/vendor/htmx.min.js" defer></script>'
        '<script src="/static/app.js" defer></script>'
        f"{head_extra}"
        "</head><body>"
        # R2-ui (issue #111): the keyboard path — a skip link is the first
        # focusable element, and main is its target; the theme toggle is a
        # real button with an accessible name (the icons are decorative).
        '<a class="skip-link" href="#main">Skip to content</a>'
        '<div class="wrap">'
        '<header class="site"><div class="brand">folderchat'
        "<small>ask your documents — answers quote the source</small></div>"
        '<div class="header-actions"><nav><a href="/">Ask</a>'
        '<a href="/sources">Sources</a></nav>'
        '<button id="theme-toggle" class="btn ghost" type="button" aria-pressed="false" '
        'aria-label="Switch to dark theme">'
        '<svg class="icon-sun" aria-hidden="true" focusable="false" viewBox="0 0 24 24" '
        'width="16" height="16"><circle cx="12" cy="12" r="5" fill="currentColor"/>'
        '<path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1'
        'M19.1 4.9 17 7M7 17l-2.1 2.1" stroke="currentColor" stroke-width="1.6" '
        'stroke-linecap="round" fill="none"/></svg>'
        '<svg class="icon-moon" aria-hidden="true" focusable="false" viewBox="0 0 24 24" '
        'width="16" height="16"><path d="M20.4 14.6A8.2 8.2 0 0 1 9.4 3.6 8.2 8.2 0 1 0 '
        '20.4 14.6z" fill="currentColor"/></svg>'
        "</button></div></header>"
        f'<main id="main" tabindex="-1">{body}</main>'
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


# --------------------------------------------------------------------------
# conversation mode (R2, issue #110): the chat-style thread over the ask flow
# --------------------------------------------------------------------------
def _turn_article(cid: str, q: str, resolution: Any, connect_url: str) -> str:
    """One ask = one thread turn: the user's message bubble (with the resolved
    standalone reading when the follow-up was rewritten), then the assistant
    bubble with the same SSE machinery as ever (streaming + citations stay)."""
    interp = ""
    if resolution.resolved != resolution.original:
        interp = ('<p class="interpreted">Interpreted as: '
                  f'&ldquo;{_esc(resolution.resolved)}&rdquo; '
                  '<span class="mode-note">(using the conversation so far)</span></p>')
    return (
        f'<article class="turn" data-new-cid="{_esc(cid)}">'
        f'<div class="msg user"><p>{_esc(q)}</p>{interp}</div>'
        '<div class="msg assistant">'
        # the sse-connect attribute is a URL built from urlencoded parts and
        # structural & separators — the ONE attribute built without escapes
        # (like _HXH): HTML-escaping it turns & into &amp; and the cid/nonce
        # query params never reach the stream, so no turn would be remembered
        '<div hx-ext="sse" sse-connect="' + connect_url + '">'
        '<p id="status" class="status" sse-swap="status">Asking&hellip;</p>'
        '<div id="answer-tokens" class="answer-tokens" sse-swap="token" '
        'hx-swap="beforeend"></div>'
        '<ul id="key-sentences" class="key-sentences" sse-swap="keysentence" '
        'hx-swap="beforeend"></ul>'
        '<div id="passages" sse-swap="passage" hx-swap="beforeend"></div>'
        '<p id="notice" class="notice" sse-swap="notice" hx-swap="innerHTML"></p>'
        '<div id="final" sse-swap="done" hx-swap="innerHTML"></div>'
        "</div></div></article>")


def _restored_thread(conv: Conversation) -> str:
    """The thread re-rendered from the transient spool (refresh/crash recovery
    only): complete user+assistant pairs as turns; a question whose answer
    never completed says so honestly (nothing is silently dropped)."""
    parts: list[str] = []
    pending_user: Turn | None = None
    for turn in conv.turns:
        if turn.role == "user":
            if pending_user is not None:
                parts.append(_restored_turn_html(pending_user, None))
            pending_user = turn
        else:
            parts.append(_restored_turn_html(pending_user, turn))
            pending_user = None
    if pending_user is not None:
        parts.append(_restored_turn_html(pending_user, None))
    return "".join(parts)


def _restored_turn_html(user_turn: Turn | None, assistant_turn: Turn | None) -> str:
    user_html = ""
    if user_turn is not None:
        interp = ""
        if user_turn.resolved and user_turn.resolved != user_turn.text:
            interp = ('<p class="interpreted">Interpreted as: '
                      f'&ldquo;{_esc(user_turn.resolved)}&rdquo;</p>')
        user_html = (f'<article class="turn restored"><div class="msg user">'
                     f'<p>{_esc(user_turn.text)}</p>{interp}</div>')
    if assistant_turn is None:
        return (user_html + '<div class="msg assistant muted">'
                '<p class="mode-note">(the answer was not completed — nothing was kept)</p>'
                "</div></article>")
    cites = "".join(
        f'<li><a class="cite-link" href="/view/{c.get("chunk_id")}">[{c.get("n")}] '
        f'{_esc(str(c.get("file", "")))}{_esc(_loc_anchor(c))}</a> — '
        f'&ldquo;{_esc(str(c.get("quote", "")))}&rdquo;</li>'
        for c in assistant_turn.citations)
    citations_html = f'<ul class="citations-list">{cites}</ul>' if cites else ""
    return (user_html + '<div class="msg assistant"><div class="result-block">'
            f"{citations_html}"
            f'<pre class="share-text">{_esc(assistant_turn.text)}</pre></div>'
            "</div></article>")


def _conv_root_html(flash: str = "", restored: str = "") -> str:
    """The conversation area: the ask form (into the #answer-area thread), the
    End-conversation action, the transience note, the designed empty state
    (only while the thread is empty), and the restored turns."""
    # R2-ui (issue #111): the designed empty state — a sibling of the thread
    # (never a child: #answer-area's children ARE the turns), retired the
    # moment the first turn lands (app.js) and omitted server-side whenever a
    # thread restores with turns.
    empty = "" if restored else (
        '<div class="empty-state" id="thread-empty">'
        '<div class="empty-glyph" aria-hidden="true"></div>'
        "<h2>Ask anything about your documents</h2>"
        "<p>Every answer quotes the exact passage it came from, with a link to "
        "its source. Follow-ups like &ldquo;and what about the 2024 one?&rdquo; "
        "are understood in the conversation&rsquo;s context.</p></div>")
    return (
        '<section id="conv-root" data-new-cid="">'
        + (f'<div class="flash ok" role="status">{_esc(flash)}</div>' if flash else "")
        + '<form id="ask-form" hx-get="/ask" hx-target="#answer-area" hx-swap="beforeend">'
        + '<input type="hidden" name="cid" id="conv-cid" value="">'
        + '<textarea id="question" name="q" maxlength="1000" required '
        + 'aria-label="Your question" '
        + 'placeholder="Ask your documents — follow-ups like '
        + '&ldquo;and what about the 2024 one?&rdquo; are understood in context.">'
        + "</textarea>"
        + '<div class="row"><label for="mode">Mode</label>'
        + '<select id="mode" name="mode">'
        + '<option value="auto" selected>auto (measured default: passages)</option>'
        + '<option value="passages">passages — keyword + best passages</option>'
        + '<option value="slm">slm — the local model (slow, opt-in)</option>'
        + "</select>"
        + '<button id="ask-btn" class="btn primary" type="submit">Ask</button></div>'
        + '<p class="mode-note">The measured default answer mode is &ldquo;find passages&rdquo; '
        + "(docs/evidence/S0: the citation-native SLM did not beat the keyword baseline, so "
        + "it ships as an explicit opt-in). The streamed SLM answer is citation-verified.</p>"
        + _languages_note()
        + "</form>"
        + '<form id="end-form" hx-post="/conv/end" ' + _HXH
        + ' hx-target="#conv-root" hx-swap="outerHTML" '
        + 'hx-confirm="End the conversation? Everything it remembers on this '
        + 'machine is wiped.">'
        + '<input type="hidden" name="cid" id="end-cid" value="">'
        + '<button id="end-btn" class="btn ghost" type="submit">End conversation</button></form>'
        + '<p class="mode-note conv-note">This conversation is transient: it lives only on '
        + "this machine until you end it (or it expires unused). Nothing is stored "
        + "permanently — ending it wipes every trace.</p>"
        + f"{empty}"
        + f'<div id="answer-area" class="thread" aria-live="polite">{restored}</div>'
        + "</section>")


def _remember_assistant(store: ConversationStore, cid: str, nonce: str, mode: str,
                        share: str, cites: list[dict[str, Any]]) -> None:
    """Append the assistant turn at the done event (idempotent per nonce: an
    EventSource reconnect replay must not duplicate the turn)."""
    if not cid or not nonce:
        return
    try:
        store.append(cid, Turn(role="assistant", text=share, mode=mode, nonce=nonce,
                               citations=[{"n": c.get("n"), "file": c.get("file"),
                                           "page": c.get("page"), "heading": c.get("heading"),
                                           "quote": c.get("quote"),
                                           "chunk_id": c.get("chunk_id")} for c in cites]))
    except OSError:  # memory is best-effort on top of a live answer; never kill the stream
        pass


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
    """Add abs_path + source kind + Drive link/location to each retrieved hit
    (for share links and the viewer)."""
    if not hits:
        return hits
    conn = db.open_db(data_dir)
    try:
        marks = ",".join("?" * len(hits))
        rows = conn.execute(
            f"SELECT c.id, s.path, s.kind, f.drive_link, f.drive_location FROM chunks c "
            f"JOIN files f ON c.file_id=f.id JOIN sources s ON f.source_id=s.id "
            f"WHERE c.id IN ({marks})",
            [h["chunk_id"] for h in hits]).fetchall()
        by_chunk = {int(r[0]): (r[1], r[2], r[3], r[4]) for r in rows}
    finally:
        conn.close()
    for h in hits:
        src_path, kind, drive_link, drive_location = by_chunk.get(h["chunk_id"], (None, None, None, None))
        h["abs_path"] = f"{src_path}/{h['file']}" if src_path else h["file"]
        h["source_kind"] = kind
        if drive_link:
            h["drive_link"] = str(drive_link)
        if drive_location:
            h["drive_location"] = str(drive_location)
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


def _stream_passages(data_dir: pathlib.Path, question: str, limits: Any,
                     remember: Callable[[str, list[dict[str, Any]]], None] | None = None
                     ) -> Iterator[str]:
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
    if remember is not None:
        remember(share, numbered)
    yield _sse("done", _final_block(share, mode_note=(
        "Passage mode (the measured default): keyword search + the best passages — "
        "no generated answer. The local model is an opt-in in the mode selector.")))


def _stream_passages_tail(question: str, hits: list[dict[str, Any]],
                          remember: Callable[[str, list[dict[str, Any]]], None] | None = None
                          ) -> Iterator[str]:
    numbered = [{**p, "n": i, "quote": p["text"]} for i, p in enumerate(hits[:3], 1)]
    for p in numbered:
        yield _sse("passage", _passage_card(p["n"], p))
    answer_lines = ["Key passages:"]
    answer_lines += [f"- {p['text']}" for p in numbered]
    answer_lines.append("(passage mode: keyword search + best matching passages; no generated answer)")
    share = render_share_text(question, answer_lines, numbered)
    if remember is not None:
        remember(share, numbered)
    yield _sse("done", _final_block(share, mode_note=(
        "Passage mode (the measured default): keyword search + the best passages — "
        "no generated answer.")))


def _stream_slm(data_dir: pathlib.Path, question: str, limits: Any,
                history: list[dict[str, Any]] | None = None,
                remember: Callable[[str, list[dict[str, Any]]], None] | None = None
                ) -> Iterator[str]:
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
        yield from _stream_passages(data_dir, question, limits, remember=remember)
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
        yield from _stream_passages_tail(question, hits, remember=remember)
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
            result = eng.ask(question, included, on_token=on_token, history=history)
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
                yield from _stream_passages_tail(question, hits, remember=remember)
                return
            result = payload
            break
    finally:
        cancel.set()  # the client is gone (GeneratorExit) — stop the generation
    try:
        yield from _render_slm_result(question, hits, included, result, remember=remember)
    except Exception as e:  # noqa: BLE001 — NEVER die mid-stream: a dropped response
        # makes the browser's EventSource reconnect and re-ask forever, and
        # every retry re-runs a full SLM generation (observed 2026-11-28).
        # Fail closed to passages with the visible reason instead.
        yield _sse("notice", f"Showing the answer failed ({_esc(f'{type(e).__name__}: {e}')}) "
                             "— showing passages instead.")
        yield from _stream_passages_tail(question, hits, remember=remember)
        return


def _render_slm_result(question: str, hits: list[dict[str, Any]],
                       included: list[dict[str, Any]], result: Any,
                       remember: Callable[[str, list[dict[str, Any]]], None] | None = None
                       ) -> Iterator[str]:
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
        if remember is not None:
            remember(share, numbered)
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
    if remember is not None:
        remember(share, citations)
    yield _sse("done", _final_block(
        share,
        mode_note="Answered by the local model; every citation was machine-verified "
                  "against the indexed text (A05).",
        citations_html=citations_html,
        extra_html=f'<p class="answer-final">{_esc(result.answer_text)}</p>'))


def _stream_unsupported(data_dir: pathlib.Path, question: str, limits: Any,
                        notice: str,
                        remember: Callable[[str, list[dict[str, Any]]], None] | None = None
                        ) -> Iterator[str]:
    """A17: an unsupported language streams the clear UNSUPPORTED_LANGUAGE
    notice, then keyword results (the passages still show — the app never goes
    silent), and the share text carries the refusal. No generated answer is
    attempted for a language the pinned model has not been measured in."""
    yield _sse("notice", _esc(notice))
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
    from folderchat.baseline import passages_answer

    pa = passages_answer(question, hits)
    for s in pa["key_sentences"]:
        yield _sse("keysentence", f"<li>{_esc(s)}</li>")
    numbered = [{**p, "n": i, "quote": p["text"]} for i, p in enumerate(hits[:3], 1)]
    for p in numbered:
        yield _sse("passage", _passage_card(p["n"], p))
    answer_lines = [notice, "", "Key passages:"]
    answer_lines += [f"- {s}" for s in pa["key_sentences"]]
    answer_lines.append("(unsupported language: keyword results only — no generated answer)")
    share = render_share_text(question, answer_lines, numbered)
    if remember is not None:
        remember(share, numbered)
    yield _sse("done", _final_block(share, mode_note=(
        "UNSUPPORTED_LANGUAGE: this question's language has not passed its per-language "
        "answer eval on this build — keyword results only, no generated answer. The "
        "measured numbers are in the language's eval evidence (config/languages.yaml).")))


# --------------------------------------------------------------------------
# sources + uploads fragments
# --------------------------------------------------------------------------
def _source_display(kind: str, path: str) -> str:
    if kind == "uploads":
        return "Phone uploads"
    from folderchat.drive import DIRECT_DISPLAY, SYNCED_DISPLAY

    if kind == "drive_synced":
        return SYNCED_DISPLAY
    if kind == "drive_direct":
        return DIRECT_DISPLAY
    return path


def _delete_form(target: str, confirm: str, label: str, area: str) -> str:
    return (f'<form hx-post="{target}" {_HXH} hx-target="#{area}" hx-swap="outerHTML" '
            f'hx-confirm="{_esc(confirm)}">'
            f'<button class="btn upload-delete" type="submit">{label}</button></form>')


def _drive_card(data_dir: pathlib.Path) -> str:
    """The Google Drive section (D3): the synced Drive for desktop folder is
    the default, zero-setup way in; the direct connection appears only when
    the owner configured an OAuth client (A25)."""
    from folderchat.drive import SECRETS_ENV, detect_synced_drive_folders

    detected = detect_synced_drive_folders()
    det_html = ""
    if detected:
        det_html = ('<p class="drive-detected">Detected: <code class="path">'
                    + "</code> <code class=\"path\">".join(_esc(str(p)) for p in detected)
                    + "</code></p>")
    connect_html: str
    try:
        from folderchat.drive import load_client_secrets

        configured = load_client_secrets() is not None
    except Exception:  # noqa: BLE001 — a bad config path must not break the page
        configured = False
    if configured:
        connect_html = ('<form hx-post="/drive/connect" ' + _HXH +
                        ' hx-target="#drive-area" hx-swap="outerHTML">'
                        '<button class="btn ghost" type="submit">Sign in to Google Drive '
                        'directly</button></form>'
                        '<p class="mode-note">The direct connection is optional and '
                        'read-only; it also indexes Google Docs text and files shared '
                        'with you.</p>')
    else:
        connect_html = ('<p class="mode-note">Optional direct Drive sign-in needs an OAuth '
                        'client config from the owner (' + _esc(SECRETS_ENV) +
                        '); it is not configured here. The synced folder above needs no '
                        'sign-in.</p>')
    return (
        '<section class="card" id="drive-area"><h2>Google Drive</h2>'
        "<p>Add your Google Drive (synced folder) — Google's own Drive for desktop app "
        "mirrors My Drive into a normal folder; folderchat indexes it like any local "
        "folder, with no sign-in.</p>"
        f"{det_html}"
        '<form hx-post="/drive/add-synced" ' + _HXH +
        ' hx-target="#drive-area" hx-swap="outerHTML">'
        '<input type="text" name="path" placeholder="path to the mirrored Google Drive '
        'folder (e.g. ~/Library/CloudStorage/GoogleDrive-you@example.com)" '
        'aria-label="Synced Drive folder path">'
        '<button class="btn primary" type="submit">Add synced folder</button></form>'
        f"{connect_html}"
        "</section>")


def _drive_files_details(conn: Any, sid: int, listed_count: int) -> str:
    """The per-file listing for a Drive source: indexed files with their chunk
    counts, listed files with their specific reasons (the Google-native
    'connect directly' notice, dedup, download restrictions) and the Drive
    link built from a shortcut's id. The untrusted email never appears."""
    rows = conn.execute(
        "SELECT relpath, status, skip_reason, drive_link, "
        "(SELECT COUNT(*) FROM chunks WHERE file_id=files.id) FROM files "
        "WHERE source_id=? ORDER BY relpath LIMIT 200", (sid,)).fetchall()
    items = []
    for rel, status, reason, link, chunks in rows:
        if status == "indexed":
            items.append(f"<li>{_esc(rel)} ({int(chunks)} chunks)</li>")
        else:
            link_html = f' — <a href="{_esc(link)}" rel="noopener">Open in Drive</a>' if link else ""
            items.append(f"<li>{_esc(rel)} — {_esc(reason or 'not indexed')}{link_html}</li>")
    hidden = listed_count - len(rows) if listed_count > len(rows) else 0
    more = f"<li>… and {hidden} more</li>" if hidden > 0 else ""
    if not items:
        return ""
    return ('<details class="drive-files"><summary>Listed files (indexed + '
            f"not indexed)</summary><ul>{''.join(items)}{more}</ul></details>")


def _sources_fragment(data_dir: pathlib.Path) -> str:
    conn = db.open_db(data_dir)
    try:
        rows = conn.execute(
            "SELECT id, kind, path, file_count, chunk_count, skipped_count, synced_at FROM sources "
            "ORDER BY kind DESC, id").fetchall()
        parts = ['<section class="card" id="sources-area"><h2>Sources</h2>']
        if not rows:
            parts.append("<p>No sources yet. Run <code>folderchat add &lt;folder&gt;</code>.</p>")
        parts.append('<table class="sources"><tr><th>Source</th><th>Files</th>'
                     "<th>Chunks</th><th></th></tr>")
        for sid, kind, path, fcount, ccount, lcount, synced_at in rows:
            name = _esc(_source_display(kind, path))
            action = ""
            if kind in ("folder", "drive_synced"):
                action = _delete_form(f"/sources/{sid}/remove",
                                      "Remove this folder from the index? Files on disk are kept.",
                                      "Remove folder", "sources-area")
            elif kind == "drive_direct":
                action = _delete_form(f"/sources/{sid}/remove",
                                      "Disconnect Google Drive? Its indexed text and the "
                                      "stored sign-in token are removed; nothing on Drive changes.",
                                      "Disconnect Drive", "sources-area")
            status_html = ""
            if kind in ("drive_synced", "drive_direct"):
                when = f"Last synced: {_esc(str(synced_at))}" if synced_at else "never synced"
                status_html = (
                    f'<div class="sync-status">{when} — <span class="counts">'
                    f"{int(lcount)} listed, not indexed</span></div>"
                    + '<form hx-post="/drive/sync" ' + _HXH +
                    ' hx-target="#sources-area" hx-swap="outerHTML">'
                    '<button class="btn ghost sync-now" type="submit">Sync now</button></form>'
                    + _drive_files_details(conn, int(sid), int(lcount)))
            parts.append(f"<tr><td>{name}{status_html}</td><td>{int(fcount)}</td>"
                         f"<td>{int(ccount)}</td>"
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
        parts.append("</table>")
        parts.append('<form class="reset-form" hx-post="/reset" ' + _HXH +
                     ' hx-target="#sources-area" hx-swap="outerHTML" '
                     'hx-confirm="Clear ALL folderchat data on this machine? The index, '
                     'phone uploads, temp files and every stored Drive token are deleted. '
                     'Model files are kept.">'
                     '<button class="btn danger" type="submit">Clear all data</button></form>')
        parts.append("</section>")
        return "".join(parts)
    finally:
        conn.close()


def _sources_fragment_flash(data_dir: pathlib.Path, flash: str, kind: str = "ok") -> str:
    flash_html = f'<div class="flash {kind}" role="{"alert" if kind == "error" else "status"}">{_esc(flash)}</div>'
    return flash_html + _sources_fragment(data_dir)


def _drive_card_flash(data_dir: pathlib.Path, flash: str, kind: str = "ok") -> str:
    flash_html = f'<div class="flash {kind}" role="{"alert" if kind == "error" else "status"}">{_esc(flash)}</div>'
    return _page("Sources", flash_html + _drive_card(data_dir) + _sources_fragment(data_dir))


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
        flash_html = (f'<div class="flash {flash_kind} upload-flash" '
                      f'role="{"alert" if flash_kind == "error" else "status"}">{_esc(flash)}</div>'
                      if flash else "")
        return (
            '<section class="card" id="uploads-area"><h2>Phone uploads</h2>'
            f"{flash_html}"
            "<p>Supported: PDF, DOCX, Markdown, TXT, HTML — within the file-size limit.</p>"
            f'<form id="upload-form" hx-post="/upload" hx-encoding="multipart/form-data" '
            f'{_HXH} hx-target="#uploads-area" hx-swap="outerHTML">'
            '<input id="upload-input" type="file" name="file" '
            'accept=".pdf,.docx,.md,.markdown,.txt,.html,.htm" required '
            'aria-label="Choose a file to upload">'
            '<button id="upload-btn" class="btn primary" type="submit">Upload</button>'
            "</form><ul>" + "".join(items) + "</ul></section>")
    finally:
        conn.close()


def _viewer_page(row: Any, siblings: list[Any]) -> str:
    chunk_id, page, heading, relpath = row[0], row[2], row[3], row[5]
    src_path, kind = str(row[6]), str(row[7])
    row_drive_link = row[9] if len(row) > 9 else None
    row_drive_location = row[10] if len(row) > 10 else None
    meta = _esc(relpath)
    if page is not None:
        meta += f" — p. {int(page)}"
    elif heading:
        meta += f" — {_esc(heading)}"
    meta += f" &middot; source: {_esc(_source_display(kind, str(src_path)))}"
    cards = []
    for sib_id, sib_text, sib_page, sib_heading in siblings:
        cls = "chunk cited" if sib_id == chunk_id else "chunk"
        ident = 'id="cited"' if sib_id == chunk_id else ""
        anchor = f", p. {int(sib_page)}" if sib_page is not None else (
            f" — {_esc(sib_heading)}" if sib_heading else "")
        cards.append(f'<div class="{cls}" {ident}><a class="cite-link" href="/view/{sib_id}">'
                     f"[{_esc(relpath)}{_esc(anchor)}]</a>{_esc(sib_text)}</div>")
    where_html: str
    if kind in ("drive_synced", "drive_direct") and row_drive_location:
        where_html = ('<p class="viewer-meta">Google Drive: <code class="path">'
                      + _esc(str(row_drive_location)) + "</code></p>")
    elif kind in ("drive_synced", "drive_direct"):
        where_html = ('<p class="viewer-meta">Google Drive file (synced folder — open it in your '
                      'Drive for desktop folder on this machine)</p>')
    else:
        where_html = ('<p class="viewer-meta">Local path: <code class="path">'
                      + _esc(f"{src_path}/{relpath}") + "</code></p>")
    open_in_drive = ""
    if row_drive_link:
        open_in_drive = ('<p><a class="btn" href="' + _esc(str(row_drive_link))
                         + '" rel="noopener">Open in Drive</a> '
                         '<span class="mode-note">(recipients need Drive permission)</span></p>')
    body = (f'<p class="viewer-meta">{meta}</p>'
            '<p><a class="btn" href="/">Back to the answer</a></p>'
            + "".join(cards)
            + where_html
            + open_in_drive)
    return _page("Source", body)


# --------------------------------------------------------------------------
# the app
# --------------------------------------------------------------------------
def _languages_note() -> str:
    """A17: one honest line on the ask page — which languages the build answers
    in, and that everything else gets keyword results. Data-driven from
    config/languages.yaml; empty (never a crash) when the config is broken."""
    try:
        from folderchat.config import load_languages

        langs = load_languages()
    except Exception:  # noqa: BLE001 — a broken config must not kill the page
        return ""
    enabled = ", ".join(f"{e['name']} ({c})" for c, e in sorted(langs.languages.items())
                         if e["enabled"])
    refused = ", ".join(str(e["name"]) for _c, e in sorted(langs.languages.items())
                        if not e["enabled"])
    note = f'<p class="mode-note">Languages answered on this build: {enabled}.'
    if refused:
        note += (f" Questions written in {refused} get keyword results only with an "
                 "UNSUPPORTED_LANGUAGE notice (measured per language — see config/languages.yaml).")
    return note + "</p>"


def create_app(settings: WebSettings) -> FastAPI:
    app = FastAPI(title="folderchat", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    # R2 conversation mode (issue #110): the transient per-chat store —
    # in-memory in THIS server process + a jsonl spool for refresh/crash
    # recovery only. The shutdown wipe is registered (atexit runs on uvicorn's
    # graceful exit) and the TTL sweeper removes abandoned sessions (and
    # stale crash residue past its TTL). `folderchat reset` purges the whole
    # tmp/ tree (A23); the /reset endpoint below wipes the memory too.
    conv_limits = load_limits()
    conv_store = ConversationStore(
        settings.data_dir,
        ttl_s=float(conv_limits.conv_ttl_s),
        max_sessions=int(conv_limits.conv_max_sessions),
        window_turns=int(conv_limits.conv_window_turns),
        turn_max_chars=int(conv_limits.conv_turn_max_chars))
    conv_store.register_shutdown()
    conv_store.start_sweeper()
    app.state.conv_store = conv_store  # the serve layer's shutdown wipe (A29)

    @app.middleware("http")
    async def _guard(request: Request, call_next: Callable[[Request], Any]) -> Any:
        if settings.lan:
            tok = request.query_params.get("token") or request.cookies.get("fc_lan")
            if tok != settings.token:
                return HTMLResponse(_page("Access refused", (
                    "<div class=\"not-found\"><h2>Token required</h2>"
                    "<p>This folderchat server is in phone-access (--lan) mode: every request "
                    "needs the one-time token shown by <code>folderchat serve --lan</code> "
                    "(scan the QR code on that machine).</p></div>"),
                    head_extra=_REFUSAL_STYLE), status_code=403)
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if request.headers.get("X-Folderchat") != "1":
                return HTMLResponse(_page("Refused", (
                    "<div class=\"not-found\">Cross-site request refused. Mutating requests "
                    "must come from the folderchat UI itself.</div>"),
                    head_extra=_REFUSAL_STYLE), status_code=403)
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

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request) -> HTMLResponse:
        """The conversation page: the chat thread restored from the transient
        spool when the browser carries a live session cookie (refresh/crash
        recovery only — A28)."""
        restored = ""
        cid = request.cookies.get("fc_cid", "")
        if cid:
            conv = conv_store.get(cid)
            if conv is not None:
                restored = _restored_thread(conv)
        return HTMLResponse(_page("Ask", _conv_root_html(restored=restored)
                                  + _uploads_fragment(settings.data_dir)))

    @app.get("/healthz")
    def healthz() -> PlainTextResponse:
        return PlainTextResponse("ok")

    @app.get("/sources", response_class=HTMLResponse)
    def sources() -> HTMLResponse:
        return HTMLResponse(_page("Sources", _drive_card(settings.data_dir)
                                  + _sources_fragment(settings.data_dir)))

    @app.post("/sources/{sid}/remove", response_class=HTMLResponse)
    def remove_source(sid: int) -> HTMLResponse:
        conn = db.open_db(settings.data_dir)
        try:
            row = conn.execute("SELECT path, kind FROM sources WHERE id=?", (sid,)).fetchone()
            if row is not None and row[1] == "drive_direct":
                from folderchat.drive import disconnect_source

                disconnect_source(conn, sid)  # purge chunks + the keyring token (D9/A23)
            elif row is not None and row[1] != "uploads":
                db.delete_source(conn, str(row[0]))
        finally:
            conn.close()
        return HTMLResponse(_sources_fragment(settings.data_dir))

    @app.post("/drive/add-synced", response_class=HTMLResponse)
    def drive_add_synced(path: str = Form("")) -> HTMLResponse:
        """(a) The zero-setup synced Drive folder (D3): add it from the UI."""
        import pathlib

        from folderchat import drive
        from folderchat.config import load_limits

        def fail(message: str) -> HTMLResponse:
            return HTMLResponse(_drive_card_flash(settings.data_dir, message, "error"))

        folder = (path or "").strip() or None
        if folder is None:
            found = drive.detect_synced_drive_folders()
            if not found:
                return fail("No synced Google Drive folder found at the default locations — "
                            "enter the folder path (Drive for desktop mirrors My Drive into "
                            "a normal folder).")
            folder = str(found[0])
        try:
            limits = load_limits()
        except ConfigError as e:
            return fail(f"configuration refused: {e}")
        try:
            from folderchat.embedder import load_embedder

            embedder = load_embedder()
            conn = db.open_db(settings.data_dir, dim=embedder.dim)
            try:
                report = drive.add_synced_source(conn, embedder,
                                                 pathlib.Path(folder), limits)
            finally:
                conn.close()
        except drive.AddError as e:
            return fail(f"Could not add the synced folder: {e}")
        except Exception as e:  # noqa: BLE001 — a refused add is a visible flash, never a crash
            return fail(f"Could not add the synced folder: {type(e).__name__}: {e}")
        return HTMLResponse(_drive_card_flash(
            settings.data_dir,
            f"Added Google Drive (synced folder): {report.source_path} — "
            f"added {report.indexed}, listed {report.listed} (with reasons).",
            "ok"))

    @app.post("/drive/sync", response_class=HTMLResponse)
    def drive_sync() -> HTMLResponse:
        """Incremental sync of every Drive source from the UI (A13/A14)."""
        import pathlib

        from folderchat import drive
        from folderchat.config import data_dir, load_limits

        try:
            limits = load_limits()
        except ConfigError as e:
            return HTMLResponse(_sources_fragment_flash(settings.data_dir,
                                                        f"configuration refused: {e}", "error"))
        conn = db.open_db(settings.data_dir)
        notes: list[str] = []
        failed = False
        try:
            rows = conn.execute(
                "SELECT id, kind, path FROM sources WHERE kind IN ('drive_synced','drive_direct') "
                "ORDER BY id").fetchall()
            for sid, kind, path in rows:
                display = _source_display(str(kind), str(path))
                try:
                    if kind == "drive_synced":
                        report = drive.sync_synced_source(conn, None, int(sid),
                                                          pathlib.Path(path), limits)
                    else:
                        account = str(path).removeprefix("drive://")
                        store = drive.TokenStore(account)
                        if store.get() is None:
                            notes.append(f"{display}: token missing — sign in again "
                                         "(the synced folder needs no sign-in)")
                            failed = True
                            continue
                        report = drive.sync_direct_source(
                            conn, None, drive.DriveClient(store, account), limits, data_dir())
                    notes.append(f"{display}: {report.counts_line()}")
                except (drive.DriveError, drive.DriveUnavailable) as e:
                    notes.append(f"{display}: sync failed — {e}")
                    failed = True
        finally:
            conn.close()
        flash = "synced — " + "; ".join(notes) if notes else "no Drive sources to sync"
        return HTMLResponse(_sources_fragment_flash(settings.data_dir, flash,
                                                    "error" if failed else "ok"))

    @app.post("/drive/connect", response_class=HTMLResponse)
    def drive_connect() -> HTMLResponse:
        """(b) The optional direct connection. WITHOUT the owner's OAuth client
        config this is refused (A25) — the synced folder is the default way in."""
        from folderchat import drive

        try:
            configured = drive.load_client_secrets() is not None
        except drive.DriveUnavailable as e:
            configured = False
            _ = e
        if not configured:
            return HTMLResponse(_page("Refused", (
                '<div class="not-found"><h2>Direct connection not configured</h2>'
                "<p>No OAuth client config is set on this machine "
                "(FOLDERCHAT_GOOGLE_CLIENT_SECRETS). The optional direct Drive sign-in "
                "needs one from the owner; the synced Drive folder works with no "
                "sign-in at all.</p></div>")), status_code=403)
        account_holder: dict[str, str] = {}

        def run_flow() -> None:
            try:
                account_holder["account"] = drive.run_connect_flow(None)
            except Exception:  # noqa: BLE001 — the flow page reports the failure
                account_holder["account"] = ""

        import threading

        threading.Thread(target=run_flow, daemon=True).start()
        return HTMLResponse(_page("Sign in to Google", (
            '<div class="card"><h2>Google Drive sign-in started</h2>'
            "<p>The read-only consent page opens on this machine (or see the server "
            "terminal for the URL). After you approve, run <em>Sync now</em> on the "
            "Sources page to index your Drive.</p></div>")))

    @app.post("/reset", response_class=HTMLResponse)
    def reset() -> HTMLResponse:
        """A23/D13: clear everything the app has stored (index, uploads, temp
        files, keyring tokens); model files are kept. R2/A29: the conversation
        memory goes too — the in-process sessions AND the spool (reset removes
        the whole tmp/ tree)."""
        from folderchat import drive

        conv_store.wipe_all()
        drive.reset_everything(models=False)
        flash = ("Cleared: the index, all phone uploads, temp files and every stored "
                 "Google Drive token were deleted. Model files were kept. The app now "
                 "behaves like a fresh install.")
        return HTMLResponse(_sources_fragment_flash(settings.data_dir, flash, "ok"))

    @app.get("/ask", response_class=HTMLResponse)
    def ask(q: str = "", mode: str = "auto", cid: str = "") -> HTMLResponse:
        """One ask = one thread turn (R2, issue #110). The follow-up is
        resolved against the conversation BEFORE retrieval (both answer modes:
        the stream URL below always carries the resolved standalone question);
        the user turn is remembered immediately, the assistant turn when its
        stream completes (idempotent per nonce)."""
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
        existing = conv_store.get(cid) if cid else None
        new_session = existing is None
        conv = existing if existing is not None else conv_store.start()
        resolution = resolve_followup(q, conv.user_turns())
        nonce = secrets.token_urlsafe(8)
        conv_store.append(conv.session_id,
                          Turn(role="user", text=q, resolved=resolution.resolved,
                               mode=mode, nonce=nonce))
        connect = (f"/ask/stream?q={urllib.parse.quote(resolution.resolved)}&mode={mode}"
                   f"&cid={conv.session_id}&nonce={nonce}")
        response = HTMLResponse(_turn_article(conv.session_id, q, resolution, connect))
        if new_session:
            response.headers.append(
                "Set-Cookie",
                f"fc_cid={conv.session_id}; Path=/; HttpOnly; SameSite=Lax; "
                f"Max-Age={int(limits.conv_ttl_s) + 300}")
        return response

    @app.get("/ask/stream")
    def ask_stream(q: str, mode: str = "passages", cid: str = "",
                   nonce: str = "") -> Response:
        try:
            limits = load_limits()
        except ConfigError as e:
            return PlainTextResponse(f"configuration refused: {e}", status_code=500)
        if len(q) > limits.max_question_chars:
            return PlainTextResponse(
                f"Question too long: {len(q)} > {limits.max_question_chars} characters.",
                status_code=422)
        gen: Iterator[str]
        # A17: the language gate runs before any answer is attempted. An enabled
        # language streams normally; anything else streams the clear
        # UNSUPPORTED_LANGUAGE notice + keyword results (the SLM is never
        # silently attempted for a language it has not been measured in).
        try:
            from folderchat.config import load_languages
            from folderchat.langs import language_gate

            gate = language_gate(q, load_languages())
        except ConfigError as e:
            return PlainTextResponse(f"configuration refused: {e}", status_code=500)
        # R2: the bounded conversation window (the current ask's own turn is
        # excluded — the resolved question is already in the prompt's query
        # section) and the assistant-turn recording (idempotent per nonce).
        conv = conv_store.get(cid) if cid else None
        history = conv_store.window(cid, exclude_nonce=nonce) if conv else None

        def remember(share: str, cites: list[dict[str, Any]]) -> None:
            _remember_assistant(conv_store, cid, nonce, mode, share, cites)

        if not gate.supported:
            gen = _stream_unsupported(settings.data_dir, q, limits, gate.notice,
                                      remember=remember)
        elif mode == "slm":
            gen = _stream_slm(settings.data_dir, q, limits, history=history,
                              remember=remember)
        else:
            gen = _stream_passages(settings.data_dir, q, limits, remember=remember)
        return StreamingResponse(gen, media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/conv/end", response_class=HTMLResponse)
    def conv_end(request: Request, cid: str = Form("")) -> HTMLResponse:
        """End the conversation: the in-memory session AND its spool file are
        wiped (A29) and the session cookie is cleared — nothing survives."""
        sid = (cid or "").strip() or request.cookies.get("fc_cid", "")
        ended = conv_store.end(sid) if sid else False
        flash = ("Conversation ended — everything it remembered on this machine "
                 "was wiped." if ended else
                 "No live conversation to end (it may have already been ended or "
                 "expired — nothing is kept).")
        response = HTMLResponse(_conv_root_html(flash=flash))
        response.headers.append("Set-Cookie",
                               "fc_cid=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")
        return response

    @app.get("/view/{chunk_id}", response_class=HTMLResponse)
    def view(chunk_id: int) -> HTMLResponse:
        conn = db.open_db(settings.data_dir)
        try:
            row = conn.execute(
                "SELECT c.id, c.text, c.page, c.heading, c.ord, f.relpath, s.path, s.kind, "
                "c.file_id, f.drive_link, f.drive_location FROM chunks c "
                "JOIN files f ON c.file_id=f.id "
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
