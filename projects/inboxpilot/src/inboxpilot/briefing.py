"""The daily briefing (UC13/A18): what needs you, deadlines, waiting-on - a
READ-ONLY surface over the stored, triaged mail (the synced store included).
Nothing here proposes, executes or sends anything (D4: every effect waits for
approval elsewhere); the briefing only reports, with every visible flag the
pipeline knows (hostile threads, unsupported languages, untriaged threads).

`briefing_data` is the structured form (CLI --json, the UI screen);
`briefing_text` is the shareable plain text (the CLI default, the UI's Share
button). The thread ids are the links: `inboxpilot thread <id>` in the CLI,
`/thread/<id>` in the UI."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from inboxpilot.config import OWNER_ADDR
from inboxpilot.langs import disabled_notice, enabled_languages, sender_language
from inboxpilot.store import Store


def _last_external_sender(store: Store, thread_id: int) -> str:
    """The last sender who is not the owner (who the user is replying to)."""
    for m in reversed(store.thread_messages(thread_id)):
        addr = m.sender_addr or ""
        if OWNER_ADDR.lower() not in addr.lower():
            return m.sender or addr or "(unknown sender)"
    return "(only your own messages)"


def _language_fields(store: Store, thread_id: int) -> dict[str, Any]:
    msgs = store.thread_messages(thread_id)
    lang = sender_language(msgs)
    unsupported = lang not in ("en", "und") and lang not in enabled_languages()
    return {"language": lang,
            "language_unsupported": unsupported,
            "language_notice": disabled_notice(lang) if unsupported else ""}


def briefing_data(db_path: Path | str) -> dict[str, Any]:
    """The structured daily briefing over the store. Fail-closed and visible:
    an untriaged store is reported with the untriaged flag and notice (never a
    fabricated bucket); hostile and below-bar threads carry their flags."""
    store = Store(Path(db_path))
    store.init_schema()
    threads = store.threads()
    draft_open: set[int] = {p.thread_id for p in store.proposals(status="proposed")
                            if p.kind == "save_draft" and p.thread_id is not None}

    def _fields(t: Any) -> dict[str, Any]:
        lang = _language_fields(store, t.id)
        return {"thread_id": t.id, "subject": t.subject, "sender": _last_external_sender(store, t.id),
                "reason": t.reason or "", "flag": t.flag or "", "n_messages": t.n_messages,
                "draft_proposed": t.id in draft_open, **lang}

    needs_reply = [_fields(t) for t in threads if t.bucket == "needs_reply"]
    waiting = [_fields(t) for t in threads if t.bucket == "waiting"]
    untriaged = [t for t in threads if not t.bucket]

    deadlines: list[dict[str, Any]] = []
    for t in threads:
        out = store.output_row(t.id, "actions") or {}
        for act in (out.get("data") or {}).get("actions") or []:
            if not act.get("deadline"):
                continue
            lang = _language_fields(store, t.id)
            flag = ";".join(f for f in (t.flag, out.get("flag") or "") if f)
            deadlines.append({"thread_id": t.id, "subject": t.subject, "kind": act.get("kind", ""),
                              "task": act.get("task", ""), "deadline": str(act["deadline"]),
                              "flag": flag, **lang})
    # soonest first (a real date sort - NEVER the store's weekday-first
    # ORDER BY string sort; the S0-S5 lesson)
    deadlines.sort(key=lambda e: (e["deadline"], e["thread_id"]))

    open_proposals = sum(1 for p in store.proposals(status="proposed"))
    flag = f"untriaged_threads:{len(untriaged)}" if untriaged else ""
    notice = (f"{len(untriaged)} thread(s) are not triaged yet - run `inboxpilot triage` "
              f"to see them.") if untriaged else ""
    return {
        "generated": date.today().isoformat(),
        "needs_reply": needs_reply,
        "deadlines": deadlines,
        "waiting": waiting,
        "counts": {"threads": len(threads), "needs_reply": len(needs_reply),
                   "deadlines": len(deadlines), "waiting": len(waiting),
                   "open_proposals": open_proposals, "untriaged": len(untriaged)},
        "flag": flag,
        "notice": notice,
    }


def briefing_text(db_path: Path | str) -> str:
    """The shareable plain text (plain - no markup, no ANSI; the clipboard
    payload). The sections read in the order the morning needs them."""
    b = briefing_data(db_path)
    lines: list[str] = [f"inboxpilot daily briefing - {b['generated']}", ""]
    if b["notice"]:
        lines += [b["notice"], ""]

    def _note(e: dict[str, Any]) -> str:
        notes = []
        if e["flag"]:
            if "injection" in e["flag"]:
                notes.append(f"[hostile - {e['flag']}]")
            else:
                notes.append(f"[flag: {e['flag']}]")
        if e.get("language_unsupported"):
            notes.append(f"[{e['language']}: {e['language_notice']}]")
        return (" " + " ".join(notes)) if notes else ""

    lines.append(f"Needs your reply ({len(b['needs_reply'])})")
    for i, e in enumerate(b["needs_reply"], start=1):
        lines.append(f"{i}. {e['subject']} - from {e['sender']} (thread {e['thread_id']})"
                     f"{_note(e)}")
    if not b["needs_reply"]:
        lines.append("(none today)")
    lines.append("")
    lines.append(f"Deadlines ({len(b['deadlines'])})")
    for e in b["deadlines"]:
        lines.append(f"- {e['deadline']} - {e['subject']} (thread {e['thread_id']}){_note(e)}")
    if not b["deadlines"]:
        lines.append("(none on the calendar)")
    lines.append("")
    lines.append(f"Waiting on others ({len(b['waiting'])})")
    for i, e in enumerate(b["waiting"], start=1):
        lines.append(f"{i}. {e['subject']} - from {e['sender']} (thread {e['thread_id']})"
                     f"{_note(e)}")
    if not b["waiting"]:
        lines.append("(none today)")
    lines.append("")
    if b["counts"]["open_proposals"]:
        lines.append(f"{b['counts']['open_proposals']} draft(s) wait for your approval - "
                     "nothing sends or executes without it.")
    else:
        lines.append("No drafts wait for approval.")
    lines.append("inboxpilot never sends; every mailbox effect waits for your approval.")
    return "\n".join(lines) + "\n"


__all__ = ["briefing_data", "briefing_text"]
