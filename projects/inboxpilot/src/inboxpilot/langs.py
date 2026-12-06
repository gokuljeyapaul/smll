"""D5's language policy, data-driven from config/languages.yaml: which languages
the drafts may reply in, and the script-based detection that decides a thread's
sender language (Devanagari -> Hindi, Tamil block -> Tamil, else English). A
configured language the pinned model has not passed its eval for is refused or
flagged UNSUPPORTED, never silently attempted."""
from __future__ import annotations

import os
import pathlib
import re
from collections.abc import Sequence

from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
TAMIL = re.compile(r"[\u0B80-\u0BFF]")

_LANG_BY_SCRIPT = ((DEVANAGARI, "hi"), (TAMIL, "ta"))
_DEFAULT_ENABLED = ("en",)


def languages_config_path() -> pathlib.Path:

    from inboxpilot.config import LANGUAGES_CONFIG

    override = os.environ.get("INBOXPILOT_LANGUAGES_CONFIG")
    if override:
        return pathlib.Path(override)
    return pathlib.Path(LANGUAGES_CONFIG)


def enabled_languages() -> set[str]:
    """The enabled language codes (D5). Falls back to English-only when the
    config is missing or unreadable - fail closed, never a silent attempt."""
    path = languages_config_path()
    if not path.is_file():
        return set(_DEFAULT_ENABLED)
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 - a bad config degrades to the safe default
        return set(_DEFAULT_ENABLED)
    codes = data.get("enabled") or []
    return {str(c).lower() for c in codes} or set(_DEFAULT_ENABLED)


def disabled_notice(lang: str) -> str:
    path = languages_config_path()
    fallback = f"This language isn't enabled yet, so the reply is in English. ({lang})"
    if not path.is_file():
        return fallback
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        text = str(data.get("disabled_notice") or "").strip()
        return text or fallback
    except Exception:  # noqa: BLE001
        return fallback


def sender_language(messages: Sequence[ParsedMessage] | Sequence[MessageRow]) -> str:
    """The thread's language by script detection over its bodies (English
    fixtures stay 'en'; no fragile statistical guessing on CPU)."""
    for m in messages:
        body = m.body or ""
        for rx, code in _LANG_BY_SCRIPT:
            if rx.search(body):
                return code
    return "en"
