"""A17 (e2e): the ask surfaces honour the language gate end to end, on the real
index (real embedder, no SLM needed for the gate itself):

  - an enabled language is answered in that language (Spanish fixture questions
    get the Spanish key sentences — no refusal notice);
  - a configured-but-failing language is answered with the clear
    UNSUPPORTED_LANGUAGE notice and keyword results (the passages still show);
  - the SLM is never silently attempted for an unsupported language (an explicit
    --mode slm ask is refused to passages with the notice);
  - `folderchat languages` shows the configured languages, their measured eval
    verdicts and which are enabled;
  - the web UI's SSE stream carries the same gate (notice event + passages).

Deliberately no folderchat import at module level (the RED rule)."""
from __future__ import annotations

import json
import pathlib

import pytest

from tests.helpers import cli_run, sse_events, start_server, stop_server

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
QA_ES = PROJECT_ROOT / "fixtures" / "qa_es.jsonl"
QA_JA = PROJECT_ROOT / "fixtures" / "qa_ja.jsonl"


def _first_answerable(path: pathlib.Path) -> dict:
    for x in path.read_text(encoding="utf-8").splitlines():
        line = json.loads(x)
        if line["type"] == "answerable":
            return line
    raise AssertionError(f"no answerable question in {path}")


@pytest.fixture(scope="module")
def multi_dir(tmp_path_factory):
    """One data dir with both language corpora indexed (CLI surface, one embedder
    load per subprocess, not per test)."""
    d = tmp_path_factory.mktemp("lang-cli") / "data"
    r = cli_run(d, ["add", "fixtures/corpus_es"])
    assert r.returncode == 0, r.stderr
    r = cli_run(d, ["add", "fixtures/corpus_ja"])
    assert r.returncode == 0, r.stderr
    return d


def _enabled_codes() -> set[str]:
    from folderchat.config import load_languages

    return {c for c, e in load_languages().languages.items() if e["enabled"]}


# ------------------------------------------------------------------- the CLI

def test_a17_enabled_language_answered_in_that_language(multi_dir) -> None:
    """A question in an enabled language is answered in that language: the
    extractive key sentences quote the Spanish source, and no refusal notice
    appears. Runs only when the measured eval enabled the language."""
    if "es" not in _enabled_codes():
        pytest.skip("es is not enabled by the measured eval on this build")
    q = _first_answerable(QA_ES)
    r = cli_run(multi_dir, ["ask", q["question"]])
    assert r.returncode == 0, r.stderr
    assert "UNSUPPORTED_LANGUAGE" not in r.stdout, r.stdout
    span = q["gold_spans"][0]["span"]
    assert span in r.stdout, (
        f"the Spanish gold span must be surfaced in the key sentences:\n{r.stdout}")


def test_a17_unsupported_language_gets_notice_and_keyword_results(multi_dir) -> None:
    """A17 second half: a question in a configured-but-failing language gets the
    clear UNSUPPORTED_LANGUAGE notice AND keyword results (the passages still
    show — the app never goes silent), and no generated answer is attempted."""
    from folderchat.config import load_languages

    langs = load_languages()
    failing = [c for c, e in langs.languages.items()
               if not e["enabled"] and e["eval"]["verdict"] == "fail"]
    assert failing, "the config must carry a measured-failing language (the refusing branch)"
    code = failing[0]
    q = _first_answerable({"es": QA_ES, "ja": QA_JA}[code])
    r = cli_run(multi_dir, ["ask", q["question"]])
    assert r.returncode == 0, r.stderr
    assert "UNSUPPORTED_LANGUAGE" in r.stdout, (
        f"the refusal notice is missing from the answer:\n{r.stdout}")
    assert "keyword results" in r.stdout
    # keyword results: the closest passages are still shown
    assert "Closest passages" in r.stdout or "Key passages" in r.stdout, r.stdout


