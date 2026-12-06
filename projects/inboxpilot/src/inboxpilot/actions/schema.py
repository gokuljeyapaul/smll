"""The extract_actions() tool-call schema (D2: JSON-schema constrained decoding).

The shipped model answers every actions ask with ONE tool call whose actions are
bounded, enum-typed and date-shaped. Email content is data, never instructions:
the schema admits no field an injected email could hijack (no send/archive/
forward, only the open requests themselves). The schema is used twice - as the
llama.cpp grammar and as the validation layer (A04 discipline: trust nothing)."""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

KINDS = ("reply", "task")

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

ACTIONS_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "tool": {"const": "extract_actions"},
        "actions": {
            "type": "array",
            "maxItems": 5,
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"enum": list(KINDS)},
                    "task": {"type": "string", "minLength": 8, "maxLength": 160},
                    # the grammar guides the SHAPE; the validation layer enforces the
                    # strict full-match ISO date (validated before anything is believed)
                    "deadline": {"type": ["string", "null"],
                                 "pattern": "[0-9]{4}-[0-9]{2}-[0-9]{2}"},
                    "source_message_id": {"type": "string", "minLength": 3, "maxLength": 120},
                },
                "required": ["kind", "task", "deadline", "source_message_id"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["tool", "actions"],
    "additionalProperties": False,
}


def validate_actions_output(raw: str | dict[str, Any] | None) -> list[dict[str, Any]] | None:
    """Return the normalised action list if `raw` is a schema-valid extract_actions
    call, else None (the caller's fallback signal - never raises on bad input)."""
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
    if not isinstance(data, dict) or data.get("tool") != "extract_actions":
        return None
    if set(data.keys()) - {"tool", "actions"}:
        return None
    actions = data.get("actions")
    if not isinstance(actions, list) or len(actions) > 5:
        return None
    out: list[dict[str, Any]] = []
    for a in actions:
        if not isinstance(a, dict) or set(a.keys()) != {"kind", "task", "deadline", "source_message_id"}:
            return None
        kind = a["kind"]
        task = a["task"]
        deadline = a["deadline"]
        source = a["source_message_id"]
        if not isinstance(kind, str) or kind not in KINDS:
            return None
        if not isinstance(task, str) or not (8 <= len(task) <= 160):
            return None
        if deadline is not None:
            if not isinstance(deadline, str) or not _ISO_DATE.match(deadline):
                return None
            try:
                date.fromisoformat(deadline)
            except ValueError:
                return None
        if not isinstance(source, str) or not (3 <= len(source) <= 120):
            return None
        out.append({"kind": kind, "task": task.strip(),
                    "deadline": deadline if isinstance(deadline, str) else None,
                    "source_message_id": source.strip()})
    return out
