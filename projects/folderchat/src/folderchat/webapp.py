"""The folderchat web UI (S1): FastAPI + HTMX over the S0 engine.

R3 personality pass (S9, issue #118, D14/A36/A37): every screen is built on
the ui-build kit (static/ui/tokens.css + components.css) to docs/PERSONALITY.md
— the calm librarian. The answer and its one highlighted quote come first;
settings and internals live behind disclosures; every visible string comes
from static/copy.json (the copy audit checks it against docs/personality.json);
the `?ui-state=` hook exists ONLY in test/dev builds (FOLDERCHAT_UI_STATES=1)
and is absent otherwise (A37).

Security posture (D10, A21, A26) — unchanged:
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
import os
import pathlib
import queue
import re
import secrets
import sys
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
from folderchat.uicopy import t, tf

STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"
_SPECIAL_TOKEN = re.compile(r"<\|[^<>|]*\|>")
# the one attribute value that carries JSON: built without escapes
_HXH = "hx-headers='" '{"X-Folderchat":"1"}' "'"
_UI_STATES_ENV = "FOLDERCHAT_UI_STATES"


def _esc(s: Any) -> str:
    return html.escape(str(s), quote=True)


def _log_internal(context: str, detail: Any) -> None:
    """Internal detail goes to the server log, never the page (PERSONALITY §9)."""
    print(f"[folderchat/web] {context}: {detail}", file=sys.stderr, flush=True)


# The refusal pages (the --lan token gate and the cross-site mutation refusal)
# render on a server that refuses EVERY unauthenticated request — including
# their own stylesheet. This compact inline style (allowed by the CSP; zero
# remote) keeps those error states designed under the closed gate, in both
# schemes, on the kit's own palette.
_REFUSAL_STYLE = (
    "<style>"
    ":root{color-scheme:light dark}"
    "body{font:16px/1.6 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;margin:0;"
    "padding:16px;background:#f6f7f4;color:#1a1f1e}"
    ".wrap{max-width:740px;margin:0 auto}"
    ".not-found{background:#ffffff;border:1px solid #d6dcd8;border-radius:14px;"
    "padding:20px 24px;margin:24px 0}"
    "h1{font-size:20px;margin:0 0 12px;font-family:Georgia,serif}"
    "p{margin:0 0 12px;line-height:1.6}"
    "@media (prefers-color-scheme:dark){"
    "body{background:#121615;color:#e9eeec}"
    ".not-found{background:#1a201f;border-color:#303a37}}"
    "</style>")


@dataclass(frozen=True)
class WebSettings:
    data_dir: pathlib.Path
    lan: bool = False
    token: str | None = None


# --------------------------------------------------------------------------
# HTML fragments (hand-rolled and escaped — no template engine, no inline JS).
# Every visible string comes from static/copy.json via folderchat.uicopy.
# --------------------------------------------------------------------------
def _page(title: str, body: str, head_extra: str = "", *, current: str = "",
          ui_state: str = "", ui_theme: str = "") -> str:
    """The calm-librarian chrome: quiet surfaces, one obvious action, no
    internal detail. `ui_state`/`ui_theme` are set ONLY by the test-build state
    hook (A37: absent outside test/dev runs)."""
    def _nav_link(key: str, href: str) -> str:
        label = t(f"chrome.nav_{key}")
        if key == current:
            return f'<a href="{href}" aria-current="page">{label}</a>'
        return f'<a href="{href}">{label}</a>'

    nav = "".join(_nav_link(k, h) for k, h in
                  (("ask", "/"), ("sources", "/sources"),
                   ("upload", "/upload"), ("settings", "/settings")))
    theme_attr = f' data-theme="{_esc(ui_theme)}"' if ui_theme else ""
    state_attr = f' data-ui-state="{_esc(ui_state)}"' if ui_state else ""
    return (
        f'<!doctype html><html lang="en"{theme_attr}><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        '<meta name="theme-color" media="(prefers-color-scheme: light)" content="#f6f7f4">'
        '<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#121615">'
        f"<title>{_esc(title)} — {_esc(t('chrome.title_suffix'))}</title>"
        '<link rel="stylesheet" href="/static/ui/tokens.css">'
        '<link rel="stylesheet" href="/static/ui/components.css">'
        '<link rel="stylesheet" href="/static/app.css">'
        '<script src="/static/vendor/htmx.min.js" defer></script>'
        '<script src="/static/app.js" defer></script>'
        f"{head_extra}"
        f"</head><body{state_attr}>"
        # the keyboard path: a skip link is the first focusable element and
        # main is its target; the theme toggle is a real button with an
        # accessible name (the icons are decorative).
        f'<a class="skip-link" href="#main">{t("chrome.skip")}</a>'
        '<div class="wrap">'
        '<header class="site"><div class="brand"><strong>'
        f'{t("chrome.brand")}</strong><small>{t("chrome.tagline")}</small></div>'
        f'<div class="header-actions"><nav>{nav}</nav>'
        '<button id="theme-toggle" class="btn ghost" type="button" aria-pressed="false" '
        f'aria-label="{t("chrome.theme_to_dark")}" '
        f'data-label-dark="{t("chrome.theme_to_dark")}" '
        f'data-label-light="{t("chrome.theme_to_light")}">'
        '<svg class="icon-sun" aria-hidden="true" focusable="false" viewBox="0 0 24 24" '
        'width="16" height="16"><circle cx="12" cy="12" r="5" fill="currentColor"/>'
        '<path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1'
        'M19.1 4.9 17 7M7 17l-2.1 2.1" stroke="currentColor" stroke-width="1.6" '
        'stroke-linecap="round" fill="none"/></svg>'
        '<svg class="icon-moon" aria-hidden="true" focusable="false" viewBox="0 0 24 24" '
        'width="16" height="16"><path d="M20.4 14.6A8.2 8.2 0 0 1 9.4 3.6 8.2 8.2 0 1 0 '
        '20.4 14.6z" fill="currentColor"/></svg>'
        "</button></div></header>"
        # the offline banner (hidden until the device goes offline; app.js)
        f'<div id="offline-banner" role="status" hidden><strong>'
        f'{t("states.offline.title")}</strong><span>{t("states.offline.body")}</span></div>'
        f'<main id="main" tabindex="-1">{body}</main>'
        f'<footer class="site">{t("chrome.footer")}</footer></div></body></html>')


def _loc_anchor(p: dict[str, Any]) -> str:
    if p.get("page") is not None:
        return f", p. {p['page']}"
    if p.get("heading"):
        return f" — {p['heading']}"
    return ""


def _quote_block(n: int, p: dict[str, Any]) -> str:
    """THE one highlighted quote: the passage the answer comes from, with its
    cite chip inside the quote (the viewer link)."""
    return (
        f'<div class="passage" data-n="{n}">'
        f'<blockquote class="quote">{_esc(p["text"])}'
        f'<a class="cite-link" data-dyn href="/view/{p["chunk_id"]}">[{n}] '
        f'{_esc(p["file"])}{_esc(_loc_anchor(p))}</a></blockquote></div>')


def _passage_card(n: int, p: dict[str, Any]) -> str:
    """A quote card inside a disclosure (the closest quotes — never the
    default view's noise)."""
    return (
        f'<article class="passage" data-n="{n}">'
        f'<a class="cite-link" data-dyn href="/view/{p["chunk_id"]}">[{n}] '
        f'{_esc(p["file"])}{_esc(_loc_anchor(p))}</a>'
        f"<blockquote>{_esc(p['text'])}</blockquote></article>")


def _citation_li(c: dict[str, Any]) -> str:
    """A quiet citation chip: file + location, no full quote dump."""
    return (
        f'<li><a class="cite-link" data-dyn href="/view/{c["chunk_id"]}">[{c["n"]}] '
        f'{_esc(c["file"])}{_esc(_loc_anchor(c))}</a></li>')


def _found_disclosure(inner_html: str = "", mode_note: str = "") -> str:
    """'How this answer was found' — the ONE place internal detail lives
    (closed by default; PERSONALITY §9)."""
    body = (
        f'<div class="disclosure-body"><p>{t("ask.found_quotes")}</p>'
        f'<p>{t("ask.found_why")}</p>'
        f'<p>{t("ask.found_written")}</p>')
    if mode_note:
        body += f"<p>{_esc(mode_note)}</p>"
    body += f"{inner_html}</div>"
    return (f'<details class="disclosure"><summary>{t("ask.found_summary")}</summary>'
            f"{body}</details>")


def _final_block(share: str, *, citations_html: str = "", extra_html: str = "",
                 mode_note: str = "", disclosure_html: str = "") -> str:
    """The completed answer's block: the quote/citations, the copy/share
    actions, the hidden share text (their source), and the found disclosure.
    The share preview is NEVER visible (the R2 defect)."""
    disclosure = disclosure_html or _found_disclosure(mode_note=mode_note)
    return (
        f'<div class="result-block">{extra_html}{citations_html}'
        f'<div class="share-actions">'
        f'<button id="share-btn" class="btn" type="button" '
        f'data-copy-ok="{t("ask.copy_done")}" data-copy-fail="{t("ask.copy_failed")}">'
        f'{t("ask.copy")}</button>'
        f'<button id="os-share-btn" class="btn ghost" type="button" hidden>'
        f'{t("ask.share")}</button>'
        f"</div>"
        f'<pre id="share-text" class="share-text" hidden>{_esc(share)}</pre>'
        f"{disclosure}</div>")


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
        interp = (f'<p class="interpreted">{t("ask.interpreted")}: '
                  f'&ldquo;{_esc(resolution.resolved)}&rdquo; '
                  f'<span class="note">({t("ask.interpreted_source")})</span></p>')
    return (
        f'<article class="turn" data-new-cid="{_esc(cid)}">'
        f'<div class="msg user"><p>{_esc(q)}</p>{interp}</div>'
        '<div class="msg assistant">'
        # the sse-connect attribute is a URL built from urlencoded parts and
        # structural & separators — the ONE attribute built without escapes
        # (like _HXH): HTML-escaping it turns & into &amp; and the cid/nonce
        # query params never reach the stream, so no turn would be remembered
        '<div hx-ext="sse" sse-connect="' + connect_url + '">'
        f'<p id="status" class="status" sse-swap="status">{t("states.loading.title")}</p>'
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
            interp = (f'<p class="interpreted">{t("ask.interpreted")}: '
                      f'&ldquo;{_esc(user_turn.resolved)}&rdquo;</p>')
        user_html = (f'<article class="turn restored"><div class="msg user">'
                     f'<p>{_esc(user_turn.text)}</p>{interp}</div>')
    if assistant_turn is None:
        return (user_html + '<div class="msg assistant muted">'
                f'<p class="note">{t("ask.not_completed")}</p>'
                "</div></article>")
    cites = "".join(_citation_li({"n": c.get("n"), "file": c.get("file"),
                                  "page": c.get("page"), "heading": c.get("heading"),
                                  "chunk_id": c.get("chunk_id")})
                    for c in assistant_turn.citations)
    citations_html = f'<ul class="citations-list">{cites}</ul>' if cites else ""
    return (user_html + '<div class="msg assistant"><div class="result-block">'
            f"{citations_html}"
            f'<pre class="share-text" hidden>{_esc(assistant_turn.text)}</pre></div>'
            "</div></article>")


def _conv_root_html(flash: str = "", restored: str = "") -> str:
    """The conversation area: the ask form (into the #answer-area thread), the
    End-conversation action, the transience note, the designed empty state
    (only while the thread is empty), and the restored turns. The answer-style
    choice lives behind the Answer settings disclosure (closed by default)."""
    # the designed empty state (PERSONALITY §6) — a sibling of the thread
    # (never a child: #answer-area's children ARE the turns), retired the
    # moment the first turn lands (app.js) and omitted server-side whenever a
    # thread restores with turns.
    empty = "" if restored else (
        '<div class="empty-state" id="thread-empty">'
        '<div class="empty-glyph" aria-hidden="true"></div>'
        f'<h2>{t("states.empty.title")}</h2>'
        f'<p>{t("states.empty.body")}</p>'
        f'<a class="btn" href="/sources">{t("states.empty.action")}</a></div>')
    return (
        f'<h1>{t("ask.heading")}</h1>'
        + '<section id="conv-root" data-new-cid="">'
        + (f'<div class="flash ok" role="status">{_esc(flash)}</div>' if flash else "")
        + '<form id="ask-form" hx-get="/ask" hx-target="#answer-area" hx-swap="beforeend">'
        + '<input type="hidden" name="cid" id="conv-cid" value="">'
        + '<textarea id="question" name="q" maxlength="1000" required '
        + f'aria-label="{t("ask.question_label")}" '
        + f'placeholder="{t("ask.placeholder")}">'
        + "</textarea>"
        + '<div class="row">'
        + '<details class="disclosure" id="answer-settings"><summary>'
        + f'{t("ask.settings_summary")}</summary>'
        + '<div class="disclosure-body"><label for="mode">'
        + f'{t("ask.settings_summary")}</label>'
        + '<select id="mode" name="mode">'
        + '<option value="auto" selected>'
        + f'{t("ask.settings_quotes")}</option>'
        + '<option value="slm">'
        + f'{t("ask.settings_written")}</option>'
        + "</select></div></details>"
        + f'<button id="ask-btn" class="btn primary" type="submit">{t("ask.ask")}</button>'
        + "</div></form>"
        + '<form id="end-form" hx-post="/conv/end" ' + _HXH
        + ' hx-target="#conv-root" hx-swap="outerHTML" '
        + f'hx-confirm="{t("ask.end_confirm")}">'
        + '<input type="hidden" name="cid" id="end-cid" value="">'
        + f'<button id="end-btn" class="btn ghost" type="submit">{t("ask.end")}</button></form>'
        + f'<p class="note conv-note">{t("ask.transience")}</p>'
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
def _no_files_block() -> str:
    return (f'<div class="not-found"><h2>{t("ask.no_files_title")}</h2>'
            f'<p>{t("ask.no_files_body")}</p>'
            f'<a class="btn" href="/sources">{t("states.empty.action")}</a></div>')


def _not_found_block(closest_html: str = "") -> str:
    return (f'<div class="not-found"><h2>{t("states.not_found.title")}</h2>'
            f'<p>{t("states.not_found.body")}</p></div>'
            + (f'<details class="disclosure"><summary>{t("ask.found_closest")}</summary>'
               f'<div class="disclosure-body">{closest_html}</div></details>' if closest_html else ""))


def _stream_passages(data_dir: pathlib.Path, question: str, limits: Any,
                     remember: Callable[[str, list[dict[str, Any]]], None] | None = None
                     ) -> Iterator[str]:
    """The shipped default: quotes first. The answer is the top matching
    sentence; the ONE highlighted quote is the passage it came from; the
    citations are quiet chips; the internals live behind the found
    disclosure (never the default view)."""
    from folderchat.baseline import passages_answer

    yield _sse("status", t("states.loading.title"))
    try:
        hits = yield from _retrieve_pumped(data_dir, question, limits.retrieve_top_k)
    except _StreamError as e:
        _log_internal("retrieval failed", e)
        yield _sse("notice", t("ask.search_failed"))
        yield _sse("done", _not_found_block())
        return
    if not hits:
        yield _sse("done", _no_files_block())
        return
    hits = _hits_enriched(data_dir, hits)
    pa = passages_answer(question, hits)
    for s in pa["key_sentences"]:
        yield _sse("keysentence", f"<li>{_esc(s)}</li>")
    numbered = [{**p, "n": i, "quote": p["text"]} for i, p in enumerate(hits[:3], 1)]
    answer = pa["key_sentences"][0] if pa["key_sentences"] else numbered[0]["text"]
    # the ONE highlighted quote (the answer's own source) streams into
    # #passages; the other quotes stay behind the disclosure as cards
    yield _sse("passage", _quote_block(numbered[0]["n"], numbered[0]))
    answer_lines = [str(answer), "Closest quotes:"]
    answer_lines += [f"- {p['text']}" for p in numbered]
    answer_lines.append("(quotes mode: keyword search + best matching passages; no generated answer)")
    share = render_share_text(question, answer_lines, numbered)
    if remember is not None:
        remember(share, numbered)
    cites = "".join(_citation_li({"n": p["n"], "file": p["file"], "page": p.get("page"),
                                  "heading": p.get("heading"), "chunk_id": p["chunk_id"]})
                    for p in numbered[1:])
    closest = "".join(_passage_card(p["n"], p) for p in numbered[1:])
    yield _sse("done", _final_block(
        share,
        citations_html=(f'<h3 class="note">{t("ask.sources_label")}</h3>'
                        f'<ul class="citations-list">{cites}</ul>' if cites else ""),
        extra_html=f'<p class="answer">{_esc(answer)}</p>',
        disclosure_html=_found_disclosure(inner_html=closest)))


def _stream_passages_tail(question: str, hits: list[dict[str, Any]],
                          remember: Callable[[str, list[dict[str, Any]]], None] | None = None
                          ) -> Iterator[str]:
    """The fail-closed fallback (single-flight collisions, SLM failures):
    the same quotes-first shape as _stream_passages, over already-retrieved
    hits."""
    numbered = [{**p, "n": i, "quote": p["text"]} for i, p in enumerate(hits[:3], 1)]
    yield _sse("passage", _quote_block(numbered[0]["n"], numbered[0]))
    from folderchat.baseline import passages_answer

    pa = passages_answer(question, hits)
    answer = pa["key_sentences"][0] if pa["key_sentences"] else numbered[0]["text"]
    answer_lines = [str(answer), "Closest quotes:"]
    answer_lines += [f"- {p['text']}" for p in numbered]
    answer_lines.append("(quotes mode: keyword search + best matching passages; no generated answer)")
    share = render_share_text(question, answer_lines, numbered)
    if remember is not None:
        remember(share, numbered)
    cites = "".join(_citation_li({"n": p["n"], "file": p["file"], "page": p.get("page"),
                                  "heading": p.get("heading"), "chunk_id": p["chunk_id"]})
                    for p in numbered[1:])
    closest = "".join(_passage_card(p["n"], p) for p in numbered[1:])
    yield _sse("done", _final_block(
        share,
        citations_html=(f'<h3 class="note">{t("ask.sources_label")}</h3>'
                        f'<ul class="citations-list">{cites}</ul>' if cites else ""),
        extra_html=f'<p class="answer">{_esc(answer)}</p>',
        disclosure_html=_found_disclosure(inner_html=closest)))


def _stream_slm(data_dir: pathlib.Path, question: str, limits: Any,
                history: list[dict[str, Any]] | None = None,
                remember: Callable[[str, list[dict[str, Any]]], None] | None = None
                ) -> Iterator[str]:
    yield _sse("status", t("states.loading.title"))
    try:
        hits = yield from _retrieve_pumped(data_dir, question, limits.retrieve_top_k)
    except _StreamError as e:
        _log_internal("retrieval failed", e)
        yield _sse("notice", t("ask.search_failed"))
        yield _sse("done", _not_found_block())
        return
    if not hits:
        yield _sse("done", _no_files_block())
        return
    hits = _hits_enriched(data_dir, hits)
    included = hits[: limits.prompt_source_count]
    eng = _engine(limits)
    if eng is None:
        yield from _stream_passages(data_dir, question, limits, remember=remember)
        return
    yield _sse("status", t("ask.written_started"))
    # Single-flight: llama-cpp is not thread-safe. Two concurrent generate()
    # calls on one Llama corrupt the context and degenerate into an endless
    # citation-repetition stream (observed 2026-11-28 under the reconnect
    # storm). One ask at a time; a second ask fails closed to quotes with
    # a visible reason.
    key = (limits.answer_timeout_s, limits.answer_max_tokens, limits.reserved_answer_tokens)
    if key in _ASK_ACTIVE:
        yield _sse("notice", t("ask.one_answer_at_a_time"))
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
        except Exception as e:  # noqa: BLE001 — fail closed to quotes, visible reason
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
                _log_internal("the written answer failed", payload)
                yield _sse("notice", t("ask.written_failed"))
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
        # every retry re-runs a full generation (observed 2026-11-28).
        # Fail closed to quotes with the visible reason instead.
        _log_internal("rendering the answer failed", f"{type(e).__name__}: {e}")
        yield _sse("notice", t("ask.written_failed"))
        yield from _stream_passages_tail(question, hits, remember=remember)
        return


def _render_slm_result(question: str, hits: list[dict[str, Any]],
                       included: list[dict[str, Any]], result: Any,
                       remember: Callable[[str, list[dict[str, Any]]], None] | None = None
                       ) -> Iterator[str]:
    """Yield the post-generation events (notices -> citations -> done)."""
    numbered = [{**p, "n": i, "quote": p["text"]} for i, p in enumerate(hits[:3], 1)]
    if result.not_found or not result.citations:
        for note in (result.fallback_notice, result.notice):
            if note:
                yield _sse("notice", _esc(str(note)))
        answer_lines = ["Not found in your documents.", ""]
        share = render_share_text(question, answer_lines, [])
        if remember is not None:
            remember(share, [])
        closest = "".join(_passage_card(p["n"], p) for p in numbered)
        yield _sse("done", _final_block(
            share, extra_html=_not_found_block(closest),
            disclosure_html=_found_disclosure()))
        return
    if result.notice:
        yield _sse("notice", _esc(str(result.notice)))
    citations = _slm_citations(result, included)
    citations_html = ('<ul class="citations-list">'
                      + "".join(_citation_li(c) for c in citations) + "</ul>") if citations else ""
    share = render_share_text(question, [result.answer_text], citations)
    if remember is not None:
        remember(share, citations)
    yield _sse("done", _final_block(
        share,
        citations_html=citations_html,
        extra_html=f'<p class="answer-final">{_esc(result.answer_text)}</p>',
        disclosure_html=_found_disclosure(inner_html=f'<p>{t("ask.verified_line")}</p>')))


def _stream_unsupported(data_dir: pathlib.Path, question: str, limits: Any,
                        notice: str, language_name: str,
                        remember: Callable[[str, list[dict[str, Any]]], None] | None = None
                        ) -> Iterator[str]:
    """A17: an unsupported language shows the plain-sentence refusal, then
    quotes (the app never goes silent), and the share text carries the
    refusal. No written answer is attempted for a language the pinned model
    has not been measured in. The raw notice (codes, config paths) goes to
    the server log, never the page (PERSONALITY §9)."""
    _log_internal("unsupported language", notice)
    yield _sse("notice", tf("ask.unsupported", language=language_name))
    try:
        hits = yield from _retrieve_pumped(data_dir, question, limits.retrieve_top_k)
    except _StreamError as e:
        _log_internal("retrieval failed", e)
        yield _sse("notice", t("ask.search_failed"))
        yield _sse("done", _not_found_block())
        return
    if not hits:
        yield _sse("done", _no_files_block())
        return
    hits = _hits_enriched(data_dir, hits)
    from folderchat.baseline import passages_answer

    pa = passages_answer(question, hits)
    for s in pa["key_sentences"]:
        yield _sse("keysentence", f"<li>{_esc(s)}</li>")
    numbered = [{**p, "n": i, "quote": p["text"]} for i, p in enumerate(hits[:3], 1)]
    yield _sse("passage", _quote_block(numbered[0]["n"], numbered[0]))
    answer = pa["key_sentences"][0] if pa["key_sentences"] else numbered[0]["text"]
    answer_lines = [tf("ask.unsupported", language=language_name), "", "Closest quotes:"]
    answer_lines += [f"- {p['text']}" for p in numbered]
    answer_lines.append("(unsupported language: keyword results only — no generated answer)")
    share = render_share_text(question, answer_lines, numbered)
    if remember is not None:
        remember(share, numbered)
    cites = "".join(_citation_li({"n": p["n"], "file": p["file"], "page": p.get("page"),
                                  "heading": p.get("heading"), "chunk_id": p["chunk_id"]})
                    for p in numbered[1:])
    closest = "".join(_passage_card(p["n"], p) for p in numbered[1:])
    yield _sse("done", _final_block(
        share,
        citations_html=(f'<h3 class="note">{t("ask.sources_label")}</h3>'
                        f'<ul class="citations-list">{cites}</ul>' if cites else ""),
        extra_html=f'<p class="answer">{_esc(answer)}</p>',
        disclosure_html=_found_disclosure(inner_html=closest)))


# --------------------------------------------------------------------------
# sources + uploads fragments
# --------------------------------------------------------------------------
def _source_display(kind: str, path: str) -> str:
    if kind == "uploads":
        return t("sources.uploads_heading")
    from folderchat.drive import DIRECT_DISPLAY, SYNCED_DISPLAY

    if kind == "drive_synced":
        return SYNCED_DISPLAY
    if kind == "drive_direct":
        return DIRECT_DISPLAY
    # a local folder shows its friendly name (the basename); the full path
    # lives inside the source's details disclosure (PERSONALITY §9)
    return pathlib.PurePosixPath(path.replace("\\", "/")).name or path


def _confirm_details(summary: str, title: str, body: str, action: str, cancel: str,
                     target: str, area: str, *, open_now: bool = False,
                     action_class: str = "btn danger solid") -> str:
    """The designed destructive confirm (PERSONALITY §6): the action sits
    behind a disclosure; opening it shows the plain-language consequence and a
    matched pair of choices. `cancel` is a link back to the page (closing it)."""
    return (
        f'<details class="disclosure confirm-disclosure"{" open" if open_now else ""}>'
        f"<summary>{_esc(summary)}</summary>"
        f'<div class="confirm"><h3>{_esc(title)}</h3><p>{_esc(body)}</p>'
        f'<div class="btn-row">'
        f'<form hx-post="{target}" {_HXH} hx-target="#{area}" hx-swap="outerHTML" '
        f'class="reset-form"><button class="{action_class}" type="submit">'
        f"{_esc(action)}</button></form>"
        f'<a class="btn ghost" href="/sources">{_esc(cancel)}</a>'
        "</div></div></details>")


def _delete_form(target: str, label: str) -> str:
    """An upload's delete: a quiet destructive button (the native confirm
    carries the consequence — unchanged from R2)."""
    return (f'<form hx-post="{target}" {_HXH} hx-target="#uploads-area" '
            f'hx-swap="outerHTML" '
            f'hx-confirm="{t("sources.upload_delete_confirm")}">'
            f'<button class="btn upload-delete" type="submit">{_esc(label)}</button></form>')


def _files_count(n: int) -> str:
    return t("sources.file_one") if n == 1 else tf("sources.files_count", count=str(int(n)))


def _drive_card(data_dir: pathlib.Path) -> str:
    """The Google Drive section (D3): the synced Drive for desktop folder is
    the default, zero-setup way in; the direct connection appears only when
    the owner configured an OAuth client (A25). Detected paths and connection
    details live behind disclosures (PERSONALITY §8/§9 — never the default
    view)."""
    from folderchat.drive import detect_synced_drive_folders

    detected = detect_synced_drive_folders()
    det_html = ""
    if detected:
        paths = "".join(f'<li><code class="path" data-dyn>{_esc(str(p))}</code></li>'
                        for p in detected)
        det_html = (f'<details class="disclosure source-files" id="drive-found">'
                    f'<summary>{t("sources.drive_found_summary")}</summary>'
                    f'<div class="disclosure-body"><ul>{paths}</ul></div></details>')
    connect_html = ""
    try:
        from folderchat.drive import load_client_secrets

        configured = load_client_secrets() is not None
    except Exception:  # noqa: BLE001 — a bad config path must not break the page
        configured = False
    if configured:
        connect_html = (
            f'<details class="disclosure"><summary>{t("sources.direct_heading")}</summary>'
            f'<div class="disclosure-body"><p>{t("sources.direct_body")}</p>'
            '<form hx-post="/drive/connect" ' + _HXH +
            ' hx-target="#drive-area" hx-swap="outerHTML">'
            f'<button class="btn ghost" type="submit">{t("sources.direct_signin")}</button>'
            "</form></div></details>")
    return (
        '<section class="card" id="drive-area"><h2>'
        + t("sources.drive_heading")
        + "</h2><p>"
        + t("sources.drive_body")
        + "</p>"
        f"{det_html}"
        '<form hx-post="/drive/add-synced" ' + _HXH +
        ' hx-target="#drive-area" hx-swap="outerHTML">'
        '<input type="text" name="path" '
        f'placeholder="{t("sources.drive_path_label")}" '
        f'aria-label="{t("sources.drive_path_label")}">'
        f'<button class="btn primary" type="submit">{t("sources.drive_add")}</button></form>'
        f"{connect_html}"
        "</section>")


def _drive_files_details(conn: Any, sid: int, listed_count: int) -> str:
    """The per-file listing for a Drive source, behind a disclosure: indexed
    files, listed files with their plain reasons, the Drive link built from a
    shortcut's id. The untrusted email never appears."""
    rows = conn.execute(
        "SELECT relpath, status, skip_reason, drive_link, "
        "(SELECT COUNT(*) FROM chunks WHERE file_id=files.id) FROM files "
        "WHERE source_id=? ORDER BY relpath LIMIT 200", (sid,)).fetchall()
    items = []
    for rel, status, reason, link, _chunks in rows:
        if status == "indexed":
            items.append(f'<li><span data-dyn>{_esc(rel)}</span></li>')
        else:
            link_html = (f' — <a href="{_esc(link)}" rel="noopener">'
                         f'{t("viewer.open_in_drive")}</a>') if link else ""
            items.append(f'<li><span data-dyn>{_esc(rel)}</span> — '
                         f'<span data-dyn>{_esc(reason or "not readable")}</span>{link_html}</li>')
    hidden = listed_count - len(rows) if listed_count > len(rows) else 0
    more = f"<li>{tf('sources.and_more', count=str(hidden))}</li>" if hidden > 0 else ""
    if not items:
        return ""
    return (f'<details class="disclosure drive-files source-files"><summary>'
            f'{t("sources.files_summary")}</summary>'
            f'<div class="disclosure-body"><ul>{"".join(items)}{more}</ul></div></details>')


def _source_card(conn: Any, sid: int, kind: str, path: str, fcount: int,
                 lcount: int, synced_at: Any) -> str:
    """One source as a calm card: friendly name, file count, the Drive sync
    line, the quiet actions. Full paths and per-file details live behind a
    disclosure (PERSONALITY §8)."""
    name = _esc(_source_display(kind, path))
    head = (f'<div class="source-head"><h3 data-dyn>{name}</h3>'
            f'<span class="badge">{_files_count(fcount)}</span></div>')
    status_html = ""
    if kind in ("drive_synced", "drive_direct"):
        when = (tf("sources.last_synced", when=str(synced_at)) if synced_at
                else t("sources.never_synced"))
        status_html = (
            f'<div class="sync-status"><span data-dyn>{_esc(when)}</span></div>'
            + '<form hx-post="/drive/sync" ' + _HXH +
            ' hx-target="#sources-area" hx-swap="outerHTML">'
            f'<button class="btn ghost" type="submit">{t("sources.sync")}</button></form>'
            + (f'<p class="note">{tf("sources.listed_only", count=str(int(lcount)))}</p>'
               if lcount else "")
            + _drive_files_details(conn, int(sid), int(lcount)))
    action = ""
    if kind in ("folder", "drive_synced"):
        action = _confirm_details(t("sources.remove"),
                                  t("sources.remove_title"), t("sources.remove_body"),
                                  t("sources.remove_confirm"), t("sources.remove_cancel"),
                                  f"/sources/{sid}/remove", "sources-area")
    elif kind == "drive_direct":
        action = _confirm_details(t("sources.disconnect"),
                                  t("sources.disconnect_title"), t("sources.disconnect_body"),
                                  t("sources.remove_confirm"), t("sources.remove_cancel"),
                                  f"/sources/{sid}/remove", "sources-area")
    path_html = (f'<details class="disclosure source-files"><summary>'
                 f'{t("viewer.where_summary")}</summary>'
                 f'<div class="disclosure-body"><p><code class="path" data-dyn>'
                 f'{_esc(str(path))}</code></p></div></details>')
    return (f'<div class="source-card" data-source="{int(sid)}">{head}{status_html}'
            f'{path_html}<div class="source-actions">{action}</div></div>')


def _uploads_list(conn: Any) -> str:
    """The uploaded files list (both the /upload screen and the sources page
    render it): each file with its quiet delete."""
    items = []
    for sid, in conn.execute("SELECT id FROM sources WHERE kind='uploads'").fetchall():
        for fid, rel, reason, ccount in conn.execute(
                "SELECT id, relpath, skip_reason, "
                "(SELECT COUNT(*) FROM chunks WHERE file_id=files.id) FROM files "
                "WHERE source_id=? ORDER BY id DESC", (sid,)).fetchall():
            note = f" — {_esc(reason)}" if reason else ""
            items.append(f'<li class="upload-file" data-file="{fid}">'
                         f"<span data-dyn>{_esc(rel)} ({_files_count(int(ccount))}{note})</span>"
                         + _delete_form(f"/uploads/{fid}/delete", t("sources.upload_delete"))
                         + "</li>")
    if not items:
        return f'<p class="note">{t("upload.no_uploads")}</p>'
    return f'<h3>{t("sources.uploads_heading")}</h3><ul>{"".join(items)}</ul>'


def _sources_fragment(data_dir: pathlib.Path) -> str:
    conn = db.open_db(data_dir)
    try:
        rows = conn.execute(
            "SELECT id, kind, path, file_count, synced_at FROM sources "
            "WHERE kind != 'uploads' ORDER BY kind DESC, id").fetchall()
        parts: list[str] = ['<section class="card" id="sources-area">']
        if not rows:
            parts.append(f'<div class="empty-state"><h2>{t("sources.empty_title")}</h2>'
                          f'<p>{t("sources.empty_body")}</p>'
                          f'<a class="btn" href="#drive-area">{t("sources.empty_action")}'
                          "</a></div>")
        else:
            parts.append(f'<h2>{t("sources.your_folders")}</h2>')
        for sid, kind, path, fcount, synced_at in rows:
            listed = conn.execute(
                "SELECT COUNT(*) FROM files WHERE source_id=?", (int(sid),)).fetchone()
            parts.append(_source_card(conn, int(sid), str(kind), str(path),
                                      int(fcount), int(listed[0]) if listed else 0,
                                      synced_at))
        uploads = conn.execute(
            "SELECT COUNT(*) FROM files f JOIN sources s ON f.source_id=s.id "
            "WHERE s.kind='uploads'").fetchone()
        if uploads and int(uploads[0]):
            parts.append(_uploads_list(conn))
        parts.append("</section>")
        return "".join(parts)
    finally:
        conn.close()


def _sources_fragment_flash(data_dir: pathlib.Path, flash: str, kind: str = "ok") -> str:
    flash_html = (f'<div class="flash {kind}" '
                  f'role="{"alert" if kind == "error" else "status"}">{_esc(flash)}</div>')
    return flash_html + _sources_fragment(data_dir)


def _drive_card_flash(data_dir: pathlib.Path, flash: str, kind: str = "ok") -> str:
    flash_html = (f'<div class="flash {kind}" '
                  f'role="{"alert" if kind == "error" else "status"}">{_esc(flash)}</div>')
    return _page(t("sources.heading"),
                 flash_html + _drive_card(data_dir) + _sources_fragment(data_dir),
                 current="sources")


def _settings_fragment(data_dir: pathlib.Path, flash: str = "", flash_kind: str = "ok") -> str:
    """The settings screen body: language and theme first (PERSONALITY §8);
    the one destructive action behind its disclosure + confirm."""
    langs_html = ""
    try:
        from folderchat.config import load_languages

        langs = load_languages()
        enabled = [str(e["name"]) for _c, e in sorted(langs.languages.items()) if e["enabled"]]
        refused = [str(e["name"]) for _c, e in sorted(langs.languages.items()) if not e["enabled"]]
        langs_html = f"<p>{tf('settings.answers_in', languages=', '.join(enabled))}</p>"
        for name in refused:
            langs_html += f"<p>{tf('settings.refused_line', language=name)}</p>"
    except Exception as e:  # noqa: BLE001 — a broken config must not kill the page
        _log_internal("language config unreadable", e)
    flash_html = (f'<div class="flash {flash_kind}" '
                  f'role="{"alert" if flash_kind == "error" else "status"}">{_esc(flash)}</div>'
                  if flash else "")
    danger = _confirm_details(
        t("settings.danger_summary"), t("settings.danger_title"), t("settings.danger_body"),
        t("settings.danger_confirm"), t("settings.danger_cancel"),
        "/reset", "settings-area", action_class="btn danger solid")
    return (
        f'<section class="card" id="settings-area">{flash_html}'
        f'<h2>{t("settings.language_heading")}</h2>{langs_html}'
        f'<h2>{t("settings.theme_heading")}</h2>'
        '<div class="btn-row">'
        f'<button class="btn ghost" type="button" data-theme-choice="light">'
        f'{t("settings.theme_use_light")}</button>'
        f'<button class="btn ghost" type="button" data-theme-choice="dark">'
        f'{t("settings.theme_use_dark")}</button>'
        f'<button class="btn ghost" type="button" data-theme-choice="system">'
        f'{t("settings.theme_follow")}</button>'
        "</div>"
        f'<h2>{t("settings.danger_summary")}</h2>'
        f"{danger}"
        "</section>")


def _uploads_fragment(data_dir: pathlib.Path, flash: str = "", flash_kind: str = "ok") -> str:
    """The upload screen body: the drop zone first, the size/format line
    behind its one-line disclosure, then the uploaded files."""
    conn = db.open_db(data_dir)
    try:
        uploads = _uploads_list(conn)
    finally:
        conn.close()
    try:
        limits = load_limits()
        mb = str(limits.max_file_mb)
    except ConfigError:
        mb = "?"
    flash_html = (f'<div class="flash {flash_kind} upload-flash" '
                  f'role="{"alert" if flash_kind == "error" else "status"}">{_esc(flash)}</div>'
                  if flash else "")
    return (
        '<section class="card" id="uploads-area">'
        f"<h1>{t('upload.heading')}</h1>"
        f"<p>{t('upload.lead')}</p>"
        f"{flash_html}"
        f'<form id="upload-form" hx-post="/upload" hx-encoding="multipart/form-data" '
        f'{_HXH} hx-target="#uploads-area" hx-swap="outerHTML">'
        '<div class="dropzone">'
        f'<span class="note">{t("upload.drop")}</span>'
        '<input id="upload-input" type="file" name="file" '
        'accept=".pdf,.docx,.md,.markdown,.txt,.html,.htm" required '
        f'aria-label="{t("upload.choose")}">'
        "</div>"
        f'<details class="disclosure"><summary>{t("upload.formats_summary")}</summary>'
        f'<div class="disclosure-body"><p>{tf("upload.formats_line", mb=mb)}</p></div></details>'
        f'<button id="upload-btn" class="btn primary" type="submit">{t("upload.upload")}</button>'
        "</form>"
        f"{uploads}"
        "</section>")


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
    meta += f" &middot; <span data-dyn>{_esc(_source_display(kind, src_path))}</span>"
    cards = []
    for sib_id, sib_text, sib_page, sib_heading in siblings:
        cls = "chunk cited" if sib_id == chunk_id else "chunk"
        ident = 'id="cited"' if sib_id == chunk_id else ""
        anchor = f", p. {int(sib_page)}" if sib_page is not None else (
            f" — {_esc(sib_heading)}" if sib_heading else "")
        cards.append(f'<div class="{cls}" {ident}>'
                     f'<a class="cite-link" data-dyn href="/view/{sib_id}">'
                     f"[{_esc(relpath)}{_esc(anchor)}]</a>{_esc(sib_text)}</div>")
    # where this file lives + the Drive link: details, never the default view
    where_items: list[str] = []
    if kind in ("drive_synced", "drive_direct") and row_drive_location:
        where_items.append(f"<p>{t('viewer.synced_where')}</p><p><code class=\"path\" "
                           f"data-dyn>{_esc(str(row_drive_location))}</code></p>")
    elif kind in ("drive_synced", "drive_direct"):
        where_items.append(f"<p>{t('viewer.synced_where')}</p>")
    else:
        where_items.append(f"<p>{t('viewer.local_where')}</p><p><code class=\"path\" "
                           f"data-dyn>{_esc(f'{src_path}/{relpath}')}</code></p>")
    open_in_drive = ""
    if row_drive_link:
        open_in_drive = ('<p><a class="btn" href="' + _esc(str(row_drive_link))
                         + f'" rel="noopener">{t("viewer.open_in_drive")}</a> '
                         f'<span class="note">{t("viewer.drive_permission")}</span></p>')
    body = (f'<h1>{t("viewer.heading")}</h1>'
            f'<p class="viewer-meta" data-dyn>{meta}</p>'
            f'<p><a class="btn" href="/">{t("viewer.back")}</a></p>'
            + "".join(cards)
            + open_in_drive
            + f'<details class="disclosure"><summary>{t("viewer.where_summary")}</summary>'
            + '<div class="disclosure-body">' + "".join(where_items) + "</div></details>")
    return _page(t("viewer.heading"), body)


def _refusal_page(title: str, body_html: str, status: int = 403) -> HTMLResponse:
    return HTMLResponse(_page(title, body_html, head_extra=_REFUSAL_STYLE),
                         status_code=status)


# --------------------------------------------------------------------------
# the app
# --------------------------------------------------------------------------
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

    # A37: the `?ui-state=` / `?ui-theme=` hook exists ONLY in test/dev builds
    # (FOLDERCHAT_UI_STATES=1); production builds never read the parameters
    # (test_personality_static asserts both the behaviour and the source).
    ui_states_enabled = os.environ.get(_UI_STATES_ENV) == "1"

    def _ui_state(request: Request, screen_id: str) -> HTMLResponse | None:
        """Render a canned state when (and only when) the test-build hook is
        enabled and the request names a state uistates.py knows."""
        if not ui_states_enabled:
            return None
        state = request.query_params.get("ui-state", "")
        if not state:
            return None
        from folderchat import uistates  # lazy: the hook is absent in prod builds

        theme = request.query_params.get("ui-theme", "")
        return uistates.render(screen_id, state, theme=theme,
                               data_dir=settings.data_dir)

    @app.middleware("http")
    async def _guard(request: Request, call_next: Callable[[Request], Any]) -> Any:
        if settings.lan:
            tok = request.query_params.get("token") or request.cookies.get("fc_lan")
            if tok != settings.token:
                return _refusal_page(
                    t("gate.token_title"),
                    f'<div class="not-found"><h1>{t("gate.token_title")}</h1>'
                    f'<p>{t("gate.token_body")}</p></div>')
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if request.headers.get("X-Folderchat") != "1":
                return _refusal_page(
                    t("gate.csrf_title"),
                    f'<div class="not-found"><h1>{t("gate.csrf_title")}</h1>'
                    f'<p>{t("gate.csrf_body")}</p></div>')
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
        canned = _ui_state(request, "ask")
        if canned is not None:
            return canned
        restored = ""
        cid = request.cookies.get("fc_cid", "")
        if cid:
            conv = conv_store.get(cid)
            if conv is not None:
                restored = _restored_thread(conv)
        return HTMLResponse(_page(t("ask.heading"), _conv_root_html(restored=restored),
                                  current="ask"))

    @app.get("/healthz")
    def healthz() -> PlainTextResponse:
        return PlainTextResponse("ok")

    @app.get("/upload", response_class=HTMLResponse)
    def upload_screen(request: Request) -> HTMLResponse:
        """The upload screen (its own page since round 3 — the ask page is the
        question box and the answer, nothing else)."""
        canned = _ui_state(request, "upload")
        if canned is not None:
            return canned
        return HTMLResponse(_page(t("upload.heading"), _uploads_fragment(settings.data_dir),
                                  current="upload"))

    @app.get("/settings", response_class=HTMLResponse)
    def settings_screen(request: Request) -> HTMLResponse:
        """The settings screen: language and theme first; Clear all data
        behind its disclosure."""
        canned = _ui_state(request, "settings")
        if canned is not None:
            return canned
        return HTMLResponse(_page(t("settings.heading"),
                                  f'<h1>{t("settings.heading")}</h1>'
                                  + _settings_fragment(settings.data_dir),
                                  current="settings"))

    @app.get("/sources", response_class=HTMLResponse)
    def sources(request: Request) -> HTMLResponse:
        canned = _ui_state(request, "sources")
        if canned is not None:
            return canned
        return HTMLResponse(_page(t("sources.heading"),
                                  f'<h1>{t("sources.heading")}</h1>'
                                  + _drive_card(settings.data_dir)
                                  + _sources_fragment(settings.data_dir),
                                  current="sources"))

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
        return HTMLResponse(_sources_fragment_flash(
            settings.data_dir, t("sources.confirm_flash"), "ok"))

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
                return fail(t("sources.drive_not_found"))
            folder = str(found[0])
        try:
            limits = load_limits()
        except ConfigError as e:
            _log_internal("configuration refused", e)
            return fail(t("gate.broken_body"))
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
            _log_internal("could not add the synced folder", e)
            return fail(t("gate.broken_body"))
        except Exception as e:  # noqa: BLE001 — a refused add is a visible flash, never a crash
            _log_internal("could not add the synced folder", f"{type(e).__name__}: {e}")
            return fail(t("gate.broken_body"))
        flash = (tf("sources.drive_added", count=str(report.indexed)) if report.indexed
                 else t("sources.drive_added_none"))
        return HTMLResponse(_drive_card_flash(settings.data_dir, flash, "ok"))

    @app.post("/drive/sync", response_class=HTMLResponse)
    def drive_sync() -> HTMLResponse:
        """Incremental sync of every Drive source from the UI (A13/A14)."""
        import pathlib

        from folderchat import drive
        from folderchat.config import data_dir, load_limits

        try:
            limits = load_limits()
        except ConfigError as e:
            _log_internal("configuration refused", e)
            return HTMLResponse(_sources_fragment_flash(
                settings.data_dir, t("gate.broken_body"), "error"))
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
                    _log_internal("drive sync failed", e)
                    failed = True
        finally:
            conn.close()
        if failed:
            flash = t("sources.sync_failed")
        else:
            flash = tf("sources.sync_done", details="; ".join(notes))
        return HTMLResponse(_sources_fragment_flash(settings.data_dir, flash,
                                                    "error" if failed else "ok"))

    @app.post("/drive/connect", response_class=HTMLResponse)
    def drive_connect() -> HTMLResponse:
        """(b) The optional direct connection. WITHOUT the owner's OAuth client
        config this is refused (A25) — the synced folder is the default way in.
        The refusal never names env vars or setup files (PERSONALITY §9)."""
        from folderchat import drive

        try:
            configured = drive.load_client_secrets() is not None
        except drive.DriveUnavailable as e:
            configured = False
            _log_internal("client config unreadable", e)
        if not configured:
            return _refusal_page(
                t("gate.direct_title"),
                f'<div class="not-found"><h1>{t("gate.direct_title")}</h1>'
                f'<p>{t("gate.direct_body")}</p></div>')
        account_holder: dict[str, str] = {}

        def run_flow() -> None:
            try:
                account_holder["account"] = drive.run_connect_flow(None)
            except Exception as e:  # noqa: BLE001 — the flow page reports the failure
                account_holder["account"] = ""
                _log_internal("the direct connect flow failed", e)

        import threading

        threading.Thread(target=run_flow, daemon=True).start()
        return HTMLResponse(_page(
            t("sources.direct_started_title"),
            f'<div class="card"><h2>{t("sources.direct_started_title")}</h2>'
            f'<p>{t("sources.direct_started_body")}</p></div>'))

    @app.post("/reset", response_class=HTMLResponse)
    def reset() -> HTMLResponse:
        """A23/D13: clear everything the app has stored (index, uploads, temp
        files, keyring tokens); model files are kept. R2/A29: the conversation
        memory goes too — the in-process sessions AND the spool (reset removes
        the whole tmp/ tree). The form lives on the settings screen."""
        from folderchat import drive

        conv_store.wipe_all()
        drive.reset_everything(models=False)
        return HTMLResponse(_settings_fragment(settings.data_dir,
                                               flash=t("sources.reset_done"), flash_kind="ok"))

    @app.get("/ask", response_class=HTMLResponse)
    def ask(q: str = "", mode: str = "auto", cid: str = "") -> HTMLResponse:
        """One ask = one thread turn (R2, issue #110). The follow-up is
        resolved against the conversation BEFORE retrieval (both answer styles:
        the stream URL below always carries the resolved standalone question);
        the user turn is remembered immediately, the assistant turn when its
        stream completes (idempotent per nonce)."""
        try:
            limits = load_limits()
        except ConfigError as e:
            _log_internal("configuration refused", e)
            return HTMLResponse(
                f'<div class="flash error">{t("gate.broken_body")}</div>', status_code=500)
        if len(q) > limits.max_question_chars:
            return HTMLResponse(
                f'<div class="flash error">{t("ask.too_long")}</div>')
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
            _log_internal("configuration refused", e)
            return PlainTextResponse(t("gate.broken_body"), status_code=500)
        if len(q) > limits.max_question_chars:
            return PlainTextResponse(t("ask.too_long"), status_code=422)
        gen: Iterator[str]
        # A17: the language gate runs before any answer is attempted. An enabled
        # language streams normally; anything else streams the plain-sentence
        # refusal + quotes (the SLM is never silently attempted for a language
        # it has not been measured in). The raw notice is logged, not shown.
        try:
            from folderchat.config import load_languages
            from folderchat.langs import language_gate

            gate = language_gate(q, load_languages())
        except ConfigError as e:
            _log_internal("configuration refused", e)
            return PlainTextResponse(t("gate.broken_body"), status_code=500)
        # R2: the bounded conversation window (the current ask's own turn is
        # excluded — the resolved question is already in the prompt's query
        # section) and the assistant-turn recording (idempotent per nonce).
        conv = conv_store.get(cid) if cid else None
        history = conv_store.window(cid, exclude_nonce=nonce) if conv else None

        def remember(share: str, cites: list[dict[str, Any]]) -> None:
            _remember_assistant(conv_store, cid, nonce, mode, share, cites)

        if not gate.supported:
            name = ""
            try:
                from folderchat.config import load_languages

                name = str(load_languages().languages[gate.language]["name"])
            except Exception:  # noqa: BLE001 — the refusal must not crash
                pass
            gen = _stream_unsupported(settings.data_dir, q, limits, gate.notice, name,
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
        flash = t("ask.end_flash") if ended else t("ask.end_flash_none")
        # a FRAGMENT, not a page: the end form is an htmx outerHTML swap of
        # #conv-root — a full _page() here nests a second chrome (duplicate
        # #theme-toggle, #main, skip link) into the live page (the R2-conv
        # behaviour, regressed in the R3 rebuild and caught by the R2 suites)
        response = HTMLResponse(_conv_root_html(flash=flash))
        response.headers.append("Set-Cookie",
                               "fc_cid=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")
        return response

    @app.get("/view/{chunk_id}", response_class=HTMLResponse)
    def view(chunk_id: int, request: Request) -> HTMLResponse:
        canned = _ui_state(request, "viewer")
        if canned is not None:
            return canned
        conn = db.open_db(settings.data_dir)
        try:
            row = conn.execute(
                "SELECT c.id, c.text, c.page, c.heading, c.ord, f.relpath, s.path, s.kind, "
                "c.file_id, f.drive_link, f.drive_location FROM chunks c "
                "JOIN files f ON c.file_id=f.id "
                "JOIN sources s ON f.source_id=s.id WHERE c.id=?", (chunk_id,)).fetchone()
            if row is None:
                return HTMLResponse(_page(
                    t("viewer.not_found_title"),
                    f'<div class="not-found"><h1>{t("viewer.not_found_title")}</h1>'
                    f'<p>{t("viewer.not_found_body")}</p></div>'), status_code=404)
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
        worker threadpool, so the embedding pass never blocks the event loop.
        Refusals are plain sentences; the raw reason goes to the log."""
        from folderchat.indexer import ensure_source, index_file
        from folderchat.ingest import SUPPORTED_EXTENSIONS

        try:
            limits = load_limits()
        except ConfigError as e:
            _log_internal("configuration refused", e)
            return HTMLResponse(_uploads_fragment(
                settings.data_dir, flash=t("gate.broken_body"), flash_kind="error"))
        name = pathlib.PurePosixPath(file.filename or "upload").name
        raw = file.file.read()
        ext = pathlib.PurePosixPath(name).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            return HTMLResponse(_uploads_fragment(
                settings.data_dir,
                flash=tf("upload.refused_ext", mb=str(limits.max_file_mb),
                         ext=ext or "this file"),
                flash_kind="error"))
        if len(raw) > limits.max_file_bytes:
            _log_internal("upload too large", f"{len(raw)} > {limits.max_file_bytes}")
            return HTMLResponse(_uploads_fragment(
                settings.data_dir,
                flash=tf("upload.refused_format", mb=str(limits.max_file_mb)),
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
            _log_internal("the upload would not open", f"{type(e).__name__}: {e}")
            return HTMLResponse(_uploads_fragment(
                settings.data_dir, flash=t("states.error.title"), flash_kind="error"))
        if res["status"] != "indexed":
            target.unlink(missing_ok=True)
            _log_internal("the upload was refused", res["reason"])
            return HTMLResponse(_uploads_fragment(
                settings.data_dir,
                flash=t("states.error.title"),
                flash_kind="error"))
        return HTMLResponse(_uploads_fragment(
            settings.data_dir,
            flash=tf("upload.added", name=target.name)))

    @app.post("/uploads/{fid}/delete", response_class=HTMLResponse)
    def delete_upload(fid: int) -> HTMLResponse:
        conn = db.open_db(settings.data_dir)
        try:
            row = conn.execute(
                "SELECT f.relpath, s.kind FROM files f JOIN sources s ON f.source_id=s.id "
                "WHERE f.id=?", (fid,)).fetchone()
            if row is None or row[1] != "uploads":
                return HTMLResponse(_uploads_fragment(
                    settings.data_dir, flash=t("states.error.title"), flash_kind="error"))
            db.delete_file(conn, fid)
            (settings.data_dir / "uploads" / str(row[0])).unlink(missing_ok=True)
        finally:
            conn.close()
        return HTMLResponse(_uploads_fragment(settings.data_dir))

    return app
