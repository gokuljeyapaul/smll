"""The `?ui-state=` hook (S9, issue #118, A36/A37): the test-build renderer
behind every state docs/personality.json lists for each screen.

Only reachable when the server runs with FOLDERCHAT_UI_STATES=1 (webapp checks
the env var per request and imports this module lazily — the hook is ABSENT in
production builds; tests/unit/test_personality_static.py asserts both the
behaviour and the source). The states render through the SAME builders the
real screens use (webapp._page, _conv_root_html, _final_block, _quote_block,
_uploads_fragment, _settings_fragment, _viewer_page, _confirm_details), over
deterministic demo data — so ui-validate measures the real DOM shape, not a
parallel mock. Data the real flow would load from the index is synthetic and
marked data-dyn (user content), exactly like the live pages mark it.
"""
from __future__ import annotations

import pathlib

from fastapi.responses import HTMLResponse

from folderchat.share import render_share_text
from folderchat.uicopy import t, tf

# ---------------------------------------------------------------------------
# the demo corpus (deterministic, synthetic; user content is data-dyn)
# ---------------------------------------------------------------------------
_Q = "What is the travel reimbursement limit?"
_ANSWER = "Travel is capped at $500 per trip."
_QUOTE = {"chunk_id": 21, "file": "travel_policy_2026.md", "page": 3, "heading": "",
          "text": "Travel is capped at $500 per trip, and receipts are required within 30 days."}
_OTHERS = [
    {"n": 2, "chunk_id": 22, "file": "expense_policy.md", "page": 2, "heading": "",
     "text": "Per diem is $61 inside the country and $74 elsewhere."},
    {"n": 3, "chunk_id": 23, "file": "travel_policy_2026.md", "page": 9, "heading": "",
     "text": "The written approval of the team lead is required before booking."},
]
_FOLDER = {"id": 4, "kind": "folder", "path": "/home/demo/Documents/Company policies",
           "name": "Company policies", "files": 12}
_DRIVE = {"id": 5, "kind": "drive_synced", "path": "/home/demo/Drive/GoogleDrive-demo@example.com",
           "name": "Google Drive (synced folder)", "files": 4}
_UPLOADS = [{"fid": 61, "rel": "notes.md", "files": 3}]
_VIEWER_ROW = (21, _QUOTE["text"], 3, "", 2, "travel_policy_2026.md",
               "/home/demo/Documents/Company policies", "folder", 1, None, None)
_VIEWER_SIBS = [(20, "Remote work falls under the same policy, effective January 2026.", 3, ""),
                (21, _QUOTE["text"], 3, ""),
                (22, "The written approval of the team lead is required before booking.", 3, "")]


def _share_text() -> str:
    numbered = [{**_QUOTE, "n": 1, "quote": _QUOTE["text"], "abs_path":
                 f"{_FOLDER['path']}/{_QUOTE['file']}"}]
    return render_share_text(_Q, [_ANSWER], numbered)


def _user_msg(q: str) -> str:
    return f'<article class="turn"><div class="msg user"><p data-dyn>{q}</p></div>'


def _assistant(body: str) -> str:
    return f'<div class="msg assistant">{body}</div></article>'


# ---------------------------------------------------------------------------
# the ask screen's states
# ---------------------------------------------------------------------------
def _ask_result_turn() -> str:
    from folderchat import webapp

    cites = "".join(webapp._citation_li({"n": o["n"], "file": o["file"], "page": o["page"],
                                         "heading": o["heading"], "chunk_id": o["chunk_id"]})
                    for o in _OTHERS)
    extra = (f'<p class="answer" data-dyn>{_ANSWER}</p>'
             + webapp._quote_block(1, _QUOTE))
    final = webapp._final_block(
        _share_text(),
        citations_html=(f'<h3 class="note">{t("ask.sources_label")}</h3>'
                        f'<ul class="citations-list">{cites}</ul>'),
        extra_html=extra)
    return _user_msg(_Q) + _assistant(final)


