"""Configuration: data dir, limits (validated against safe ranges), languages, model manifest."""
from __future__ import annotations

import json
import os
import pathlib
from dataclasses import dataclass
from typing import Any

import yaml

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"


class ConfigError(Exception):
    """A configuration value is missing, unknown, or outside its safe range — refused at startup."""


def data_dir() -> pathlib.Path:
    """The app's data dir (D9): the SQLite index lives here. Overridable for tests/CI."""
    env = os.environ.get("FOLDERCHAT_DATA_DIR")
    if env:
        p = pathlib.Path(env)
    else:
        p = pathlib.Path.home() / ".local" / "share" / "folderchat"
    p.mkdir(parents=True, exist_ok=True)
    return p


def models_dir() -> pathlib.Path:
    return pathlib.Path(os.environ.get("FOLDERCHAT_MODEL_DIR", PROJECT_ROOT / ".cache" / "models"))


def manifest_path() -> pathlib.Path:
    return pathlib.Path(os.environ.get("FOLDERCHAT_MANIFEST", PROJECT_ROOT / "scripts" / "model_manifest.json"))


# D12 safe ranges: a configured value outside its range is refused at startup.
LIMIT_RANGES: dict[str, tuple[int | float, int | float]] = {
    "max_file_mb": (1, 50),
    "max_pages": (10, 500),
    "max_extracted_chars": (10_000, 2_000_000),
    "max_files_per_source": (100, 20_000),
    "warn_files_per_source": (100, 20_000),
    "max_question_chars": (100, 1_000),
    "retrieve_top_k": (1, 20),
    "prompt_source_count": (1, 12),
    "answer_max_tokens": (64, 1536),
    # Ceiling raised 600 -> 3600 (owner-directed 2026-11-28: accuracy-first
    # measured budgets - the accuracy test measures the real completion time
    # and the shipped budget is that measurement + a 300 s buffer). The
    # shipped DEFAULT stays 300 s; the raise only widens the safe override
    # range so a slow-but-capable host is never forced to cut generation off.
    "answer_timeout_s": (5, 3600),
    "reserved_answer_tokens": (128, 2_048),
    # R2 conversation mode (issue #110): transient per-chat state. Safe ranges:
    # a window of 0 disables the SLM conversation window; a TTL under 5 s would
    # kill live conversations; over 24 h would break the transient posture.
    "conv_window_turns": (0, 20),
    "conv_turn_max_chars": (100, 4_000),
    "conv_ttl_s": (5, 86_400),
    "conv_max_sessions": (1, 64),
}


@dataclass(frozen=True)
class Limits:
    max_file_mb: int
    max_pages: int
    max_extracted_chars: int
    max_files_per_source: int
    warn_files_per_source: int
    max_question_chars: int
    retrieve_top_k: int
    prompt_source_count: int
    answer_max_tokens: int
    answer_timeout_s: int
    reserved_answer_tokens: int
    conv_window_turns: int
    conv_turn_max_chars: int
    conv_ttl_s: int
    conv_max_sessions: int

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024


def _limits_yaml_path() -> pathlib.Path:
    env = os.environ.get("FOLDERCHAT_LIMITS")
    return pathlib.Path(env) if env else CONFIG_DIR / "limits.yaml"


