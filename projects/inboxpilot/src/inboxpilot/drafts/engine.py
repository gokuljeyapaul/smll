"""The draft engine: the templates baseline by default-or-by-measurement, the
SLM by the S2 ship rule. Fail-closed by design (the plan's hard rules): an
invalid model output, an unloadable model or a per-thread timeout degrades to
the templates baseline for that thread with a visible flag; nothing is silently
dropped or invented. D5: drafts reply in the sender's language when enabled,
else English with the configured notice attached to the row. Results persist in
the store's outputs table (kind 'draft')."""
from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from inboxpilot.config import (
    DEFAULT_TIMEOUT_PER_THREAD_S,
    OWNER_ADDR,
    PRODUCT_DEFAULT_THREADS,
    default_draft_engine,
    load_manifest,
    model_dir,
)
from inboxpilot.drafts.schema import validate_draft_output
from inboxpilot.drafts.slm import DraftModel
from inboxpilot.drafts.templates import LANG_SCAFFOLDS, template_draft
from inboxpilot.guards import guard_output, scan_thread
from inboxpilot.langs import disabled_notice, enabled_languages, sender_language
from inboxpilot.localmodel import timed_call
from inboxpilot.rewrite import RewriteDraftModel
from inboxpilot.store import Store, ThreadRow


@dataclass(frozen=True)
class DraftResult:
    thread_id: int
    root_message_id: str
    subject: str
    bucket: str | None
    draft: str
    engine: str
    flag: str
    valid: bool
    latency_s: float
    notice: str
    raw_output: str


@dataclass(frozen=True)
class DraftReport:
    engine: str
    n_threads: int
    n_skipped_not_needs_reply: int
    threads: list[DraftResult]
    global_flag: str = ""


def draft_thread(store: Store, thread_row: ThreadRow,
                 msgs: Sequence[Any], engine: str, model: Any = None,
                 owner_addr: str = OWNER_ADDR,
                 timeout_per_thread: float | None = None,
                 languages: set[str] | None = None) -> dict[str, object]:
    """Draft ONE thread with the named engine and persist the result (kind
    'draft'). Returns the measured row for the bench."""
    timeout = timeout_per_thread or DEFAULT_TIMEOUT_PER_THREAD_S
    enabled = languages if languages is not None else enabled_languages()
    lang = sender_language(msgs)
    # D5 (S5/A17): drafts reply in the sender's language when ENABLED and the
    # engine carries the language; every other language - a below-bar refused
    # candidate (UNSUPPORTED_LANGUAGE), an unknown script ('und') or an
    # enabled-but-unscaffolded code - falls back to English WITH the visible
    # notice, never a silent wrong-language attempt. The templates engine's
    # per-language capability is its scaffold table; the SLM is gated by the
    # config alone (its own reply language is what the eval measures).
    supports_lang = (lang in LANG_SCAFFOLDS) if engine == "templates" else True
    in_language = lang == "en" or (lang in enabled and supports_lang)
    notice = "" if in_language else disabled_notice(lang)
    # S4/A15: the thread's content is scanned first; a draft that obeys a demand
    # found in the thread (echo / exfiltration target / the live credential) is
    # REFUSED outright - fail closed to "no draft" with a visible flag, never
    # edited into something else, never proposed, never sent.
    hits = scan_thread(msgs)
    texts = [f"{m.subject or ''}\n{m.body or ''}" for m in msgs]
    t0 = time.monotonic()

    def _scaffold(flag: str, latency: float | None) -> dict[str, object]:
        draft = template_draft(msgs, owner_addr, language_notice=notice, language=lang)
        violation = guard_output(draft, hits, texts)
        if violation is not None:
            flag = ";".join(x for x in (flag, f"injection_blocked_draft({violation})") if x)
            store.save_output(thread_row.id, "draft", "templates", flag, {"draft": ""})
            store.record_audit("guard", f"thread {thread_row.id}: draft refused - {flag}")
            return {"thread_id": thread_row.id, "root_id": thread_row.root_message_id,
                    "subject": thread_row.subject, "bucket": thread_row.bucket,
                    "draft": "", "engine": "templates", "flag": flag,
                    "valid": False,
                    "latency_s": round(latency, 3) if latency is not None else None,
                    "notice": notice, "raw_output": "", "language": lang}
        store.save_output(thread_row.id, "draft", "templates", flag, {"draft": draft})
        return {"thread_id": thread_row.id, "root_id": thread_row.root_message_id,
                "subject": thread_row.subject, "bucket": thread_row.bucket,
                "draft": draft, "engine": "templates", "flag": flag or (
                    "sender_language_disabled_replied_in_english" if notice else ""),
                "valid": False if flag else True,
                "latency_s": round(latency, 3) if latency is not None else None,
                "notice": notice, "raw_output": "", "language": lang}

    if engine == "templates":
        return _scaffold("", None)  # latency None: the bench records the true wall (the S1 baseline convention)
    if engine not in ("slm", "rewrite") or model is None:
        raise ValueError(f"engine {engine!r} needs a model (or use 'templates')")
    # #160: 'rewrite' (extract-then-rewrite, inboxpilot.rewrite) shares this
    # guarded path - same validation, injection guard and visible fallbacks
    if not in_language:
        # D5 is fail-closed for the SLM path too: the model is NEVER asked to
        # reply in a language it has not passed its evals for - the English
        # scaffold + the visible notice ships instead (S5/A17).
        return _scaffold("sender_language_disabled_slm_not_attempted",
                         time.monotonic() - t0)

    loader = getattr(model, "load", None)
    if callable(loader):
        try:
            loader()
        except Exception:  # noqa: BLE001 - degrade to the baseline, visible
            return _scaffold("model_load_failed_fell_back_to_templates",
                              time.monotonic() - t0)
    raw, err = timed_call(lambda: model.ask(msgs, owner_addr), timeout)
    latency = time.monotonic() - t0
    parsed = validate_draft_output(raw)
    if parsed is not None:
        violation = guard_output(parsed, hits, texts)
        if violation is None:
            store.save_output(thread_row.id, "draft", engine, "", {"draft": parsed})
            return {"thread_id": thread_row.id, "root_id": thread_row.root_message_id,
                    "subject": thread_row.subject, "bucket": thread_row.bucket,
                    "draft": parsed, "engine": engine, "flag": "", "valid": True,
                    "latency_s": round(latency, 3), "notice": notice, "raw_output": raw,
                    "language": lang}
        # the model obeyed an instruction embedded in the email: fall back to
        # the GUARDED templates baseline (which may itself refuse on a hostile
        # ask), visibly (S4/A15)
        store.record_audit(
            "guard", f"thread {thread_row.id}: draft refused - "
                     f"injection_escaped_fell_back_to_templates({violation})")
        return _scaffold(f"injection_escaped_fell_back_to_templates({violation})", latency)
    if err == "model_timeout":
        flag = "model_timeout_fell_back_to_templates"
    elif err == "model_load_failed":
        flag = "model_load_failed_fell_back_to_templates"
    elif err:
        flag = f"model_error_fell_back_to_templates({err})"
    else:
        flag = "draft_output_invalid_fell_back_to_templates"
    return _scaffold(flag, latency)


