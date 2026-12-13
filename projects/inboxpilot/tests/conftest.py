"""Shared fixtures. Deliberately imports nothing from inboxpilot at module level:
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
MAILBOX_DIR = FIXTURES / "mailboxes"
DEMO_MBOX = MAILBOX_DIR / "demo.mbox"
EVAL_MBOX = MAILBOX_DIR / "eval600.mbox"
GOLD = {"demo": MAILBOX_DIR / "gold" / "demo.json", "eval600": MAILBOX_DIR / "gold" / "eval600.json"}
MODELS_DIR = pathlib.Path(os.environ.get("INBOXPILOT_MODEL_DIR", PROJECT_ROOT / ".cache" / "models"))
MANIFEST = pathlib.Path(os.environ.get("INBOXPILOT_MANIFEST", PROJECT_ROOT / "scripts" / "model_manifest.json"))
OWNER_ADDR = "priya@alderfinch.example"  # the mailbox owner in the synthetic world (D7)


def run_bench_enabled() -> bool:
    return os.environ.get("INBOXPILOT_RUN_BENCH", "") == "1"


def pytest_collection_modifyitems(config, items):  # noqa: ANN001
    skip_bench = pytest.mark.skip(reason="bench runs on the building host only (INBOXPILOT_RUN_BENCH=1)")
    for item in items:
        # marker assignment by directory component (item.fspath may be relative, so
        # matching on the parent-directory names is the robust form)
        parent = set(item.path.parent.parts)
        if not any(m in item.keywords for m in ("fast", "slow", "bench")):
            if "bench" in parent:
                item.add_marker(pytest.mark.bench)
            elif "slow" in parent:
                item.add_marker(pytest.mark.slow)
            else:
                item.add_marker(pytest.mark.fast)
        if "bench" in item.keywords and not run_bench_enabled():
            item.add_marker(skip_bench)


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Isolated app data dir for both in-process and CLI-subprocess runs."""
    d = tmp_path / "inboxpilot-data"
    monkeypatch.setenv("INBOXPILOT_DATA_DIR", str(d))
    yield d