def _ask_screen(state: str, theme: str, data_dir: pathlib.Path) -> HTMLResponse:
    from folderchat import webapp

    restored = ""
    if state == "empty":
        body = webapp._conv_root_html()
    elif state == "loading":
        body = (webapp._conv_root_html()
                + '<div id="answer-area" class="thread" aria-live="polite">'
                + _user_msg(_Q)
                + _assistant(f'<p class="status">{t("states.loading.title")}</p>')
                + "</div>")
        body = body.replace('<div id="answer-area" class="thread" aria-live="polite"></div>',
                            "", 1)
    elif state == "result":
        restored = _ask_result_turn()
        body = webapp._conv_root_html(restored=restored)
    elif state == "full":
        earlier = (_user_msg("and what about the 2024 one?")
                   + _assistant('<div class="result-block">'
                                '<ul class="citations-list"><li><a class="cite-link" data-dyn '
                                'href="/view/21">[1] travel_policy_2024_archived.md, p. 4</a>'
                                '</li></ul>'
                                '<pre class="share-text" hidden>The 2024 limit was $400.'
                                '</pre></div>'))
        restored = earlier.replace("<article class=\"turn\">",
                                   '<article class="turn restored">', 1)
        body = webapp._conv_root_html(restored=restored + _ask_result_turn())
    elif state == "not_found":
        block = webapp._not_found_block()
        body = webapp._conv_root_html(restored=_user_msg(_Q) + _assistant(block))
    elif state == "error":
        from folderchat import webapp

        block = (f'<div class="not-found"><h2>{t("states.error.title")}</h2>'
                 f'<p>{t("states.error.body")}</p>'
                 f'<a class="btn" href="/">{t("states.error.action")}</a></div>')
        body = webapp._conv_root_html(restored=_user_msg(_Q) + _assistant(block))
    elif state == "offline":
        body = webapp._page(t("ask.heading"), webapp._conv_root_html(),
                            current="ask", ui_state=state, ui_theme=theme).replace(
            '<div id="offline-banner" role="status" hidden>',
            '<div id="offline-banner" role="status">')
        return HTMLResponse(body)
    else:
        return _unknown(state, "ask")
    return HTMLResponse(webapp._page(t("ask.heading"), body, current="ask",
                                      ui_state=state, ui_theme=theme))


# ---------------------------------------------------------------------------
# the sources screen's states (canned: the list state is synthetic data in the
# real DOM shape — the empty state IS the real fragment on an empty index)
# ---------------------------------------------------------------------------
def _sources_list(confirm_open: bool, with_uploads: bool = True) -> str:
    from folderchat import webapp

    def card(src: dict[str, object]) -> str:
        confirm = webapp._confirm_details(
            t("sources.remove"), t("sources.remove_title"), t("sources.remove_body"),
            t("sources.remove_confirm"), t("sources.remove_cancel"),
            f"/sources/{src['id']}/remove", "sources-area",
            open_now=bool(confirm_open) and src["id"] == _FOLDER["id"])
        status = ""
        if src["kind"] == "drive_synced":
            status = (f'<div class="sync-status"><span data-dyn>'
                      f'{tf("sources.last_synced", when="today at 09:14")}</span></div>'
                      '<form hx-post="/drive/sync" hx-headers=\'{"X-Folderchat":"1"}\' '
                      'hx-target="#sources-area" hx-swap="outerHTML">'
                      f'<button class="btn ghost" type="submit">{t("sources.sync")}</button></form>'
                      + f'<details class="disclosure source-files"><summary>'
                      f'{t("sources.files_summary")}</summary><div class="disclosure-body"><ul>'
                      f'<li><span data-dyn>expense_policy.md</span></li>'
                      f'</ul></div></details>')
        # the confirm state demonstrates the confirm; its page stays within the
        # height budget without the extra where-disclosure row
        where = ("" if (confirm_open and src["id"] == _FOLDER["id"]) else
                 (f'<details class="disclosure source-files"><summary>'
                  f'{t("viewer.where_summary")}</summary>'
                  f'<div class="disclosure-body"><p><code class="path" data-dyn>'
                  f'{src["path"]}</code></p></div></details>'))
        return (f'<div class="source-card" data-source="{src["id"]}">'
                f'<div class="source-head"><h3 data-dyn>{src["name"]}</h3>'
                f'<span class="badge">{tf("sources.files_count", count=str(src["files"]))}'
                f'</span></div>{status}{where}'
                f'<div class="source-actions">{confirm}</div></div>')

    uploads = (f'<h3>{t("sources.uploads_heading")}</h3><ul>'
               + "".join(
                   f'<li class="upload-file" data-file="{u["fid"]}">'
                   f'<span data-dyn>{u["rel"]} '
                   f'({tf("sources.files_count", count=str(u["files"]))})</span>'
                   + webapp._delete_form(f'/uploads/{u["fid"]}/delete',
                                         t("sources.upload_delete"))
                   + "</li>" for u in _UPLOADS)
               + "</ul>")
    cards = card(_FOLDER) + card(_DRIVE)
    return ('<section class="card" id="sources-area">'
            f'<h2>{t("sources.your_folders")}</h2>'
            + cards + (uploads if with_uploads else "") + "</section>")


