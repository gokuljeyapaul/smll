"""D5's language policy, data-driven from config/languages.yaml: which languages
the product may reply in, the script-based detection that decides a thread's
sender language (per-script maps for every D5 candidate incl. the Hindi vs
Marathi Devanagari disambiguation; unknown scripts fail closed to 'und', never
a silent English misread), and the schema-validated config loader. A
configured language the shipped engines have not passed their evals for is
refused with a VISIBLE UNSUPPORTED_LANGUAGE notice, never silently attempted;
a hand-edited config cannot enable a below-bar language (the machine's verdict
in the candidates' statuses binds)."""
from __future__ import annotations

import os
import pathlib
import re
from collections.abc import Sequence
from typing import Any, cast

from inboxpilot.mailparse import ParsedMessage
from inboxpilot.store import MessageRow

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
TAMIL = re.compile(r"[\u0B80-\u0BFF]")
TELUGU = re.compile(r"[\u0C00-\u0C7F]")
BENGALI = re.compile(r"[\u0980-\u09FF]")
KANNADA = re.compile(r"[\u0C80-\u0CFF]")
MALAYALAM = re.compile(r"[\u0D00-\u0D7F]")
GUJARATI = re.compile(r"[\u0A80-\u0AFF]")

# scripts none of the D5 candidates use: present => 'und' (fail closed - the
# reply is English WITH the visible notice, never a silent English misread)
_OTHER_SCRIPTS = re.compile(
    "[\u0370-\u03FF\u0400-\u04FF\u0530-\u058F\u0590-\u05FF\u0600-\u06FF"
    "\u0750-\u077F\u0E00-\u0E7F\u0E80-\u0EFF\u0F00-\u0FFF"
    "\u1000-\u109F\u10A0-\u10FF\u1200-\u137F\u1780-\u17FF\u1800-\u18AF"
    "\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uA960-\uA97F\uAC00-\uD7AF"
    "\uFB50-\uFDFF\uFE70-\uFEFF\U00020000-\U0002A6DF]")

# Devanagari is shared by Hindi and Marathi: disambiguate by function words
# (deterministic counts; a body with no markers reads as Hindi - the dominant
# Devanagari language and the D5 default for the script)
_MARATHI_MARKERS = ("आहे", "आहेत", "नाही", "पर्यंत", "होते", "करा", "पाठवा", "कळवा")
_HINDI_MARKERS = ("है", "हैं", "नहीं", "सकते", "सकती", "करें", "हूँ", "क्या", "ज़रूरी")

_LANG_BY_SCRIPT = ((TELUGU, "te"), (TAMIL, "ta"), (BENGALI, "bn"), (KANNADA, "kn"),
                   (MALAYALAM, "ml"), (GUJARATI, "gu"))

_DEFAULT_ENABLED = ("en",)
_KNOWN_CODES = frozenset({"en", "hi", "ta", "te", "bn", "mr", "kn", "ml", "gu"})
_VALID_STATUSES = frozenset({"enabled", "unsupported"})

DEFAULT_DISABLED_NOTICE = "This language isn't enabled yet, so the reply is in English."
DEFAULT_UNSUPPORTED_NOTICE = (
    "The sender's language ({lang}) is UNSUPPORTED_LANGUAGE: it measured below "
    "the plan's bar (S5/A17), so this reply is in English.")

# the visible config-health flag (the S1 global_flag convention): set by the
# last config load, "" when the shipped config is clean
_config_flag = ""


def languages_config_path() -> pathlib.Path:

    from inboxpilot.config import LANGUAGES_CONFIG

    override = os.environ.get("INBOXPILOT_LANGUAGES_CONFIG")
    if override:
        return pathlib.Path(override)
    return pathlib.Path(LANGUAGES_CONFIG)


def languages_config_flag() -> str:
    """The visible flag from the last config load ("" when clean)."""
    return _config_flag


def _read_yaml(path: pathlib.Path) -> tuple[dict[str, Any] | None, str]:
    """Returns (data | None, flag). A missing file is the pre-S5 shape (clean,
    English-only); unreadable YAML is invalid (fail closed, flagged)."""
    global _config_flag
    if not path.is_file():
        return {}, ""
    try:
        import yaml

        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}, ""
    except Exception:  # noqa: BLE001 - a bad config degrades to the safe default
        return None, "languages_config_invalid"


