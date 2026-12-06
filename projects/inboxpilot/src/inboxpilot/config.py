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


def force_invalid_output() -> bool:
    """Negative-control shim (A04): corrupt every real model completion so the
    validation layer must refuse it and fall back to rules, visibly flagged."""
    return os.environ.get("INBOXPILOT_FORCE_INVALID_OUTPUT", "") == "1"