def load_limits(**overrides: Any) -> Limits:
    """Load config/limits.yaml (defaults), overlay $FOLDERCHAT_LIMITS when set (a
    partial override file is allowed — anything it omits keeps the default), validate
    every value against its safe range, and return the frozen Limits. Raises
    ConfigError on anything out of range or unknown — the caller refuses to start."""
    raw: dict[str, Any] = {}
    default_path = CONFIG_DIR / "limits.yaml"
    if default_path.is_file():
        loaded = yaml.safe_load(default_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ConfigError(f"{default_path}: limits file must be a mapping")
        raw = dict(loaded)
    path = _limits_yaml_path()
    if path != default_path and path.is_file():
        overlay = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(overlay, dict):
            raise ConfigError(f"{path}: limits file must be a mapping")
        raw.update(overlay)
    raw.update({k: v for k, v in overrides.items() if v is not None})

    problems: list[str] = []
    for key in raw:
        if key not in LIMIT_RANGES:
            problems.append(f"unknown limit: {key!r}")
    for key, (lo, hi) in LIMIT_RANGES.items():
        val = raw.get(key)
        if val is None:
            problems.append(f"missing limit: {key}")
            continue
        if not isinstance(val, int) or isinstance(val, bool) or not (lo <= val <= hi):
            problems.append(f"{key}={val!r} outside its safe range [{lo}, {hi}]")
    if problems:
        raise ConfigError("; ".join(problems))
    return Limits(**{k: raw[k] for k in LIMIT_RANGES})


@dataclass(frozen=True)
class ConversationConfig:
    """R2 (issue #110): the follow-up rewrite mode is data, gated by measurement."""
    rewrite_mode: str          # "deterministic" | "slm"
    eval_set: str
    slm_rewrite_verdict: str   # "pass" | "fail" | "not_run"
    evidence: str


def _conversation_yaml_path() -> pathlib.Path:
    env = os.environ.get("FOLDERCHAT_CONVERSATION")
    return pathlib.Path(env) if env else CONFIG_DIR / "conversation.yaml"


def load_conversation() -> ConversationConfig:
    """Load config/conversation.yaml (R2, issue #110): the follow-up rewrite
    mode is DATA with the same honest-measurement gate as the languages —
    'deterministic' ships by default (the measured resolver; its contract is
    the eval set); 'slm' (the pinned model rewriting follow-ups) is enabled
    ONLY with a recorded PASSING rewrite eval whose evidence file exists.
    Anything else is refused at startup, never silently attempted."""
    path = _conversation_yaml_path()
    if not path.is_file():
        raise ConfigError(f"{path}: conversation file not found")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict) or not isinstance(loaded.get("followup_rewrite"), dict):
        raise ConfigError(f"{path}: expected a 'followup_rewrite' mapping")
    fr: dict[str, Any] = loaded["followup_rewrite"]
    problems: list[str] = []
    mode = fr.get("mode")
    if mode not in ("deterministic", "slm"):
        problems.append(f"{path}: followup_rewrite.mode must be 'deterministic' or 'slm'")
    ev_raw = fr.get("eval")
    if not isinstance(ev_raw, dict):
        problems.append(f"{path}: missing the eval record (set, slm_rewrite_verdict, evidence)")
        ev_raw = {}
    ev: dict[str, Any] = ev_raw
    for key in ("set", "slm_rewrite_verdict", "evidence"):
        if not isinstance(ev.get(key), str) or not ev.get(key):
            problems.append(f"{path}: eval.{key} is missing")
    if isinstance(ev.get("set"), str) and not (PROJECT_ROOT / str(ev["set"])).exists():
        problems.append(f"{path}: eval.set not found: {ev.get('set')}")
    verdict = ev.get("slm_rewrite_verdict")
    if verdict not in ("pass", "fail", "not_run"):
        problems.append(f"{path}: eval.slm_rewrite_verdict must be one of pass|fail|not_run")
    if mode == "slm":
        if verdict != "pass":
            problems.append(
                f"{path}: followup_rewrite.mode is 'slm' but eval.slm_rewrite_verdict is "
                f"{verdict!r} — the SLM rewrite is enabled only with a recorded passing eval "
                "(refused at startup, never silently attempted)")
        elif not (PROJECT_ROOT / str(ev.get("evidence", ""))).is_file():
            problems.append(f"{path}: mode 'slm' with a passing verdict but the evidence file "
                            f"is missing: {ev.get('evidence')}")
    if problems:
        raise ConfigError("; ".join(problems))
    return ConversationConfig(rewrite_mode=str(mode), eval_set=str(ev.get("set")),
                             slm_rewrite_verdict=str(verdict),
                             evidence=str(ev.get("evidence")))


@dataclass(frozen=True)
class Languages:
    default: str
    languages: dict[str, dict[str, Any]]


_LANGUAGE_SCRIPTS = ("latin", "cjk")
_LANGUAGE_VERDICTS = ("pass", "fail", "not_run")


