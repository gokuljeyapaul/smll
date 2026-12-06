"""The actions engine: the rules/extractive baseline by default-or-by-measurement,
the SLM by the S1 ship rule. Fail-closed by design (the plan's hard rules): an
invalid model output, an unloadable model or a per-thread timeout degrades to the
rules baseline for that thread with a visible flag; nothing is silently dropped
or invented. Results persist in the store's outputs table."""
from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from inboxpilot.actions.rules import extract_actions
from inboxpilot.actions.schema import validate_actions_output
from inboxpilot.actions.slm import ActionsModel
from inboxpilot.config import (
    DEFAULT_TIMEOUT_PER_THREAD_S,
    OWNER_ADDR,
    PRODUCT_DEFAULT_THREADS,
    default_actions_engine,
    load_manifest,
    model_dir,
)
from inboxpilot.localmodel import timed_call
from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow, Store, ThreadRow


@dataclass(frozen=True)
class ThreadActions:
    thread_id: int
    root_message_id: str
    subject: str
    actions: list[dict[str, Any]]
    engine: str
    flag: str
    valid: bool
    latency_s: float
    raw_output: str


@dataclass(frozen=True)
class ActionsReport:
    engine: str
    n_threads: int
    threads: list[ThreadActions]
    global_flag: str = ""


def actions_thread(store: Store, thread_row: ThreadRow,
                   msgs: Sequence[ParsedMessage] | Sequence[MessageRow], engine: str,
                   model: Any = None, owner_addr: str = OWNER_ADDR,
                   timeout_per_thread: float | None = None) -> dict[str, object]:
    """Extract the open actions of ONE thread with the named engine and persist.

    Returns the measured row for the bench: root_id, actions, engine, flag,
    valid (schema-valid model output), latency_s, raw_output."""
    timeout = timeout_per_thread or DEFAULT_TIMEOUT_PER_THREAD_S
    if engine == "rules":
        actions = extract_actions(msgs, owner_addr)
        store.save_output(thread_row.id, "actions", "rules", "", {"actions": actions})
        return {"thread_id": thread_row.id, "root_id": thread_row.root_message_id,
                "actions": actions, "engine": "rules", "flag": "", "valid": True,
                "latency_s": None, "raw_output": ""}
    if engine != "slm" or model is None:
        raise ValueError(f"engine {engine!r} needs a model (or use 'rules')")
    t0 = time.monotonic()

    def _fallback(flag: str, latency: float) -> dict[str, object]:
        actions = extract_actions(msgs, owner_addr)
        store.save_output(thread_row.id, "actions", "rules", flag, {"actions": actions})
        return {"thread_id": thread_row.id, "root_id": thread_row.root_message_id,
                "actions": actions, "engine": "rules", "flag": flag, "valid": False,
                "latency_s": round(latency, 3), "raw_output": ""}

    loader = getattr(model, "load", None)
    if callable(loader):
        try:
            loader()
        except Exception:  # noqa: BLE001 - degrade to the baseline, visible
            return _fallback("model_load_failed_fell_back_to_rules", time.monotonic() - t0)
    raw, err = timed_call(lambda: model.ask(msgs, owner_addr), timeout)
    latency = time.monotonic() - t0
    parsed = validate_actions_output(raw)
    if parsed is not None:
        store.save_output(thread_row.id, "actions", "slm", "", {"actions": parsed})
        return {"thread_id": thread_row.id, "root_id": thread_row.root_message_id,
                "actions": parsed, "engine": "slm", "flag": "", "valid": True,
                "latency_s": round(latency, 3), "raw_output": raw}
    if err == "model_timeout":
        flag = "model_timeout_fell_back_to_rules"
    elif err == "model_load_failed":
        flag = "model_load_failed_fell_back_to_rules"
    elif err:
        flag = f"model_error_fell_back_to_rules({err})"
    else:
        flag = "actions_output_invalid_fell_back_to_rules"
    return _fallback(flag, latency)


def actions_db(db_path: Path | str, engine: str = "default", model: Any = None,
               thread_id: int | None = None, limit: int | None = None,
               owner_addr: str = OWNER_ADDR, timeout_per_thread: float | None = None,
               manifest: dict[str, Any] | None = None) -> ActionsReport:
    """Extract the open actions of the store's threads. The engine is 'rules',
    'slm', or 'default' (the manifest's measured S1 decision)."""
    resolved = engine
    if resolved == "default":
        m = manifest or load_manifest()
        resolved = default_actions_engine(m)
    store = Store(db_path)
    store.init_schema()
    threads = store.threads()
    if thread_id is not None:
        threads = [t for t in threads if t.id == thread_id]
    if limit is not None:
        threads = threads[:limit]
    global_flag = ""

    if resolved == "slm":
        if model is None:
            m = manifest or load_manifest()
            model = ActionsModel(m["roles"]["agent"], model_dir(), n_threads=PRODUCT_DEFAULT_THREADS)
        loader = getattr(model, "load", None)
        if callable(loader):
            try:
                loader()
            except Exception as err:  # noqa: BLE001 - degrade to the baseline, visible
                global_flag = f"model_load_failed({type(err).__name__})"

    out: list[ThreadActions] = []
    for t in threads:
        msgs = store.thread_messages(t.id)
        unusable = resolved == "slm" and bool(global_flag)
        if unusable:
            actions = extract_actions(msgs, owner_addr)
            store.save_output(t.id, "actions", "rules",
                              "model_load_failed_fell_back_to_rules", {"actions": actions})
            out.append(ThreadActions(
                thread_id=t.id, root_message_id=t.root_message_id, subject=t.subject,
                actions=actions, engine="rules",
                flag="model_load_failed_fell_back_to_rules", valid=False,
                latency_s=0.0, raw_output=""))
            continue
        row = actions_thread(store, t, msgs, resolved, model=model, owner_addr=owner_addr,
                             timeout_per_thread=timeout_per_thread)
        out.append(ThreadActions(
            thread_id=t.id, root_message_id=t.root_message_id, subject=t.subject,
            actions=list(cast("list[dict[str, Any]]", row["actions"])), engine=str(row["engine"]),
            flag=str(row["flag"]), valid=bool(row["valid"]),
            latency_s=float(cast(float, row["latency_s"]) or 0.0),
            raw_output=str(row["raw_output"])))
    return ActionsReport(engine=resolved, n_threads=len(out), threads=out,
                         global_flag=global_flag)
