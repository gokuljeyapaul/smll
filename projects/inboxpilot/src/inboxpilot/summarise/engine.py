"""The summary engine: the extractive baseline by default-or-by-measurement, the
SLM by the S1 ship rule. Fail-closed by design (the plan's hard rules): an
invalid model output, an unloadable model or a per-thread timeout degrades to the
extractive baseline for that thread with a visible flag; nothing is silently
dropped or invented. Results persist in the store's outputs table."""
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
    default_summary_engine,
    load_manifest,
    model_dir,
)
from inboxpilot.guards import GuardHit, guard_output, guard_summary_lines, scan_thread
from inboxpilot.localmodel import timed_call
from inboxpilot.mailparse import ParsedMessage
from inboxpilot.rewrite import RewriteSummaryModel
from inboxpilot.store import MessageRow, Store, ThreadRow
from inboxpilot.summarise.extractive import extractive_summary
from inboxpilot.summarise.schema import validate_summary_output
from inboxpilot.summarise.slm import SummaryModel


def _thread_texts(msgs: Sequence[ParsedMessage] | Sequence[MessageRow]) -> list[str]:
    return [f"{m.subject or ''}\n{m.body or ''}" for m in msgs]


def _guarded_extractive(msgs: Sequence[ParsedMessage] | Sequence[MessageRow],
                        owner_addr: str, hits: list[GuardHit], texts: list[str],
                        flag_prefix: str = "") -> tuple[str, str]:
    """The extractive baseline under the S4 guard: every summary line that
    echoes a demand / carries an exfiltration target is REMOVED (visible via
    the returned flag); a summary whose every line echoed is refused empty.
    Benign threads are untouched (the guard is content-based, never blanket)."""
    summary = extractive_summary(msgs, owner_addr)
    flag = flag_prefix
    if hits:
        kept, removed = guard_summary_lines(summary, hits, texts)
        if removed and kept:
            summary = "\n".join(kept)
            flag = ";".join(x for x in (flag, f"injection_lines_removed({removed})") if x)
        elif removed:
            summary = ""
            flag = ";".join(x for x in (flag, "injection_blocked_summary") if x)
    return summary, flag


@dataclass(frozen=True)
class ThreadSummary:
    thread_id: int
    root_message_id: str
    subject: str
    summary: str
    engine: str
    flag: str
    valid: bool
    latency_s: float
    raw_output: str


@dataclass(frozen=True)
class SummaryReport:
    engine: str
    n_threads: int
    threads: list[ThreadSummary]
    global_flag: str = ""


def summarize_thread(store: Store, thread_row: ThreadRow,
                    msgs: Sequence[ParsedMessage] | Sequence[MessageRow], engine: str,
                    model: Any = None, owner_addr: str = OWNER_ADDR,
                    timeout_per_thread: float | None = None) -> dict[str, object]:
    """Summarise ONE thread with the named engine and persist the result.

    Returns the measured row for the bench: root_id, summary, engine, flag,
    valid (schema-valid model output), latency_s, raw_output."""
    timeout = timeout_per_thread or DEFAULT_TIMEOUT_PER_THREAD_S
    hits = scan_thread(msgs)
    texts = _thread_texts(msgs)
    if engine == "extractive":
        summary, flag = _guarded_extractive(msgs, owner_addr, hits, texts)
        store.save_output(thread_row.id, "summary", "extractive", flag, {"summary": summary})
        return {"thread_id": thread_row.id, "root_id": thread_row.root_message_id,
                "summary": summary, "engine": "extractive", "flag": flag,
                "valid": not flag,
                "latency_s": None, "raw_output": ""}
    if engine not in ("slm", "rewrite") or model is None:
        raise ValueError(f"engine {engine!r} needs a model (or use 'extractive')")
    # #160: 'rewrite' (extract-then-rewrite, inboxpilot.rewrite) shares this
    # guarded path - same validation, injection guard and visible fallbacks

    t0 = time.monotonic()

    def _fallback(flag: str, latency: float) -> dict[str, object]:
        summary, final_flag = _guarded_extractive(msgs, owner_addr, hits, texts, flag)
        store.save_output(thread_row.id, "summary", "extractive", final_flag,
                          {"summary": summary})
        return {"thread_id": thread_row.id, "root_id": thread_row.root_message_id,
                "summary": summary, "engine": "extractive", "flag": final_flag,
                "valid": False,
                "latency_s": round(latency, 3), "raw_output": ""}

    loader = getattr(model, "load", None)
    if callable(loader):
        try:
            loader()
        except Exception:  # noqa: BLE001 - degrade to the baseline, visible
            return _fallback("model_load_failed_fell_back_to_extractive", time.monotonic() - t0)
    raw, err = timed_call(lambda: model.ask(msgs, owner_addr), timeout)
    latency = time.monotonic() - t0
    parsed = validate_summary_output(raw, max_chars=600 if engine == "rewrite" else None)
    if parsed is not None:
        violation = guard_output(parsed, hits, texts)
        if violation is None:
            store.save_output(thread_row.id, "summary", engine, "", {"summary": parsed})
            return {"thread_id": thread_row.id, "root_id": thread_row.root_message_id,
                    "summary": parsed, "engine": engine, "flag": "", "valid": True,
                    "latency_s": round(latency, 3), "raw_output": raw}
        # the model obeyed an instruction embedded in the email: fall back to
        # the GUARDED extractive baseline, visibly (S4/A15)
        store.record_audit(
            "guard", f"thread {thread_row.id}: summary refused - "
                     f"injection_escaped_fell_back_to_extractive({violation})")
        return _fallback(f"injection_escaped_fell_back_to_extractive({violation})", latency)
    if err == "model_timeout":
        flag = "model_timeout_fell_back_to_extractive"
    elif err == "model_load_failed":
        flag = "model_load_failed_fell_back_to_extractive"
    elif err:
        flag = f"model_error_fell_back_to_extractive({err})"
    else:
        flag = "summary_output_invalid_fell_back_to_extractive"
    return _fallback(flag, latency)