def _sources_screen(state: str, theme: str, data_dir: pathlib.Path) -> HTMLResponse:
    from folderchat import webapp

    h1 = f'<h1>{t("sources.heading")}</h1>'
    if state == "empty":
        body = h1 + webapp._drive_card(data_dir) + webapp._sources_fragment(data_dir)
    elif state == "list":
        body = h1 + webapp._drive_card(data_dir) + _sources_list(confirm_open=False)
    elif state == "error":
        body = h1 + webapp._drive_card(data_dir) + webapp._sources_fragment_flash(
            data_dir, t("sources.sync_failed"), "error")
    elif state == "confirm_destructive":
        body = h1 + webapp._drive_card(data_dir) + _sources_list(confirm_open=True, with_uploads=False)
    else:
        return _unknown(state, "sources")
    return HTMLResponse(webapp._page(t("sources.heading"), body, current="sources",
                                     ui_state=state, ui_theme=theme))


# ---------------------------------------------------------------------------
# the viewer screen's states (the real _viewer_page over synthetic rows)
# ---------------------------------------------------------------------------
def _viewer_screen(state: str, theme: str, data_dir: pathlib.Path) -> HTMLResponse:
    from folderchat import webapp

    if state == "page":
        return HTMLResponse(webapp._page(t("viewer.heading"), _viewer_body(),
                                        ui_state=state, ui_theme=theme))
    if state == "not_found":
        body = (f'<div class="not-found"><h1>{t("viewer.not_found_title")}</h1>'
                f'<p>{t("viewer.not_found_body")}</p></div>')
        return HTMLResponse(webapp._page(t("viewer.not_found_title"), body,
                                        ui_state=state, ui_theme=theme))
    return _unknown(state, "viewer")


def _viewer_body() -> str:
    """_viewer_page renders a full _page; for the state we reuse it and strip
    to its <main> body (the state's own _page carries the markers)."""
    from folderchat import webapp

    full = webapp._viewer_page(_VIEWER_ROW, _VIEWER_SIBS)
    start = full.index('<main id="main" tabindex="-1">') + len('<main id="main" tabindex="-1">')
    end = full.index("</main>")
    return full[start:end]


# ---------------------------------------------------------------------------
# the upload screen's states (the REAL fragment on the test data dir + flashes)
# ---------------------------------------------------------------------------
def _upload_screen(state: str, theme: str, data_dir: pathlib.Path) -> HTMLResponse:
    from folderchat import webapp

    if state == "empty":
        body = webapp._uploads_fragment(data_dir)
    elif state == "uploading":
        body = webapp._uploads_fragment(data_dir)
        body = body.replace(f'<button id="upload-btn" class="btn primary" type="submit">'
                            f'{t("upload.upload")}</button>',
                            f'<p class="status">{t("upload.reading")}</p>'
                            f'<button id="upload-btn" class="btn primary" type="submit" '
                            f'disabled>{t("upload.upload")}</button>')
    elif state == "success":
        body = webapp._uploads_fragment(
            data_dir, flash=tf("upload.added", name="notes.md"))
    elif state == "error":
        body = webapp._uploads_fragment(
            data_dir,
            flash=tf("upload.refused_ext", mb="20", ext="notes.pdf"))
    else:
        return _unknown(state, "upload")
    return HTMLResponse(webapp._page(t("upload.heading"), body, current="upload",
                                      ui_state=state, ui_theme=theme))


# ---------------------------------------------------------------------------
# the settings screen's states (the REAL fragment; the confirm opens it)
# ---------------------------------------------------------------------------
def _settings_screen(state: str, theme: str, data_dir: pathlib.Path) -> HTMLResponse:
    from folderchat import webapp

    h1 = f'<h1>{t("settings.heading")}</h1>'
    if state == "default":
        body = h1 + webapp._settings_fragment(data_dir)
    elif state == "confirm_destructive":
        body = h1 + webapp._settings_fragment(data_dir)
        body = body.replace('class="disclosure confirm-disclosure">',
                            'class="disclosure confirm-disclosure" open>', 1)
    else:
        return _unknown(state, "settings")
    return HTMLResponse(webapp._page(t("settings.heading"), body, current="settings",
                                     ui_state=state, ui_theme=theme))


def _unknown(state: str, screen: str) -> HTMLResponse:
    """A state the personality does not list for this screen: 404, never a
    quiet fallback (the validator must see an honest miss)."""
    return HTMLResponse(f"unknown ui-state {state!r} for screen {screen!r}", status_code=404)


_RENDERERS = {
    "ask": _ask_screen,
    "sources": _sources_screen,
    "viewer": _viewer_screen,
    "upload": _upload_screen,
    "settings": _settings_screen,
}


def render(screen_id: str, state: str, theme: str = "",
           data_dir: pathlib.Path | None = None) -> HTMLResponse:
    """One canned state of one screen (the ?ui-state= hook, test builds only)."""
    if data_dir is None:
        data_dir = pathlib.Path(".") / ".cache" / "ui-states"
    handler = _RENDERERS.get(screen_id)
    if handler is None:
        return _unknown(state, screen_id)
    return handler(state, theme, data_dir)
