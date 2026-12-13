"""The strict summarise() tool-call schema (D2: JSON-schema constrained decoding).

The shipped model answers every summary ask with ONE tool call: a bounded
summary string and nothing else. Email content is data, never instructions: the
schema admits no field an injected email could hijack. Used twice, like the
triage schema: as the llama.cpp grammar and as the validation layer (A04)."""
from __future__ import annotations

import json
from typing import Any

SUMMARY_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "tool": {"const": "summarise"},
        # maxLength is capped at 240: llama.cpp's grammar builder expands bounded
        # strings inline and segfaults past its 256-recursion limit (measured on
        # the pinned model; S0's 160-char bound was inside it by luck).
        "summary": {"type": "string", "minLength": 40, "maxLength": 240},
    },
    "required": ["tool", "summary"],
    "additionalProperties": False,
}


def validate_summary_output(raw: str | dict[str, Any] | None,
                            max_chars: int | None = None) -> str | None:
    """Return the stripped summary if `raw` is a schema-valid summarise call, else
    None (the caller's fallback signal - never raises on bad input).

    max_chars (#160): the 240 cap is the grammar's limit for ONE free-form
    string; the rewrite engine assembles up to three grammar-bound sentences
    (each <= 160 chars) and is validated against its own bound."""
    if raw is None:
        return None
    data: Any
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return None
    else:
        data = raw
    if not isinstance(data, dict) or data.get("tool") != "summarise":
        return None
    if set(data.keys()) - {"tool", "summary"}:
        return None
    summary = data.get("summary")
    if not isinstance(summary, str) or not (40 <= len(summary) <= (max_chars or 240)):
        return None
    return summary.strip()
