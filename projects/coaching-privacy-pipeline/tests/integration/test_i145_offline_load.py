"""I145 integration regression (review 2026-12-08): the ASR model load must
make NO network attempts when ``huggingface_hub`` was imported BEFORE the
adapter runs.

``huggingface_hub`` reads ``HF_HUB_OFFLINE`` once, at import time. In the
full suite GLiNER imports the hub before any ASR load, so the environment
variable ``FasterWhisperAdapter._ensure_model`` sets just-in-time is inert.
The ``WhisperModel(...)`` constructor then resolves the repo over the
network against the blocked socket; the 2026-12-08 review measured that as
7 failing ASR tests (all passing in isolation). Some huggingface_hub
releases rescue such loads with a local-file fallback after the failed
HEAD request — the load survives but only by attempting (and being denied)
the network, which is exactly the fragile behaviour this regression
forbids: the load must be ``local_files_only``.
"""
import pathlib
import sys

import pytest

pytestmark = pytest.mark.slow

PROJECT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "src"))

MODEL_DIR = PROJECT / "models" / "whisper-tiny.en"


def test_asr_load_attempts_no_network_when_hub_imported_first(monkeypatch):
    # Import GLiNER first: pulls in transformers -> huggingface_hub, so the
    # hub has already read HF_HUB_OFFLINE (absent -> False) before the
    # adapter below ever runs. This mirrors the full-suite import order that
    # the 2026-12-08 review found breaking fresh setups.
    import gliner  # noqa: F401

    assert "huggingface_hub" in sys.modules, "gliner must import huggingface_hub first"

    import coaching_privacy.asr as asr_mod
    from coaching_privacy.asr import FasterWhisperAdapter

    network_attempts = []

    class _CountingNetworkBlock:
        """Same contract as asr._NetworkBlocked, but every network attempt
        is recorded so this test can forbid them entirely."""

        def __init__(self, *args, **kwargs):
            network_attempts.append(args)
            raise OSError("network disabled during ASR")

    monkeypatch.setattr(asr_mod, "_NetworkBlocked", _CountingNetworkBlock)

    adapter = FasterWhisperAdapter(model_dir=str(MODEL_DIR))
    try:
        adapter._ensure_model()
    except Exception as exc:  # the load must not fail either
        raise AssertionError(
            f"ASR model load failed with the hub imported first "
            f"(HF_HUB_OFFLINE is inert at that point): {exc}"
        ) from exc
    assert adapter._model is not None
    assert not network_attempts, (
        f"ASR model load attempted {len(network_attempts)} network "
        "connection(s) with the hub already imported — HF_HUB_OFFLINE is "
        "read once at import and cannot rescue the load; the load must be "
        "local_files_only"
    )