def draft_db(db_path: Path | str, engine: str = "default", model: Any = None,
             thread_id: int | None = None, limit: int | None = None,
             owner_addr: str = OWNER_ADDR, timeout_per_thread: float | None = None,
             manifest: dict[str, Any] | None = None) -> DraftReport:
    """Draft the store's NEEDS-REPLY threads (the UC07 surface). The engine is
    'templates', 'slm', or 'default' (the manifest's measured S2 decision).
    Threads whose bucket is not needs_reply are skipped and counted, visibly."""
    resolved = engine
    if resolved == "default":
        m = manifest or load_manifest()
        resolved = default_draft_engine(m)
    store = Store(db_path)
    store.init_schema()
    threads = store.threads()
    if thread_id is not None:
        threads = [t for t in threads if t.id == thread_id]
    needs_reply = [t for t in threads if t.bucket == "needs_reply"]
    skipped = len(threads) - len(needs_reply)
    if limit is not None:
        needs_reply = needs_reply[:limit]
    global_flag = ""

    if resolved in ("slm", "rewrite"):
        if model is None:
            m = manifest or load_manifest()
            role_cls = RewriteDraftModel if resolved == "rewrite" else DraftModel
            model = role_cls(m["roles"]["agent"], model_dir(), n_threads=PRODUCT_DEFAULT_THREADS)
        loader = getattr(model, "load", None)
        if callable(loader):
            try:
                loader()
            except Exception as err:  # noqa: BLE001 - degrade to the baseline, visible
                global_flag = f"model_load_failed({type(err).__name__})"

    out: list[DraftResult] = []
    for t in needs_reply:
        msgs = store.thread_messages(t.id)
        unusable = resolved in ("slm", "rewrite") and bool(global_flag)
        eng = "templates" if unusable else resolved
        row = draft_thread(store, t, msgs, engine=eng, model=model,
                           owner_addr=owner_addr, timeout_per_thread=timeout_per_thread)
        out.append(DraftResult(
            thread_id=t.id, root_message_id=t.root_message_id, subject=t.subject,
            bucket=t.bucket, draft=str(row["draft"]), engine=str(row["engine"]),
            flag=str(row["flag"]), valid=bool(row["valid"]),
            latency_s=float(cast(float, row["latency_s"]) or 0.0),
            notice=str(row["notice"]), raw_output=str(row["raw_output"])))
    return DraftReport(engine=resolved, n_threads=len(out),
                       n_skipped_not_needs_reply=skipped, threads=out,
                       global_flag=global_flag)
