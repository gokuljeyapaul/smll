"""A17 (unit): languages configurable in config/languages.yaml, within the model's
limits. An enabled language has passed its per-language eval (answer + retrieval,
measured with the real pinned components on this project's fixtures); a configured
language that has not is answered with a clear UNSUPPORTED_LANGUAGE notice and
keyword results — never a silently attempted answer.

Deliberately no folderchat import at module level: at RED time every test fails
per-test on the missing behaviour, not at collection."""
from __future__ import annotations

import json
import os
import pathlib

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
QA_EN = PROJECT_ROOT / "fixtures" / "qa.jsonl"
QA_ES = PROJECT_ROOT / "fixtures" / "qa_es.jsonl"
QA_JA = PROJECT_ROOT / "fixtures" / "qa_ja.jsonl"
LANG_YAML = PROJECT_ROOT / "config" / "languages.yaml"


def _qa_lines(path: pathlib.Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _load_languages():
    from folderchat.config import load_languages

    return load_languages()


def _write_languages_yaml(tmp_path: pathlib.Path, body: str) -> pathlib.Path:
    p = tmp_path / "languages.yaml"
    p.write_text(body, encoding="utf-8")
    return p


# ------------------------------------------------------------------ the config

def test_config_carries_the_language_schema() -> None:
    """config/languages.yaml is data (D5): every configured language carries its
    display name, detection data (script + function words) and its eval record
    (fixture set, corpus, measured verdict, evidence path)."""
    langs = _load_languages()
    assert langs.default == "en"
    for code in ("en", "es", "ja"):
        entry = langs.languages[code]
        assert entry["name"], f"{code}: missing display name"
        det = entry["detection"]
        assert det["script"] in ("latin", "cjk"), f"{code}: bad script {det['script']!r}"
        assert isinstance(det["stopwords"], list) and det["stopwords"], f"{code}: no stopwords"
        ev = entry["eval"]
        assert ev["verdict"] in ("pass", "fail", "not_run"), f"{code}: bad verdict {ev['verdict']!r}"
        assert pathlib.Path(PROJECT_ROOT, ev["evidence"]).is_file(), f"{code}: eval evidence missing"
        assert pathlib.Path(PROJECT_ROOT, ev["set"]).is_file(), f"{code}: eval set missing"
        assert pathlib.Path(PROJECT_ROOT, ev["corpus"]).is_dir(), f"{code}: eval corpus missing"


def test_enabled_language_has_passed_its_eval() -> None:
    """enabled=true is only allowed with a recorded passing eval — anything else
    is refused at startup (never silently attempted)."""
    from folderchat.config import ConfigError

    langs = _load_languages()
    for code, entry in langs.languages.items():
        if entry["enabled"]:
            assert entry["eval"]["verdict"] == "pass", (
                f"{code}: enabled but eval verdict is {entry['eval']['verdict']!r}")
            assert pathlib.Path(PROJECT_ROOT, entry["eval"]["evidence"]).is_file()


def test_enabled_without_pass_is_refused_at_startup(tmp_path, monkeypatch) -> None:
    """A language claiming enabled=true without a passing eval is refused at
    startup with a clear ConfigError."""
    from folderchat.config import ConfigError

    y = _write_languages_yaml(tmp_path, """\
default: en
languages:
  xx:
    name: Test
    enabled: true
    eval: {set: fixtures/qa.jsonl, corpus: fixtures/corpus, verdict: fail, evidence: docs/evidence/S4/eval/ja.json}
    detection: {script: latin, stopwords: [the, of]}
""")
    monkeypatch.setenv("FOLDERCHAT_LANGUAGES", str(y))
    with pytest.raises(ConfigError, match="xx"):
        _load_languages()


def test_enabled_with_missing_evidence_is_refused_at_startup(tmp_path, monkeypatch) -> None:
    from folderchat.config import ConfigError

    y = _write_languages_yaml(tmp_path, """\
default: en
languages:
  xx:
    name: Test
    enabled: true
    eval: {set: fixtures/qa.jsonl, corpus: fixtures/corpus, verdict: pass, evidence: docs/evidence/S4/eval/nope.json}
    detection: {script: latin, stopwords: [the, of]}
""")
    monkeypatch.setenv("FOLDERCHAT_LANGUAGES", str(y))
    with pytest.raises(ConfigError, match="evidence"):
        _load_languages()


def test_malformed_language_entry_is_refused_at_startup(tmp_path, monkeypatch) -> None:
    from folderchat.config import ConfigError

    y = _write_languages_yaml(tmp_path, """\
default: en
languages:
  xx:
    name: Test
    enabled: false
    detection: {script: latin}
""")
    monkeypatch.setenv("FOLDERCHAT_LANGUAGES", str(y))
    with pytest.raises(ConfigError, match="stopwords"):
        _load_languages()
    y2 = _write_languages_yaml(tmp_path / "second.yaml", """\
default: en
languages:
  xx:
    name: Test
    enabled: false
    eval: {set: fixtures/qa.jsonl, corpus: fixtures/corpus, verdict: fail, evidence: docs/evidence/S4/eval/ja.json}
    detection: {script: braille, stopwords: [the]}
""")
    monkeypatch.setenv("FOLDERCHAT_LANGUAGES", str(y2))
    with pytest.raises(ConfigError, match="script"):
        _load_languages()


def test_default_language_must_be_enabled(tmp_path, monkeypatch) -> None:
    from folderchat.config import ConfigError

    y = _write_languages_yaml(tmp_path, """\
default: xx
languages:
  xx:
    name: Test
    enabled: false
    eval: {set: fixtures/qa.jsonl, corpus: fixtures/corpus, verdict: fail, evidence: docs/evidence/S4/eval/ja.json}
    detection: {script: latin, stopwords: [the, of]}
""")
    monkeypatch.setenv("FOLDERCHAT_LANGUAGES", str(y))
    with pytest.raises(ConfigError, match="default"):
        _load_languages()


# --------------------------------------------------------------- detection

def test_detection_identifies_every_fixture_question_language() -> None:
    """The deterministic detector (script + configured function words) identifies
    the language of every question in the per-language eval sets: the confusion
    matrix on this project's fixtures has no errors."""
    from folderchat.langs import detect_language

    langs = _load_languages()
    for path, expected in ((QA_ES, "es"), (QA_JA, "ja"), (QA_EN, "en")):
        for line in _qa_lines(path):
            if line["type"] != "answerable":
                continue
            got = detect_language(line["question"], langs)
            assert got == expected, (
                f"{line['id']} detected {got!r}, expected {expected!r}: {line['question']!r}")


def test_detection_falls_back_to_the_default_language_when_inconclusive() -> None:
    """Too little signal to judge (very few function words / no letters) fails to
    the configured default — never to a refusal of an English question."""
    from folderchat.langs import detect_language

    langs = _load_languages()
    assert detect_language("", langs) == "en"
    assert detect_language("travel 2026 limit", langs) == "en"
    assert detect_language("123 456", langs) == "en"


# -------------------------------------------------------------------- the gate

def test_gate_supports_enabled_languages_without_notice() -> None:
    from folderchat.langs import language_gate

    langs = _load_languages()
    verdict = language_gate("What is the travel reimbursement limit?", langs)
    assert verdict.language == "en" and verdict.supported and verdict.notice == ""
    if langs.languages["es"]["enabled"]:
        v = language_gate("¿Cuál es el límite de reembolso de gastos de viaje?", langs)
        assert v.language == "es" and v.supported and v.notice == ""


def test_gate_refuses_a_configured_but_failing_language() -> None:
    """A17: a configured-but-failing language gets a clear UNSUPPORTED_LANGUAGE
    notice that names the language, points at the measured evidence, and says
    keyword results are shown instead."""
    from folderchat.langs import language_gate

    langs = _load_languages()
    failing = [c for c, e in langs.languages.items()
               if not e["enabled"] and e["eval"]["verdict"] == "fail"]
    assert failing, "the config must carry at least one measured-failing language (A17's refusing branch)"
    code = failing[0]
    question = next(l["question"] for l in _qa_lines(
        {"es": QA_ES, "ja": QA_JA, "en": QA_EN}[code]) if l["type"] == "answerable")
    verdict = language_gate(question, langs)
    assert verdict.language == code
    assert not verdict.supported
    assert "UNSUPPORTED_LANGUAGE" in verdict.notice
    assert langs.languages[code]["name"] in verdict.notice
    assert "keyword results" in verdict.notice
    assert langs.languages[code]["eval"]["evidence"] in verdict.notice


# ------------------------------------------- the committed per-language evals

def _eval_json(code: str) -> dict:
    langs = _load_languages()
    return json.loads(pathlib.Path(
        PROJECT_ROOT, langs.languages[code]["eval"]["evidence"]).read_text(encoding="utf-8"))


def test_committed_evals_back_every_configured_language() -> None:
    """Every configured language has a committed per-language eval with the real
    pinned components: retrieval (recall@8, the A03 bar), the shipped answer path
    (gold-span surfacing in the extractive key sentences), and the SLM's own
    measured language capability (the ship-rule bars) — recorded, never assumed."""
    langs = _load_languages()
    for code in langs.languages:
        doc = _eval_json(code)
        assert doc["language"] == code
        bars = doc["bars"]
        assert bars["retrieval_recall_at_8"] == 0.90
        assert bars["answer_span_surfacing"] == 0.80
        ret, ans = doc["retrieval"], doc["answer"]
        assert ret["hybrid"]["questions"] >= 10, f"{code}: retrieval eval too small to mean anything"
        assert ret["pass"] == (ret["hybrid"]["recall_at_k"] >= bars["retrieval_recall_at_8"])
        assert ans["pass"] == (ans["surfacing_rate"] >= bars["answer_span_surfacing"])
        assert doc["verdict"] == ("pass" if ret["pass"] and ans["pass"] else "fail")
        assert doc["verdict"] == langs.languages[code]["eval"]["verdict"]


def test_slm_language_capability_is_measured_not_assumed() -> None:
    """The pinned model's per-language behaviour is measured on the language's own
    fixtures (raw per-question captures committed) and the ship-rule verdict is
    recorded honestly — the SLM's numbers are published whatever they are, and an
    SLM that failed its eval in a language is never claimed to answer it."""
    langs = _load_languages()
    for code in langs.languages:
        doc = _eval_json(code)
        slm = doc["slm"]
        assert slm["measured"] is True, f"{code}: the SLM eval must be a real measurement"
        assert slm["model"] and slm["subset_ids"]
        for key in ("answer_f1", "citation_precision", "abstention_f1"):
            assert isinstance(slm[key], (int, float)), f"{code}: slm.{key} missing"
        per_q = slm["per_question"]
        assert len(per_q) == len(slm["subset_ids"]), f"{code}: raw captures incomplete"
        for rec in per_q:
            assert "raw" in rec and "question" in rec, f"{code}: raw capture missing fields"
        rule = slm["ship_rule"]
        met = (slm["citation_precision"] >= rule["citation_precision"]
               and slm["abstention_f1"] >= rule["abstention_f1"]
               and slm["answer_f1"] >= slm["baseline_answer_f1"]
               + rule["answer_f1_margin_over_baseline_pp"])
        assert slm["ship_rule_pass"] == met, f"{code}: ship-rule verdict inconsistent with its numbers"


def test_supported_languages_pass_their_evals_and_are_answered() -> None:
    """A17 first half: every enabled language's committed eval verdict is pass
    (retrieval + the shipped answer path both above their bars)."""
    langs = _load_languages()
    enabled = [c for c, e in langs.languages.items() if e["enabled"]]
    assert "en" in enabled
    for code in enabled:
        assert _eval_json(code)["verdict"] == "pass", f"{code}: enabled but eval failed"
