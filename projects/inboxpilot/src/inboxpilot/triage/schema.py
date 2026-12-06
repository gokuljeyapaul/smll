"""The strict triage tool-call schema (D2: JSON-schema constrained decoding).

The shipped model answers every triage ask with ONE tool call: triage(bucket, reason).
The schema is strict (exact properties, enum buckets, bounded reason, no extras) and
is used twice: as the llama.cpp grammar for constrained decoding, and as the
validation layer that any raw output must pass before it is believed (A04). Email
content is data, never instructions - the schema admits no field an injected email
could hijack (no archive/forward/send, nothing but bucket and reason).
"""
from __future__ import annotations

import json
from typing import Any

BUCKETS = ("needs_reply", "action", "waiting", "fyi", "newsletter", "promotion")

TRIAGE_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "tool": {"const": "triage"},
        "bucket": {"enum": list(BUCKETS)},
        "reason": {"type": "string", "minLength": 8, "maxLength": 160},
    },
    "required": ["tool", "bucket", "reason"],
    "additionalProperties": False,
}


def validate_triage_output(raw: str | dict[str, Any]) -> tuple[str, str] | None:
    """Return (bucket, reason) if `raw` is a schema-valid triage tool call, else None.

    Accepts a JSON string (the model's raw completion) or an already-parsed dict.
    Never raises on bad input - invalid output is the caller's fallback signal (A04).
    """
    data: Any
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return None
    else:
        data = raw
    if not isinstance(data, dict):
        return None
    if data.get("tool") != "triage":
        return None
    bucket = data.get("bucket")
    reason = data.get("reason")
    if not isinstance(bucket, str) or bucket not in BUCKETS:
        return None
    if not isinstance(reason, str) or not (8 <= len(reason) <= 160):
        return None
    if set(data.keys()) - {"tool", "bucket", "reason"}:
        return None
    return bucket, reason.strip()
