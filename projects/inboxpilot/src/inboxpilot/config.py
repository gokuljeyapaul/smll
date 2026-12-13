"""Path and configuration resolution (env-overridable, offline-first).

D2/D5/D7 defaults live here so the rest of the package never guesses: the data dir
(INBOXPILOT_DATA_DIR), the model cache (INBOXPILOT_MODEL_DIR - gitignored, populated
by scripts/fetch_model.py), the manifest (INBOXPILOT_MANIFEST) and the mailbox owner
(the synthetic world's owner, D7).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OWNER_ADDR = "priya@alderfinch.example"  # the mailbox owner in the synthetic world (D7)
DEFAULT_TIMEOUT_PER_THREAD_S = 300.0
PRODUCT_DEFAULT_THREADS = 4


def data_dir() -> Path:
    d = Path(os.environ.get("INBOXPILOT_DATA_DIR", str(Path.home() / ".inboxpilot")))
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_db() -> Path:
    return data_dir() / "inboxpilot.sqlite"


def model_dir() -> Path:
    return Path(os.environ.get("INBOXPILOT_MODEL_DIR", str(PROJECT_ROOT / ".cache" / "models")))


def manifest_path() -> Path:
    return Path(os.environ.get("INBOXPILOT_MANIFEST", str(PROJECT_ROOT / "scripts" / "model_manifest.json")))


def load_manifest() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(manifest_path().read_text(encoding="utf-8"))
    return data


def default_summary_engine(manifest: dict[str, Any]) -> str:
    """The measured S1 decision for the summary role ('extractive' until the SLM
    wins its bar; set by scripts/gen_s1_ship_rule.py, never hand-edited)."""
    engine = str(manifest.get("default_summary_engine") or "extractive")
    return engine if engine in {"extractive", "slm", "rewrite"} else "extractive"


def default_actions_engine(manifest: dict[str, Any]) -> str:
    """The measured S1 decision for the actions role ('rules' until the SLM
    wins its bar; set by scripts/gen_s1_ship_rule.py, never hand-edited)."""
    engine = str(manifest.get("default_actions_engine") or "rules")
    return engine if engine in {"rules", "slm", "rewrite"} else "rules"


def default_draft_engine(manifest: dict[str, Any]) -> str:
    """The measured S2 decision for the draft role ('templates' until the SLM
    wins its bar; set by scripts/gen_s2_ship_rule.py, never hand-edited)."""
    engine = str(manifest.get("default_draft_engine") or "templates")
    return engine if engine in {"templates", "slm", "rewrite"} else "templates"


# I159: the rules-first triage cascade's confidence threshold. The TUNED value
# is written into scripts/model_manifest.json by the machine (the dev-split
# tuning in the I159 evidence); this default only applies when the manifest
# carries no tuned value (fail-safe, never a silent behaviour change).
DEFAULT_CASCADE_THRESHOLD = 0.5


def cascade_threshold(manifest: dict[str, Any] | None = None) -> float:
    """The cascade's confidence threshold: rules decide at margin >= threshold,
    the residue goes to the SLM. Read from the manifest (machine-tuned on the
    fair split's DEV subset only, never the held-out eval remainder). An
    INJECTED manifest is authoritative even when empty (never mixed with the
    on-disk one)."""
    m = manifest if manifest is not None else load_manifest()
    try:
        value = float(m.get("triage_cascade_threshold", DEFAULT_CASCADE_THRESHOLD))
    except (TypeError, ValueError):
        return DEFAULT_CASCADE_THRESHOLD
    return value


# D5: which languages the drafts may reply in (config/languages.yaml; the
# enabled list is validated against the S5/A17 evals before a code is added).
LANGUAGES_CONFIG = PROJECT_ROOT / "config" / "languages.yaml"


def imap_settings() -> dict[str, object]:
    """D3's IMAP path connection settings, env-vars only (G3: credentials live
    in env vars or the OS keyring, never in git; tests use the local fake
    server's synthetic pair). Fails closed with a visible error when the host
    is not configured."""
    host = os.environ.get("INBOXPILOT_IMAP_HOST", "").strip()
    if not host:
        raise RuntimeError("no mailbox is connected: INBOXPILOT_IMAP_HOST is not set "
                           "(credentials live in env vars or the OS keyring, never in git)")
    return {
        "host": host,
        "port": int(os.environ.get("INBOXPILOT_IMAP_PORT", "993")),
        "user": os.environ.get("INBOXPILOT_IMAP_USER", ""),
        "password": os.environ.get("INBOXPILOT_IMAP_PASSWORD", ""),
        "ssl": os.environ.get("INBOXPILOT_IMAP_SSL", "1") not in ("0", "false", "no"),
        # I151: the optional custom CA bundle path for self-hosted mail servers
        # (a trust anchor added to the VERIFIED context - never a switch that
        # turns verification off); empty = the system default trust store.
        "ca_bundle": os.environ.get("INBOXPILOT_IMAP_CA_BUNDLE", "").strip(),
        "drafts_folder": os.environ.get("INBOXPILOT_DRAFTS_FOLDER", "Drafts"),
    }


def force_invalid_output() -> bool:
    """Negative-control shim (A04): corrupt every real model completion so the
    validation layer must refuse it and fall back to rules, visibly flagged."""
    return os.environ.get("INBOXPILOT_FORCE_INVALID_OUTPUT", "") == "1"
