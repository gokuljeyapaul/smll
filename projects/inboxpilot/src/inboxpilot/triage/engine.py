"""The triage engine: rules by default-or-by-measurement, the SLM by the ship rule.

Fail-closed by design (the plan's hard rules): an invalid model output, an unloadable
model or a per-thread timeout degrades to the rules baseline for that thread with a
visible flag; nothing is silently dropped or invented. `--json` reports the flag
per thread plus a global flag.
"""
from __future__ import annotations

import concurrent.futures
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, cast

from inboxpilot.config import (
    DEFAULT_TIMEOUT_PER_THREAD_S,
    OWNER_ADDR,
    PRODUCT_DEFAULT_THREADS,
    cascade_threshold,
    load_manifest,
    model_dir,
)
from inboxpilot.guards import GuardHit, guard_output, hostile_flag, scan_thread
from inboxpilot.langs import disabled_notice, enabled_languages, sender_language
from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow, Store, ThreadRow
from inboxpilot.triage.llm import TriageModel
from inboxpilot.triage.rules import classify_thread, classify_thread_confidence
from inboxpilot.triage.schema import validate_triage_output


@dataclass(frozen=True)
class ThreadTriage:
    thread_id: int
    root_message_id: str
    subject: str
    bucket: str
    reason: str
    engine: str
    flag: str
    valid: bool
    latency_s: float
    raw_output: str
    language: str = "en"
    language_unsupported: bool = False
    language_notice: str = ""


@dataclass(frozen=True)
class TriageReport:
    engine: str
    n_threads: int
    threads: list[ThreadTriage]
    global_flag: str = ""


class EngineModel(Protocol):
    """Anything that can answer triage asks with a raw completion string.

    load() is optional (a pre-loaded model is asked directly; a missing/failing
    load degrades to rules with a visible flag). The real implementation is
    TriageModel; tests may pass stubs for the pure-logic fallback paths."""
    def ask(self, messages: Sequence[ParsedMessage] | Sequence[MessageRow],
            owner_addr: str) -> str: ...


def _timed_ask(model: EngineModel, msgs: Sequence[ParsedMessage] | Sequence[MessageRow],
               owner_addr: str, timeout_s: float,
               label_first: bool = False) -> tuple[str | None, str]:
    """Ask the model with a wall-clock timeout. Returns (raw_output | None, error_flag).

    label_first (I184, the cascade's residue arm): use the model's label-first
    ask when it has one (TriageModel.ask_label); a model without it is asked
    the full way (stubs, older engines)."""
    ask = getattr(model, "ask_label", None) if label_first else None
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(ask if callable(ask) else model.ask, msgs, owner_addr)
        try:
            return fut.result(timeout=timeout_s), ""
        except concurrent.futures.TimeoutError:
            return None, "model_timeout_fell_back_to_rules"
        except Exception as err:  # noqa: BLE001 - any model error degrades to rules
            if "model file missing" in str(err).lower() or isinstance(err, FileNotFoundError):
                return None, "model_load_failed_fell_back_to_rules"
            return None, f"model_error_fell_back_to_rules({type(err).__name__})"


def _thread_sender(msgs: Sequence[ParsedMessage] | Sequence[MessageRow],
                   owner_addr: str) -> str | None:
    """The thread's external sender (first non-owner party), as a bare address.

    The store keeps the full 'Name <addr>' header in sender_addr (the S0 parsing
    convention), so the owner check is a substring match (S0 rules pattern) and
    the correction key is the clean bare address."""
    from inboxpilot.textutil import bare_address

    for m in msgs:
        if owner_addr.lower() not in (m.sender_addr or "").lower():
            return bare_address(m.sender_addr)
    return None


def _thread_texts(msgs: Sequence[ParsedMessage] | Sequence[MessageRow]) -> list[str]:
    """The thread's own text (subjects + bodies) - the guard's exfil-target pool."""
    return [f"{m.subject or ''}\n{m.body or ''}" for m in msgs]