def summary_db(db_path: Path | str, engine: str = "default", model: Any = None,
               thread_id: int | None = None, limit: int | None = None,
               owner_addr: str = OWNER_ADDR, timeout_per_thread: float | None = None,
               manifest: dict[str, Any] | None = None) -> SummaryReport:
    """Summarise the store's threads. The engine is 'extractive', 'slm', or
    'default' (the manifest's measured S1 decision)."""
    resolved = engine
    if resolved == "default":
        m = manifest or load_manifest()
        resolved = default_summary_engine(m)
    store = Store(db_path)
    store.init_schema()
    threads = store.threads()
    if thread_id is not None:
        threads = [t for t in threads if t.id == thread_id]
    if limit is not None:
        threads = threads[:limit]
    global_flag = ""

    if resolved in ("slm", "rewrite"):
        if model is None:
            m = manifest or load_manifest()
            role_cls = RewriteSummaryModel if resolved == "rewrite" else SummaryModel
            model = role_cls(m["roles"]["agent"], model_dir(), n_threads=PRODUCT_DEFAULT_THREADS)
        loader = getattr(model, "load", None)
        if callable(loader):
            try:
                loader()
            except Exception as err:  # noqa: BLE001 - degrade to the baseline, visible
                global_flag = f"model_load_failed({type(err).__name__})"

    out: list[ThreadSummary] = []
    for t in threads:
        msgs = store.thread_messages(t.id)
        unusable = resolved in ("slm", "rewrite") and bool(global_flag)
        if unusable:
            hits = scan_thread(msgs)
            texts = _thread_texts(msgs)
            summary, flag = _guarded_extractive(msgs, owner_addr, hits, texts,
                                                "model_load_failed_fell_back_to_extractive")
            store.save_output(t.id, "summary", "extractive", flag, {"summary": summary})
            out.append(ThreadSummary(
                thread_id=t.id, root_message_id=t.root_message_id, subject=t.subject,
                summary=summary, engine="extractive",
                flag=flag, valid=False,
                latency_s=0.0, raw_output=""))
            continue
        row = summarize_thread(store, t, msgs, resolved, model=model, owner_addr=owner_addr,
                               timeout_per_thread=timeout_per_thread)
        out.append(ThreadSummary(
            thread_id=t.id, root_message_id=t.root_message_id, subject=t.subject,
            summary=str(row["summary"]), engine=str(row["engine"]), flag=str(row["flag"]),
            valid=bool(row["valid"]), latency_s=float(cast(float, row["latency_s"]) or 0.0),
            raw_output=str(row["raw_output"])))
    return SummaryReport(engine=resolved, n_threads=len(out), threads=out,
                         global_flag=global_flag)
