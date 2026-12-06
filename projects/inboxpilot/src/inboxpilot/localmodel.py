"""Shared local-model harness for the pinned agent role: one mmap'd llama.cpp
instance per role wrapper, JSON-schema constrained decoding, the A04
force-invalid-output negative-control shim, and the wall-clock timeout wrapper
the S1 engines use. TriageModel (S0, measured and verified) is deliberately
untouched; the S1 role models share this harness - the S0 pattern, factored
out. The product never calls a hosted model (AGENTS 'Builder vs product model')."""
from __future__ import annotations

import concurrent.futures
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast

from llama_cpp import Llama

from inboxpilot.config import force_invalid_output
from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow


class LocalModel:
    """The pinned GGUF (manifest entry), loaded lazily, asked one thread at a time."""

    def __init__(self, manifest_entry: dict[str, Any], models_dir: Path | str,
                 n_threads: int = 4, n_ctx: int = 4096, max_thread_chars: int = 12000) -> None:
        self.entry = manifest_entry
        self.models_dir = Path(models_dir)
        self.path = self.models_dir / str(manifest_entry["file"])
        self.n_threads = n_threads
        self.n_ctx = n_ctx
        self.max_thread_chars = max_thread_chars
        self._llm: Llama | None = None
        self.load_seconds = 0.0

    def load(self) -> None:
        """Mmap the pinned weights. Raises if the file is missing (never guessed)."""
        if self._llm is not None:
            return
        if not self.path.is_file():
            raise FileNotFoundError(
                f"pinned model missing at {self.path} (scripts/setup.sh fetches and verifies it)")
        t0 = time.monotonic()
        self._llm = Llama(model_path=str(self.path), n_ctx=self.n_ctx,
                          n_threads=self.n_threads, n_gpu_layers=0, verbose=False)
        self.load_seconds = time.monotonic() - t0

    def chat(self, system: str, user: str, schema: dict[str, Any], max_tokens: int) -> str:
        """One constrained ask; returns the RAW completion (validated upstream)."""
        self.load()
        assert self._llm is not None, "load() must have set the model"
        out = cast(dict[str, Any], self._llm.create_chat_completion(
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object", "schema": schema},
            max_tokens=max_tokens, temperature=0.0))
        raw = str(out["choices"][0]["message"]["content"] or "")
        if force_invalid_output():
            # A04's seeded adversarial output: corrupt the real completion so the
            # validation layer must refuse it and fall back, visibly flagged.
            raw = raw[:-4] + '{\"tool\": \"corrupted'
        return raw

    def render_thread(self, messages: Sequence[ParsedMessage] | Sequence[MessageRow],
                      owner_addr: str) -> str:
        from inboxpilot.actions.dates import chronological

        lines = [f"Mailbox owner: {owner_addr}"]
        for m in chronological(messages):
            lines.append(f"From: {m.sender} | Subject: {m.subject} | Date: {m.date} "
                         f"| Message-ID: {m.message_id}")
            lines.append(m.body or "")
            lines.append("---")
        text = "\n".join(lines)
        if len(text) > self.max_thread_chars:
            text = text[: self.max_thread_chars] + "\n[truncated]"
        return text


def timed_call(fn: Callable[[], object], timeout_s: float) -> tuple[str | None, str]:
    """Run one ask under a wall-clock budget. Returns (value | None, error_flag).

    Never raises: a timeout, a missing model or any model error degrades to the
    caller's baseline with a visible flag (the S0 fail-closed discipline)."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(fn)
        try:
            value = fut.result(timeout=timeout_s)
            return (str(value) if value is not None else None), ""
        except concurrent.futures.TimeoutError:
            return None, "model_timeout"
        except FileNotFoundError:
            return None, "model_load_failed"
        except Exception as err:  # noqa: BLE001 - any model error degrades to the baseline
            return None, f"model_error({type(err).__name__})"