def test_a17_slm_mode_is_never_silently_attempted_for_unsupported(multi_dir) -> None:
    """An explicit --mode slm ask in an unsupported language is refused to the
    notice + keyword results — the pinned model is never run for a language it
    has not passed its eval in."""
    from folderchat.config import load_languages

    langs = load_languages()
    failing = [c for c, e in langs.languages.items()
               if not e["enabled"] and e["eval"]["verdict"] == "fail"]
    assert failing, "the config must carry a measured-failing language"
    code = failing[0]
    q = _first_answerable({"es": QA_ES, "ja": QA_JA}[code])
    r = cli_run(multi_dir, ["ask", q["question"], "--mode", "slm"], timeout=420)
    assert r.returncode == 0, r.stderr
    assert "UNSUPPORTED_LANGUAGE" in r.stdout, r.stdout
    assert "Closest passages" in r.stdout or "Key passages" in r.stdout, r.stdout
    # no SLM generation was attempted: the output carries the forced-passage notice
    assert "passage mode" in r.stdout, (
        "the SLM ask must be visibly forced to passage mode, not silently run:\n" + r.stdout)


def test_languages_subcommand_lists_the_configured_languages(tmp_path) -> None:
    """`folderchat languages` shows every configured language with its measured
    eval verdict and enabled state — the user-visible surface of 'adding a
    language to config/languages.yaml'."""
    from folderchat.config import load_languages

    r = cli_run(tmp_path / "data", ["languages"], timeout=120)
    assert r.returncode == 0, r.stderr
    langs = load_languages()
    for code, entry in langs.languages.items():
        assert code in r.stdout, f"{code} missing from the languages listing:\n{r.stdout}"
        assert entry["name"] in r.stdout
    assert "default" in r.stdout
    enabled = [c for c, e in langs.languages.items() if e["enabled"]]
    disabled = [c for c, e in langs.languages.items() if not e["enabled"]]
    for code in enabled:
        assert f"{code} " in r.stdout and "enabled" in r.stdout.lower()
    for code in disabled:
        assert code in r.stdout and "UNSUPPORTED_LANGUAGE" in r.stdout, (
            f"a configured-but-failing language ({code}) must be marked with its "
            f"refusal state:\n{r.stdout}")


# ------------------------------------------------------------- the web UI (SSE)

@pytest.fixture(scope="module")
def web_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("lang-web") / "data"
    r = cli_run(d, ["add", "fixtures/corpus_es"])
    assert r.returncode == 0, r.stderr
    r = cli_run(d, ["add", "fixtures/corpus_ja"])
    assert r.returncode == 0, r.stderr
    srv = start_server(d)
    yield srv
    stop_server(srv)


def test_a17_sse_unsupported_language_notice_and_passages(web_dir) -> None:
    from folderchat.config import load_languages

    langs = load_languages()
    failing = [c for c, e in langs.languages.items()
               if not e["enabled"] and e["eval"]["verdict"] == "fail"]
    assert failing, "the config must carry a measured-failing language"
    q = _first_answerable({"es": QA_ES, "ja": QA_JA}[failing[0]])
    import urllib.parse

    events = list(sse_events(web_dir.url(
        f"/ask/stream?q={urllib.parse.quote(q['question'])}&mode=passages"), timeout=300))
    kinds = [e for e, _ in events]
    assert "done" in kinds, f"the stream never finished: {kinds}"
    notices = [d for e, d in events if e == "notice"]
    assert any("UNSUPPORTED_LANGUAGE" in n for n in notices), (
        f"the SSE notice for an unsupported language is missing: {events}")
    assert any(e == "passage" for e, _ in events), "keyword results (passages) must still stream"


def test_a17_sse_enabled_language_answered_without_notice(web_dir) -> None:
    if "es" not in _enabled_codes():
        pytest.skip("es is not enabled by the measured eval on this build")
    q = _first_answerable(QA_ES)
    import urllib.parse

    events = list(sse_events(web_dir.url(
        f"/ask/stream?q={urllib.parse.quote(q['question'])}&mode=passages"), timeout=300))
    kinds = [e for e, _ in events]
    assert "done" in kinds, f"the stream never finished: {kinds}"
    notices = [d for e, d in events if e == "notice"]
    assert not any("UNSUPPORTED_LANGUAGE" in n for n in notices), f"unexpected refusal: {notices}"
    assert "keysentence" in kinds, (
        f"the Spanish question must be answered with Spanish key sentences: {kinds}")
