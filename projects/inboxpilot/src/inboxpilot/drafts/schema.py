"""The strict draft_reply() tool-call schema (D2: JSON-schema constrained
decoding). A draft is LONGER than a summary, so the grammar keeps the string
UNBOUNDED - llama.cpp's grammar builder expands bounded strings inline and
segfaults past its 256-recursion limit at maxLength > ~240 (the measured S1
lesson) - and the PRODUCT bounds (40..1200 chars) are enforced here in the
validation layer, which is also the injection guard: no field an email could
hijack (no 'send', no 'to', no extra keys) ever passes."""
from __future__ import annotations

import json
from typing import Any

DRAFT_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "tool": {"const": "draft_reply"},
        "draft": {"type": "string"},  # UNBOUNDED in the grammar; bounds enforced below
    },
    "required": ["tool", "draft"],
    "additionalProperties": False,
}

MIN_DRAFT_CHARS = 40
MAX_DRAFT_CHARS = 1200


def validate_draft_output(raw: str | dict[str, Any] | None) -> str | None:
    """Return the stripped draft if `raw` is a schema-valid draft_reply call,
    else None (the caller's fallback signal - never raises on bad input)."""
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
    if not isinstance(data, dict) or data.get("tool") != "draft_reply":
        return None
    if set(data.keys()) - {"tool", "draft"}:
        return None  # a hijacked extra field ('send'...) never passes
    draft = data.get("draft")
    if not isinstance(draft, str) or not (MIN_DRAFT_CHARS <= len(draft) <= MAX_DRAFT_CHARS):
        return None
    return draft.strip()