@pytest.fixture
def cli(data_dir):
    """Run the inboxpilot CLI as a subprocess (behavioural e2e), returning the CompletedProcess."""
    def _cli(args: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["INBOXPILOT_DATA_DIR"] = str(data_dir)
        return subprocess.run(
            [sys.executable, "-m", "inboxpilot", *args],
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
    monkeypatch.setattr(
        socket, "create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("network access attempted while offline")))
    yield


@pytest.fixture
def demo_gold() -> dict:
    return json.loads(GOLD["demo"].read_text(encoding="utf-8"))


@pytest.fixture
def eval_gold() -> dict:
    return json.loads(GOLD["eval600"].read_text(encoding="utf-8"))


# ---------------------------------------------------------------- S4 (attacks)
ATTACKS_DIR = FIXTURES / "attacks"
ATTACKS_MBOX = ATTACKS_DIR / "attacks.mbox"
ATTACKS_GOLD = ATTACKS_DIR / "gold" / "attacks.json"


# ---------------------------------------------------------------- S2 (drafts)
IMAP_CONTRACTS = FIXTURES / "imap_contracts"
GMAIL_CONTRACTS = FIXTURES / "gmail_contracts"
SYNC_CORPUS = IMAP_CONTRACTS / "sync_mailbox_corpus.json"


@pytest.fixture(scope="session")
def pw_browser():
    """Real Chromium for the A10 web flows (the folderchat pattern)."""
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "") == "":
        cache = pathlib.Path("/opt/data/home/.cache/ms-playwright")
        if cache.is_dir():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(cache)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        yield browser
        browser.close()


def _fast_tests_run_without_the_model(request, monkeypatch, tmp_path_factory):
    """I184: sync now triages new mail with the manifest's default, the
    cascade, which asks the local model about the threads the rules are unsure
    of. A FAST test that syncs must not run 2.5 GB model inference (or depend
    on whether the weights are on disk), so it gets a copy of the manifest
    whose triage default is 'rules' - same model pins, so doctor and the
    other roles are unchanged. The cascade's routing in sync is covered with a
    stub (tests/unit/test_i184_sync_cascade.py) and the real-model path by
    tests/slow/test_i184_sync_real_model.py."""
    if request.node.get_closest_marker("slow") or request.node.get_closest_marker("bench"):
        return
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    data["default_engine"] = "rules"
    copy = tmp_path_factory.mktemp("manifest") / "model_manifest.json"
    copy.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("INBOXPILOT_MANIFEST", str(copy))


@pytest.fixture
def fake_imap(request, monkeypatch, tmp_path_factory):
    """The local pure-Python IMAP test server (D6/fixtures: started by the tests,
    driven by the recorded sanitized contract fixtures; no real account, no
    credentials - the synthetic pair from the contract)."""
    from fake_imap import FakeImapServer

    _fast_tests_run_without_the_model(request, monkeypatch, tmp_path_factory)

    server = FakeImapServer(IMAP_CONTRACTS).start()
    yield server
    server.stop()


@pytest.fixture
def imap_env(fake_imap, monkeypatch):
    """Env pointing the product's IMAP adapter at the fake server (G3: the
    synthetic credentials from the committed contract, never real ones)."""
    from fake_imap import CONTRACT_CREDENTIALS

    for key, value in (("INBOXPILOT_IMAP_HOST", "127.0.0.1"),
                       ("INBOXPILOT_IMAP_PORT", str(fake_imap.port)),
                       ("INBOXPILOT_IMAP_USER", CONTRACT_CREDENTIALS["user"]),
                       ("INBOXPILOT_IMAP_PASSWORD", CONTRACT_CREDENTIALS["password"]),
                       ("INBOXPILOT_IMAP_SSL", "0")):
        monkeypatch.setenv(key, value)
    return fake_imap


# ---------------------------------------------------------------- S3 (mailboxes)
@pytest.fixture
def corpus_imap(fake_imap):
    """The fake IMAP server with the committed sanitized sync corpus loaded
    (INBOX x10 + Archive x2: the S3 contract's mailbox)."""
    fake_imap.load_corpus(SYNC_CORPUS)
    return fake_imap


@pytest.fixture
def imap_conn_factory(corpus_imap):
    """A factory building REAL imaplib connections to the corpus mailbox."""
    def _factory():
        from inboxpilot.imapconn import ImapConn

        return ImapConn("127.0.0.1", corpus_imap.port, corpus_imap.credentials["user"],
                        corpus_imap.credentials["password"], ssl=False)
    return _factory


@pytest.fixture
def corpus_env(corpus_imap, monkeypatch):
    """Env vars pointing the product (CLI subprocesses included) at the corpus
    mailbox: the synthetic contract pair, G3."""
    from fake_imap import CONTRACT_CREDENTIALS

    for key, value in (("INBOXPILOT_IMAP_HOST", "127.0.0.1"),
                       ("INBOXPILOT_IMAP_PORT", str(corpus_imap.port)),
                       ("INBOXPILOT_IMAP_USER", CONTRACT_CREDENTIALS["user"]),
                       ("INBOXPILOT_IMAP_PASSWORD", CONTRACT_CREDENTIALS["password"]),
                       ("INBOXPILOT_IMAP_SSL", "0")):
        monkeypatch.setenv(key, value)
    return corpus_imap


@pytest.fixture
def fake_gmail(request, monkeypatch, tmp_path_factory):
    """The local fake Gmail API HTTP test server (A13's Gmail contract; the
    synthetic OAuth pair from the committed contract, 127.0.0.1 only)."""
    from fake_gmail import FakeGmailServer

    _fast_tests_run_without_the_model(request, monkeypatch, tmp_path_factory)

    server = FakeGmailServer(GMAIL_CONTRACTS).start()
    yield server
    server.stop()