def load_languages_config(path: pathlib.Path | None = None) -> dict[str, Any]:
    """The schema-validated language policy (D5): candidates with eval-backed
    statuses, the enabled set COMPUTED from the statuses (a hand edit that
    enables a below-bar language is refused with 'enabled_without_eval'), and
    the notices. Fail closed: any problem degrades to English-only with a
    visible flag - never a silent wrong-language attempt."""
    global _config_flag
    target = path or languages_config_path()
    data, flag = _read_yaml(target)
    if data is None:
        _config_flag = flag
        return {"candidates": [{"code": "en", "name": "English", "status": "enabled"}],
                "enabled": {"en"}, "disabled_notice": DEFAULT_DISABLED_NOTICE,
                "unsupported_notice": DEFAULT_UNSUPPORTED_NOTICE}
    if not isinstance(data, dict):
        _config_flag = "languages_config_invalid"
        data = {}

    candidates: list[dict[str, Any]] = []
    for c in data.get("candidates") or []:
        if not isinstance(c, dict) or not isinstance(c.get("code"), str):
            flag = (flag + ";languages_config_invalid").lstrip(";")
            continue
        code = c["code"].lower()
        if code not in _KNOWN_CODES:
            flag = (flag + ";unknown_language_code").lstrip(";")
            continue
        if c.get("status") not in _VALID_STATUSES:
            flag = (flag + ";languages_config_invalid").lstrip(";")
            continue
        candidates.append({"code": code, "status": c["status"],
                           "name": str(c.get("name") or code)})

    if not any(c["code"] == "en" for c in candidates):
        candidates.insert(0, {"code": "en", "name": "English", "status": "enabled"})
    else:
        for c in candidates:
            if c["code"] == "en":
                c["status"] = "enabled"  # D5: English ships

    status_enabled = {c["code"] for c in candidates if c["status"] == "enabled"}
    enabled: set[str] = set()
    listed = data.get("enabled")
    if isinstance(listed, list):
        for raw in listed:
            code = str(raw).lower()
            if code == "en":
                enabled.add(code)
            elif code in status_enabled:
                enabled.add(code)
            elif code in _KNOWN_CODES:
                # a hand edit enabling a below-bar language: refused, visible
                flag = (flag + ";enabled_without_eval").lstrip(";")
            else:
                flag = (flag + ";unknown_language_code").lstrip(";")
    else:
        enabled = set(status_enabled)
    enabled.add("en")

    _config_flag = flag
    return {
        "candidates": candidates,
        "enabled": enabled,
        "disabled_notice": str(data.get("disabled_notice") or DEFAULT_DISABLED_NOTICE).strip()
                           or DEFAULT_DISABLED_NOTICE,
        "unsupported_notice": str(data.get("unsupported_notice") or DEFAULT_UNSUPPORTED_NOTICE),
    }


def enabled_languages() -> set[str]:
    """The enabled language codes (D5). Falls back to English-only when the
    config is missing or unreadable - fail closed, never a silent attempt."""
    return cast("set[str]", load_languages_config()["enabled"])


def disabled_notice(lang: str) -> str:
    cfg = load_languages_config()
    if lang in {c["code"] for c in cfg["candidates"] if c["status"] == "unsupported"}:
        return cast("str", cfg["unsupported_notice"]).format(lang=lang)
    return cast("str", cfg["disabled_notice"])


def is_configured_candidate(lang: str) -> bool:
    """True when `lang` is one of config/languages.yaml's candidates (an
    'unsupported' verdict names UNSUPPORTED_LANGUAGE; an unconfigured/unknown
    language gets the plain disabled notice)."""
    cfg = load_languages_config()
    return lang in {c["code"] for c in cfg["candidates"]} and lang != "en"


_LANGUAGE_NAMES = {"en": "English", "hi": "Hindi", "ta": "Tamil", "te": "Telugu",
                   "bn": "Bengali", "mr": "Marathi", "kn": "Kannada",
                   "ml": "Malayalam", "gu": "Gujarati"}


def language_name(code: str) -> str:
    """The screen-facing name for a language code (PERSONALITY §4: summarise
    with names, not codes; an unmeasured code shows as itself, never invented)."""
    return _LANGUAGE_NAMES.get(code, code)


def sender_language(messages: Sequence[ParsedMessage] | Sequence[MessageRow]) -> str:
    """The thread's language by script detection over its bodies (English
    fixtures stay 'en'; no fragile statistical guessing on CPU). Devanagari
    disambiguates Hindi vs Marathi by function words; a script no D5 candidate
    uses reads 'und' (undetermined) so the pipeline answers in English WITH
    the visible notice instead of silently mistaking it for English."""
    saw_other_script = False
    for m in messages:
        body = m.body or ""
        for rx, code in _LANG_BY_SCRIPT:
            if rx.search(body):
                return code
        if DEVANAGARI.search(body):
            hi = sum(body.count(w) for w in _HINDI_MARKERS)
            mr = sum(body.count(w) for w in _MARATHI_MARKERS)
            return "mr" if mr > hi else "hi"
        if _OTHER_SCRIPTS.search(body):
            saw_other_script = True
    return "und" if saw_other_script else "en"