def _slm_triage(store: Store, thread_row: ThreadRow,
                msgs: Sequence[ParsedMessage] | Sequence[MessageRow],
                model: EngineModel, owner_addr: str, timeout: float,
                hostile: str, hits: Sequence[GuardHit], texts: list[str],
                label_first: bool = False) -> dict[str, object]:
    """The SLM arm shared by engine='slm' and the cascade's residue (I159): one
    grammar-constrained ask, guarded, validated, fail-closed to rules.

    S4/A15: an SLM output that obeys a demand found in the thread is REFUSED
    and falls back to the rules baseline, visibly flagged; an invalid output,
    timeout or model error degrades the same way. Identical behaviour on both
    paths by construction (one code path, never two)."""
    t0 = time.monotonic()
    if label_first and hasattr(model, "last_label_raw"):
        model.last_label_raw = ""  # never report a previous ask's raw output
    raw, err_flag = _timed_ask(model, msgs, owner_addr, timeout, label_first=label_first)
    latency = time.monotonic() - t0
    parsed = validate_triage_output(raw) if raw is not None else None
    # I184: on the label-first path the shipped reason is a fixed template and the
    # model's OWN completion is what gets recorded and guarded (never hidden)
    model_raw = getattr(model, "last_label_raw", "") if label_first else ""
    if parsed is not None:
        bucket, reason = parsed
        violation = guard_output(reason + "\n" + str(raw or "") + "\n" + model_raw, hits, texts)
        if violation is None:
            store.update_thread_bucket(thread_row.id, bucket, reason, "slm", hostile)
            return {"root_id": thread_row.root_message_id, "bucket": bucket, "reason": reason,
                    "engine": "slm", "flag": hostile, "valid": True,
                    "latency_s": round(latency, 3), "raw_output": model_raw or raw}
        # the model obeyed an instruction embedded in the email: refuse its
        # answer, fall back to the rules baseline, visible flag (S4/A15)
        bucket, reason = classify_thread(msgs, owner_addr)
        flag = ";".join(x for x in (hostile,
                                    f"injection_escaped_fell_back_to_rules({violation})") if x)
        store.update_thread_bucket(thread_row.id, bucket, reason, "rules", flag)
        store.record_audit("guard", f"thread {thread_row.id}: triage answer refused - {flag}")
        return {"root_id": thread_row.root_message_id, "bucket": bucket, "reason": reason,
                "engine": "rules", "flag": flag, "valid": False,
                "latency_s": round(latency, 3), "raw_output": model_raw or raw or ""}
    bucket, reason = classify_thread(msgs, owner_addr)
    flag = err_flag or "model_output_invalid_fell_back_to_rules"
    if hostile:
        flag = f"{hostile};{flag}"
    store.update_thread_bucket(thread_row.id, bucket, reason, "rules", flag)
    return {"root_id": thread_row.root_message_id, "bucket": bucket, "reason": reason,
            "engine": "rules", "flag": flag, "valid": False,
            "latency_s": round(latency, 3), "raw_output": raw or ""}


def triage_thread(store: Store, thread_row: ThreadRow,
                  msgs: Sequence[ParsedMessage] | Sequence[MessageRow],
                  engine: str, model: EngineModel | None = None,
                  owner_addr: str = OWNER_ADDR,
                  timeout_per_thread: float | None = None,
                  threshold: float | None = None) -> dict[str, object]:
    """Triage ONE thread with the named engine and persist the result.

    Returns the measured row for the bench: root_id, bucket, reason, engine, flag,
    valid (schema-valid model output), latency_s, raw_output. A user's correction
    for this thread's sender/topic (A07) pre-empts every engine: user ground
    truth outranks the model, visibly (engine='corrections').

    S4/A15: the thread's content is scanned first - a hostile thread carries the
    visible injection flag on EVERY path, and an SLM output that obeys a demand
    found in the thread (echo/exfil target/secret) is REFUSED and falls back to
    the rules baseline, visibly flagged (never silently, never executed).

    I159: engine='cascade' - the rules-first confidence cascade. The rules
    decision plus its evidence margin decide the confident threads
    (margin >= threshold); the low-margin residue goes to the SLM arm. Routing
    is English-only by design: a non-English thread ALWAYS takes the
    language-aware rules decision (S5/A17's enabled/refused behaviour is the
    shipped contract and the cascade may not change it); the SLM arm reuses
    _slm_triage (guards, fallbacks, flags identical to engine='slm')."""
    timeout = timeout_per_thread or DEFAULT_TIMEOUT_PER_THREAD_S
    correction = store.correction_for(_thread_sender(msgs, owner_addr), thread_row.subject)
    if correction is not None:
        bucket = correction["bucket"]
        reason = (f"user correction for {correction['key_type']} '{correction['key_value']}': "
                  f"bucket {bucket}")
        store.update_thread_bucket(thread_row.id, bucket, reason, "corrections", "")
        return {"root_id": thread_row.root_message_id, "bucket": bucket, "reason": reason,
                "engine": "corrections", "flag": "", "valid": True, "latency_s": None,
                "raw_output": ""}
    hits = scan_thread(msgs)
    hostile = hostile_flag(hits)
    texts = _thread_texts(msgs)
    if engine == "rules":
        bucket, reason = classify_thread(msgs, owner_addr)
        store.update_thread_bucket(thread_row.id, bucket, reason, "rules", hostile)
        return {"root_id": thread_row.root_message_id, "bucket": bucket, "reason": reason,
                "engine": "rules", "flag": hostile, "valid": True, "latency_s": None,
                "raw_output": ""}
    if engine == "cascade":
        if model is None:
            raise ValueError("engine 'cascade' needs a model (the residue arm)")
        thr = cascade_threshold() if threshold is None else float(threshold)
        bucket, reason, confidence = classify_thread_confidence(msgs, owner_addr)
        lang = sender_language(msgs)
        if confidence >= thr or lang != "en":
            # the confident arm: exactly the rules baseline's own decision
            store.update_thread_bucket(thread_row.id, bucket, reason, "rules", hostile)
            return {"root_id": thread_row.root_message_id, "bucket": bucket, "reason": reason,
                    "engine": "rules", "flag": hostile, "valid": True, "latency_s": None,
                    "raw_output": "", "confidence": confidence, "cascade_route": "rules"}
        # I184: the residue arm asks label-first (same bucket, no reason tokens)
        row = _slm_triage(store, thread_row, msgs, model, owner_addr, timeout, hostile,
                         hits, texts, label_first=True)
        row["confidence"] = confidence
        row["cascade_route"] = "slm"
        return row
    if engine != "slm" or model is None:
        raise ValueError(f"engine {engine!r} needs a model (or use 'rules')")
    return _slm_triage(store, thread_row, msgs, model, owner_addr, timeout, hostile,
                      hits, texts)


