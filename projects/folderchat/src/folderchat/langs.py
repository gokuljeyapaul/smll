"""The language gate (A17, D5): languages are data in config/languages.yaml; an
enabled language has passed its per-language eval (answer + retrieval, measured
with the real pinned components on this project's fixtures); every other
question is answered with a clear UNSUPPORTED_LANGUAGE notice and keyword
results. The pinned model is never silently attempted for a language it has
not been measured in.

Detection is deterministic — the postclip English-gate pattern, generalized
over the configured languages. No model is involved:
  1. script first: a predominantly CJK-script question routes to the configured
     CJK language (Japanese);
  2. then a function-word (stopword) ratio per configured Latin language — the
     best ratio at or above MIN_STOPWORD_RATIO wins (English vs Spanish
     function words are disjoint on this project's fixtures; the confusion
     matrix over the fixture questions is pinned by tests/unit/test_languages.py);
  3. no signal at all (too few tokens, no letters) falls back to the configured
     DEFAULT language — a terse English question is never refused for being
     terse, and an unconfigured language is answered in the default with keyword
     results rather than guessed at.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_TOKEN = re.compile(r"[\w$%]+", re.UNICODE)
# CJK: Hiragana, Katakana, CJK ideographs and extensions, compatibility forms.
_CJK_RANGES = ((0x3040, 0x30FF), (0x3400, 0x4DBF), (0x4E00, 0x9FFF),
               (0xF900, 0xFAFF), (0xFF66, 0xFF9D))
MIN_CJK_SHARE = 0.30
MIN_STOPWORD_RATIO = 0.10
MIN_TOKENS = 3


def _is_cjk(ch: str) -> bool:
    point = ord(ch)
    return any(lo <= point <= hi for lo, hi in _CJK_RANGES)


def detect_language(question: str, languages: Any) -> str:
    """The configured language a question is written in (or the configured
    default when there is not enough signal to tell)."""
    letters = [c for c in question if c.isalpha()]
    if letters:
        # script first: CJK text has no spaces, so it must be judged on its
        # letters before any word-token minimum applies.
        cjk_share = sum(1 for c in letters if _is_cjk(c)) / len(letters)
        if cjk_share >= MIN_CJK_SHARE:
            for code, entry in languages.languages.items():
                if entry["detection"]["script"] == "cjk":
                    return str(code)
    tokens = _TOKEN.findall(question.lower())
    if not letters or len(tokens) < MIN_TOKENS:
        return str(languages.default)
    best_code: str | None = None
    best_ratio = 0.0
    for code, entry in languages.languages.items():
        if entry["detection"]["script"] != "latin":
            continue
        stopwords = set(entry["detection"]["stopwords"])
        hits = sum(1 for t in tokens if t in stopwords)
        ratio = hits / len(tokens)
        if ratio >= MIN_STOPWORD_RATIO and ratio > best_ratio:
            best_code, best_ratio = str(code), ratio
    return best_code if best_code is not None else str(languages.default)


@dataclass(frozen=True)
class GateVerdict:
    """What the ask path does with a question: the detected language, whether the
    app answers in it, and the refusal notice when it does not."""

    language: str
    supported: bool
    notice: str


def language_gate(question: str, languages: Any) -> GateVerdict:
    """A17: an enabled language answers; a configured-but-failing (or otherwise
    not enabled) language gets the clear UNSUPPORTED_LANGUAGE notice — and the
    caller still shows keyword results."""
    code = detect_language(question, languages)
    entry = languages.languages[code]
    if entry["enabled"]:
        return GateVerdict(language=code, supported=True, notice="")
    name = str(entry["name"])
    verdict = str(entry["eval"]["verdict"])
    evidence = str(entry["eval"]["evidence"])
    notice = (
        f"UNSUPPORTED_LANGUAGE: folderchat cannot answer in {name} on this build — the "
        f"language has not passed its per-language answer eval (measured verdict: "
        f"{verdict}; the numbers are in {evidence}). Showing keyword results only: the "
        f"passages below are keyword matches from your documents, not a generated "
        f"answer. Languages enabled in config/languages.yaml are answered fully.")
    return GateVerdict(language=code, supported=False, notice=notice)
