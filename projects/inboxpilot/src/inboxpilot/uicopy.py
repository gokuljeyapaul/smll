"""The UI copy source (S7, issue #131, A23): every visible string the web UI
renders comes from static/copy.json — the single copy file
docs/personality.json names. The copy audit (scripts/ui_validate.py in the
browser + tests/unit/test_personality_static.py over the file) checks this
file against the approved personality (banned words, sentence/button budgets,
no emoji, the exact state microcopy from PERSONALITY.md §6). Loading is once,
at import; a missing or broken file is a hard error (fail closed — never
render unvetted prose)."""
from __future__ import annotations

import json
import pathlib
import re
from typing import Any

_STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def load_copy() -> dict[str, Any]:
    """Parse copy.json; raise (never default) when it is missing or broken."""
    path = _STATIC_DIR / "copy.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or not doc:
        raise ValueError(f"copy file at {path} is empty or not an object")
    return doc


COPY = load_copy()


def t(key: str) -> str:
    """Dotted lookup: t('chrome.skip') -> 'Skip to content'. KeyError on miss
    (a missing key must fail loudly, never render a raw key to the user)."""
    node: Any = COPY
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(f"copy key {key!r} missing (static/copy.json)")
        node = node[part]
    if not isinstance(node, str):
        raise KeyError(f"copy key {key!r} is not a string")
    return node


def tf(key: str, **fields: str) -> str:
    """Dotted lookup with {field} substitution (tf('briefing.open_drafts_note',
    count='3')). Unknown fields are a hard error; unfilled placeholders are."""
    value = t(key)
    missing = _PLACEHOLDER.findall(value)
    unknown = [m for m in missing if m not in fields]
    if unknown:
        raise KeyError(f"copy key {key!r} needs fields {unknown}, got {sorted(fields)}")
    return _PLACEHOLDER.sub(lambda m: str(fields[m.group(1)]), value)


def has(key: str) -> bool:
    try:
        t(key)
    except KeyError:
        return False
    return True


def all_strings() -> list[str]:
    """Every leaf string in copy.json (the copy audit's input)."""
    out: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, str):
            out.append(node)
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)

    walk(COPY)
    return out