def _languages_yaml_path() -> pathlib.Path:
    env = os.environ.get("FOLDERCHAT_LANGUAGES")
    return pathlib.Path(env) if env else CONFIG_DIR / "languages.yaml"


def load_languages() -> Languages:
    """Load config/languages.yaml (D5): every configured language is data — its
    display name, its deterministic-detection data (script + function words) and
    its eval record (fixture set, corpus, measured verdict, evidence path).

    A language may claim enabled=true only with a recorded passing eval whose
    evidence file exists — a configured value the pinned components have not
    passed their eval for is REFUSED at startup (ConfigError), never silently
    attempted (the honest-measurement rule). The default language must itself be
    enabled. Raises ConfigError with every problem found."""
    path = _languages_yaml_path()
    if not path.is_file():
        raise ConfigError(f"{path}: languages file not found")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if (not isinstance(loaded, dict) or "default" not in loaded
            or not isinstance(loaded.get("languages"), dict) or not loaded["languages"]):
        raise ConfigError(f"{path}: languages file must define 'default' and a non-empty 'languages' mapping")
    problems: list[str] = []
    for code, entry in loaded["languages"].items():
        where = f"{path}: language {code!r}"
        if not isinstance(entry, dict):
            problems.append(f"{where}: entry must be a mapping")
            continue
        if not isinstance(entry.get("name"), str) or not entry.get("name"):
            problems.append(f"{where}: missing display name")
        if not isinstance(entry.get("enabled"), bool):
            problems.append(f"{where}: 'enabled' must be true or false")
        det = entry.get("detection")
        if not isinstance(det, dict):
            problems.append(f"{where}: missing detection data")
        else:
            if det.get("script") not in _LANGUAGE_SCRIPTS:
                problems.append(f"{where}: detection.script must be one of {list(_LANGUAGE_SCRIPTS)}")
            stops = det.get("stopwords")
            if (not isinstance(stops, list) or not stops
                    or not all(isinstance(s, str) and s for s in stops)):
                problems.append(f"{where}: detection.stopwords must be a non-empty list of words")
        ev = entry.get("eval")
        if not isinstance(ev, dict):
            problems.append(f"{where}: missing eval record (set, corpus, verdict, evidence)")
        else:
            if ev.get("verdict") not in _LANGUAGE_VERDICTS:
                problems.append(f"{where}: eval.verdict must be one of {list(_LANGUAGE_VERDICTS)}")
            for key in ("set", "corpus", "evidence"):
                val = ev.get(key)
                if not isinstance(val, str) or not val:
                    problems.append(f"{where}: eval.{key} is missing")
                elif not (PROJECT_ROOT / val).exists():
                    problems.append(f"{where}: eval.{key} not found: {val}")
            if entry.get("enabled") is True:
                if ev.get("verdict") != "pass":
                    problems.append(
                        f"{where}: enabled but eval.verdict is {ev.get('verdict')!r} — a language "
                        "that has not passed its per-language eval is never enabled (refused at "
                        "startup, never silently attempted)")
                elif not (PROJECT_ROOT / str(ev.get("evidence", ""))).is_file():
                    problems.append(f"{where}: enabled but the eval evidence file not found")
    default = loaded["default"]
    if default not in loaded["languages"]:
        problems.append(f"{path}: default language {default!r} is not defined")
    elif not isinstance(loaded["languages"][default], dict) \
            or loaded["languages"][default].get("enabled") is not True:
        problems.append(f"{path}: the default language {default!r} must be enabled")
    if problems:
        raise ConfigError("; ".join(problems))
    return Languages(default=str(default), languages=loaded["languages"])


def load_manifest() -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads(manifest_path().read_text(encoding="utf-8"))
    return manifest


def resolve_model_path(entry: dict[str, Any]) -> pathlib.Path:
    """The artifact to load for a manifest entry: the recorded patch output when the
    entry declares one (build-time metadata correction, sha256-pinned), else the file."""
    patch = entry.get("patch")
    models = models_dir()
    if patch and (models / patch["output_file"]).is_file():
        resolved: pathlib.Path = models / patch["output_file"]
        return resolved
    direct: pathlib.Path = models / entry["file"]
    return direct
