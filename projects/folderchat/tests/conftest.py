"""Shared fixtures. Deliberately imports nothing from folderchat at module level:
at RED time every test must fail per-test on the missing behaviour, not die at collection."""
from __future__ import annotations

import json
import os
import pathlib
import socket
import subprocess
import sys

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURES = PROJECT_ROOT / "fixtures"
CORPUS = FIXTURES / "corpus"
QA = FIXTURES / "qa.jsonl"
MODELS_DIR = pathlib.Path(os.environ.get("FOLDERCHAT_MODEL_DIR", PROJECT_ROOT / ".cache" / "models"))
MANIFEST = pathlib.Path(os.environ.get("FOLDERCHAT_MANIFEST", PROJECT_ROOT / "scripts" / "model_manifest.json"))


def run_bench_enabled() -> bool:
    return os.environ.get("FOLDERCHAT_RUN_BENCH", "") == "1"


def pytest_collection_modifyitems(config, items):  # noqa: ANN001
    skip_bench = pytest.mark.skip(reason="bench runs on the building host only (FOLDERCHAT_RUN_BENCH=1)")
    for item in items:
        path = str(item.fspath).replace("\\", "/")
        # explicit markers win; otherwise assign by directory
        if not any(m in item.keywords for m in ("fast", "slow", "bench")):
            if "/tests/bench/" in path:
                item.add_marker(pytest.mark.bench)
            elif "/tests/unit/" in path or "/tests/negative/" in path:
                item.add_marker(pytest.mark.fast)
            else:
                item.add_marker(pytest.mark.slow)
        if "bench" in item.keywords and not run_bench_enabled():
            item.add_marker(skip_bench)


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Isolated app data dir for both in-process and CLI-subprocess runs."""
    d = tmp_path / "folderchat-data"
    monkeypatch.setenv("FOLDERCHAT_DATA_DIR", str(d))
    yield d


@pytest.fixture
def cli(data_dir):
    """Run the folderchat CLI as a subprocess (behavioural e2e), returning the CompletedProcess."""
    def _cli(args: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["FOLDERCHAT_DATA_DIR"] = str(data_dir)
        return subprocess.run(
            [sys.executable, "-m", "folderchat", *args],
            cwd=str(PROJECT_ROOT), env=env, capture_output=True, text=True, timeout=timeout,
        )
    return _cli


@pytest.fixture
def offline(monkeypatch):
    """Refuse any socket creation: whatever runs under this fixture must work with no network."""
    class NoNetwork(socket.socket):
        def __init__(self, *a, **kw):  # noqa: ANN002, ANN003
            raise AssertionError("network access attempted while offline guard is active")

    monkeypatch.setattr(socket, "socket", NoNetwork)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("network")))
    yield


@pytest.fixture
def corpus_path():
    assert CORPUS.is_dir(), f"fixture corpus missing at {CORPUS}"
    return CORPUS


@pytest.fixture
def qa_lines():
    assert QA.is_file(), f"fixtures/qa.jsonl missing at {QA}"
    return [json.loads(line) for line in QA.read_text(encoding="utf-8").splitlines() if line.strip()]


@pytest.fixture
def answer_model_path():
    """Path of the pinned answer-role model file, skipping the test when not fetched."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.suffix == ".json" else None
    if manifest is None:  # pragma: no cover - manifest always exists in-tree
        manifest = json.loads((PROJECT_ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
    entry = manifest["roles"]["answer"]
    if entry.get("url") is None:
        pytest.skip("answer role is the BM25 baseline (passages mode); no answer model to load")
    p = MODELS_DIR / entry["file"]
    if not p.is_file():
        pytest.skip(f"answer model not fetched: {p}")
    return p


@pytest.fixture
def load_engine():
    """Factory: AnswerEngine over the real pinned model with overridable runtime knobs."""
    def _load(**overrides):
        import json as _json

        from folderchat.answer import AnswerEngine
        from folderchat.config import resolve_model_path

        manifest = _json.loads(MANIFEST.read_text(encoding="utf-8"))
        return AnswerEngine(manifest, model_path=resolve_model_path(manifest["roles"]["answer"]), **overrides)
    return _load


def pytest_configure(config):  # noqa: ANN001
    config.addinivalue_line("markers", "fast: no model inference")
    config.addinivalue_line("markers", "slow: real model inference")
    config.addinivalue_line("markers", "bench: full evals on the building host only")

# ---------------------------------------------------------------------------
# S1: web server + browser fixtures (helpers in tests/helpers.py)
# ---------------------------------------------------------------------------
from tests.helpers import cli_run, start_server, stop_server  # noqa: E402


@pytest.fixture
def server_factory(tmp_path):
    """Per-test `folderchat serve` instances (fresh data dirs; auto-teardown)."""
    handles = []

    def _factory(lan: bool = False, limits_file=None):
        data_dir = tmp_path / f"data-{len(handles)}"
        data_dir.mkdir(parents=True, exist_ok=True)
        handle = start_server(data_dir, lan=lan, limits_file=limits_file)
        handles.append(handle)
        return handle

    yield _factory
    for h in handles:
        stop_server(h)


@pytest.fixture(scope="session")
def localhost_server_factory(tmp_path_factory):
    """Lazy session factory: the default-mode server for web e2e (corpus indexed once).
    Lazy so a RED failure surfaces inside a test (FAILED), not as a setup ERROR."""
    state: dict = {}

    def get():
        if "srv" not in state:
            data_dir = tmp_path_factory.mktemp("web-local") / "data"
            r = cli_run(data_dir, ["add", "fixtures/corpus"])
            assert r.returncode == 0, r.stderr
            state["srv"] = start_server(data_dir)
        return state["srv"]

    yield get
    if "srv" in state:
        stop_server(state["srv"])


@pytest.fixture(scope="session")
def lan_server_factory(tmp_path_factory):
    """Lazy session factory: the --lan server for web e2e (corpus indexed once, token-gated)."""
    state: dict = {}

    def get(with_corpus: bool = True):
        if "srv" not in state:
            data_dir = tmp_path_factory.mktemp("web-lan") / "data"
            if with_corpus:
                r = cli_run(data_dir, ["add", "fixtures/corpus"])
                assert r.returncode == 0, r.stderr
            state["srv"] = start_server(data_dir, lan=True)
        return state["srv"]

    yield get
    if "srv" in state:
        stop_server(state["srv"])


@pytest.fixture(scope="session")
def pw_browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        yield browser
        browser.close()


# --------------------------------------------------------------------------- S2
DRIVE_MIRROR = FIXTURES / "drive_synced" / "mirror" / "GoogleDrive-fixture@example.com"
DRIVE_CONTRACTS = FIXTURES / "drive_contracts"


@pytest.fixture(scope="session")
def shared_embedder():
    """The real pinned embedding model, loaded ONCE for the Drive unit tests.

    Sync behaviour may never be stubbed (AGENTS: stubs are not evidence for
    sync), so these tests run the real embedder; sharing one loaded instance
    keeps the Drive suite inside the CI budget."""
    from folderchat.embedder import load_embedder

    return load_embedder()


@pytest.fixture
def drive_root(tmp_path):
    """A mutable copy of the synthetic Drive for desktop mirror fixture."""
    import shutil

    dst = tmp_path / "GoogleDrive-fixture@example.com"
    shutil.copytree(DRIVE_MIRROR, dst)
    return dst


@pytest.fixture
def mem_keyring():
    """An in-memory keyring backend installed as the process backend (test-only)."""
    from tests.fake_drive import MemoryKeyring

    mk = MemoryKeyring()
    mk.install()
    return mk