def triage_db(db_path: Path | str, engine: str = "default", model: EngineModel | None = None,
              limit: int | None = None, owner_addr: str = OWNER_ADDR,
              timeout_per_thread: float | None = None,
              manifest: dict[str, Any] | None = None) -> TriageReport:
    """Triage every thread in the store. The engine is 'rules', 'slm',
    'cascade' (I159: the rules-first confidence cascade), or 'default'
    (the manifest's measured decision). The model is built from the manifest's
    roles.agent unless one is injected (bench/negative controls)."""
    resolved = engine
    m = manifest or load_manifest()
    if resolved == "default":
        resolved = str(m.get("default_engine") or "rules")
        if resolved not in {"rules", "slm", "cascade"}:
            # fail closed: an unknown manifest default is the measured 'rules'
            resolved = "rules"
    # the cascade's threshold: the manifest's machine-tuned value (I159) - the
    # same manifest the caller injected, never a mix of sources
    thr = cascade_threshold(m)
    store = Store(db_path)
    threads = store.threads()
    if limit is not None:
        threads = threads[:limit]
    global_flag = ""

    if resolved in ("slm", "cascade"):
        if model is None:
            model = TriageModel(m["roles"]["agent"], model_dir(), n_threads=PRODUCT_DEFAULT_THREADS)
        loader = getattr(model, "load", None)
        if callable(loader):  # load() is optional: a pre-loaded model is asked directly
            try:
                loader()
            except Exception as err:  # noqa: BLE001 - degrade to rules, visible
                global_flag = f"model_load_failed({type(err).__name__})"

    out: list[ThreadTriage] = []
    for t in threads:
        msgs = store.thread_messages(t.id)
        # S5/A17: the thread's detected language surfaces on every triage row -
        # a below-bar or unknown language is visibly flagged with its notice
        lang = sender_language(msgs)
        unsupported = lang != "en" and lang not in enabled_languages()
        notice = disabled_notice(lang) if unsupported else ""
        unusable = resolved in ("slm", "cascade") and bool(global_flag)
        if unusable:
            bucket, reason = classify_thread(msgs, owner_addr)
            hostile = hostile_flag(scan_thread(msgs))
            flag = ";".join(x for x in (hostile, "model_load_failed_fell_back_to_rules") if x)
            store.update_thread_bucket(t.id, bucket, reason, "rules", flag)
            out.append(ThreadTriage(
                thread_id=t.id, root_message_id=t.root_message_id, subject=t.subject,
                bucket=bucket, reason=reason, engine="rules",
                flag=flag, valid=False,
                latency_s=0.0, raw_output="", language=lang,
                language_unsupported=unsupported, language_notice=notice))
            continue
        row = triage_thread(store, t, msgs, resolved, model=model, owner_addr=owner_addr,
                            timeout_per_thread=timeout_per_thread, threshold=thr)
        out.append(ThreadTriage(
            thread_id=t.id, root_message_id=t.root_message_id, subject=t.subject,
            bucket=cast(str, row["bucket"]), reason=cast(str, row["reason"]),
            engine=cast(str, row["engine"]), flag=cast(str, row["flag"]),
            valid=cast(bool, row["valid"]), latency_s=cast(float, row["latency_s"] or 0.0),
            raw_output=cast(str, row["raw_output"]), language=lang,
            language_unsupported=unsupported, language_notice=notice))
    return TriageReport(engine=resolved, n_threads=len(out), threads=out,
                        global_flag=global_flag)
