"""The share-text renderer (UC06, D4, A09/A10): plain text — the answer plus numbered
citations with their quoted spans and a link per source, annotated so a recipient
knows what each link needs:
  * local files    -> file:// path (+ page anchor) — flagged as opening only on
                      the machine running folderchat (A10);
  * Drive-linked   -> the webViewLink — flagged as needing Drive permission (A10).

Pure logic: no I/O, no app dependency, fully unit-testable (tests/unit/test_share.py).
"""
from __future__ import annotations

import re
from typing import Any

_LOCAL_NOTE = "local file — opens only on the machine running folderchat"
_DRIVE_NOTE = "Google Drive link — recipients need Drive permission to open it"
_DRIVE_LOCATION_NOTE = ("Google Drive file (readable location — the synced folder "
                        "has no link) — recipients need Drive permission to open it")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s)).strip()


def format_location(c: dict[str, Any]) -> str:
    """'travel_policy_2026.md — Remote work reimbursement, p. 3' style location.
    A synced Drive file uses its readable Drive location (D4/S2)."""
    if c.get("drive_location"):
        where = str(c["drive_location"])
        if c.get("page") is not None:
            where = f"{where}, p. {c['page']}"
        return where
    where = str(c.get("file") or "?")
    if c.get("page") is not None:
        where = f"{where}, p. {c['page']}"
    elif c.get("heading"):
        where = f"{where} — {c['heading']}"
    return where


def link_for(c: dict[str, Any]) -> tuple[str, str]:
    """(url, note) for one citation. A known Drive link wins (D4); a synced
    Drive file without a link uses its readable Drive location (D4/S2); local
    files get the machine-only file:// link."""
    drive = c.get("drive_link")
    if drive:
        return str(drive), _DRIVE_NOTE
    location = c.get("drive_location")
    if location:
        page = f", p. {c['page']}" if c.get("page") is not None else ""
        return f"{location}{page}", _DRIVE_LOCATION_NOTE
    abs_path = str(c.get("abs_path") or c.get("file") or "")
    anchor = f"#page={c['page']}" if c.get("page") is not None else ""
    return f"file://{abs_path}{anchor}", _LOCAL_NOTE


def render_share_text(question: str, answer_lines: list[str],
                      citations: list[dict[str, Any]]) -> str:
    """The exact plain text 'Share answer' produces (A09: the clipboard carries
    this, character for character; A10: the flag lines below)."""
    parts: list[str] = [f"Q: {_norm(question)}", ""]
    parts.extend(answer_lines)
    parts.append("")
    parts.append("Sources:")
    for c in sorted(citations, key=lambda x: x.get("n", 0)):
        url, note = link_for(c)
        parts.append(f'[{c.get("n", "?")}] "{_norm(str(c.get("quote", "")))}" — {format_location(c)}')
        parts.append(f"    {url} ({note})")
    has_local = any(not (c.get("drive_link") or c.get("drive_location")) for c in citations)
    has_drive = any(c.get("drive_link") or c.get("drive_location") for c in citations)
    notes: list[str] = []
    if has_local:
        notes.append("Local-file links open only on the computer that indexed these documents.")
    if has_drive:
        notes.append("Google Drive links require permission: recipients need access to the file to open them.")
    parts.append("")
    parts.append("--")
    parts.append("Answered by folderchat. Everything ran locally; nothing was uploaded.")
    parts.extend(notes)
    return "\n".join(parts)
