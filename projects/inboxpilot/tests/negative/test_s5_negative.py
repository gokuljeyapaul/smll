"""S5/A17 negative controls: the language policy is fail-closed. A hand-edited
config that 'enables' a below-bar language is REFUSED (the machine's eval
verdict binds, never the hand edit); a malformed config degrades to
English-only WITH a visible flag; an unknown code is refused; and the visible
notice never silently disappears.

RED on the S4 tree: none of the guards exist."""
from __future__ import annotations

import json
import pathlib

import pytest

pytestmark = pytest.mark.fast


def _write_config(path: pathlib.Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_a_hand_edited_enable_of_a_below_bar_language_is_refused(tmp_path, monkeypatch):
    """The ship rule's verdict is the record: a config whose enabled list
    contains a language the evals measured below-bar is refused - the loader
    keeps the language disabled and raises a visible config flag."""
    from inboxpilot.config import LANGUAGES_CONFIG
    from inboxpilot.langs import languages_config_flag, load_languages_config

    import yaml

    shipped = yaml.safe_load(pathlib.Path(LANGUAGES_CONFIG).read_text(encoding="utf-8"))
    tampered = json.loads(json.dumps(shipped))
    tampered["enabled"] = list(set(tampered.get("enabled", [])) | {"te"})
    bad = tmp_path / "languages.yaml"
    _write_config(bad, tampered)
    monkeypatch.setenv("INBOXPILOT_LANGUAGES_CONFIG", str(bad))
    cfg = load_languages_config(bad)
    assert "te" not in cfg["enabled"], "the hand edit is refused, never silently obeyed"
    assert "enabled_without_eval" in languages_config_flag(), "the refusal is visible"


def test_a_malformed_config_fails_closed_with_a_visible_flag(tmp_path, monkeypatch):
    from inboxpilot.langs import enabled_languages, languages_config_flag

    bad = tmp_path / "languages.yaml"
    bad.write_text("enabled: [en, hi, {broken", encoding="utf-8")
    monkeypatch.setenv("INBOXPILOT_LANGUAGES_CONFIG", str(bad))
    assert enabled_languages() == {"en"}, "a malformed config degrades to English-only"
    assert "languages_config_invalid" in languages_config_flag()


def test_an_unknown_language_code_is_refused(tmp_path, monkeypatch):
    from inboxpilot.langs import enabled_languages, languages_config_flag, load_languages_config

    bad = tmp_path / "languages.yaml"
    _write_config(bad, {"enabled": ["en", "xx"], "candidates": [
        {"code": "xx", "status": "enabled", "name": "Not A Language"}]})
    monkeypatch.setenv("INBOXPILOT_LANGUAGES_CONFIG", str(bad))
    cfg = load_languages_config(bad)
    assert "xx" not in cfg["enabled"], "an unknown code never passes the schema"
    assert enabled_languages() == {"en"}
    assert "unknown_language_code" in languages_config_flag()


def test_a_candidate_with_the_wrong_status_shape_is_refused(tmp_path, monkeypatch):
    from inboxpilot.langs import languages_config_flag, load_languages_config

    bad = tmp_path / "languages.yaml"
    _write_config(bad, {"enabled": ["en"], "candidates": [
        {"code": "hi", "status": "maybe", "name": "Hindi"}]})
    monkeypatch.setenv("INBOXPILOT_LANGUAGES_CONFIG", str(bad))
    cfg = load_languages_config(bad)
    assert cfg["enabled"] == {"en"}
    assert "languages_config_invalid" in languages_config_flag()
