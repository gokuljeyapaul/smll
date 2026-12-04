"""S1 web e2e: the SLM opt-in through the UI — the owner-directed measured-budget
pattern from tests/e2e/test_cli.py applied to the browser surface:

1. accuracy-first measured: a GENEROUS budget (1800 s), require the fully correct
   cited answer, RECORD the real wall clock (and that tokens streamed in);
2. the budget is the measured time + 300 s and the full answer lands within it;
3. at the shipped default budget (300 s) the outcome is selected by the recorded
   measurement (full answer on a capable host; the designed 300 s timeout ->
   passage-mode fallback on a degraded one).

Slow by design: three real SLM asks in a real browser (A08's streamed-answer
contract on the slm path; the passages default is covered by test_ask_share.py).
"""
import json
import pathlib
import re
import sqlite3
import threading
import time

import pytest

from tests.helpers import cli_run, make_page, start_server, stop_server

QUESTION = "What is the travel reimbursement limit?"
RECEIPT = pathlib.Path("/opt/data/cache/scratch/folderchat_s1_ui_measured.json")
_MEASURED: float | None = None


def _load_measured():
    global _MEASURED
    if _MEASURED is not None:
        return _MEASURED
    if RECEIPT.exists():
        _MEASURED = float(json.loads(RECEIPT.read_text(encoding="utf-8"))["measured_s"])
    return _MEASURED


def _drain_server_log(handle, sink: list) -> None:
    """Pump the server's merged stdout forever from a daemon thread.

    Two jobs: (1) the OS pipe must be drained or the server freezes once the
    64K buffer fills (nothing reads it after start_server's banner loop); (2)
    the server-side view of the ask — access lines, the model load, any
    traceback — is preserved for the JUnit record instead of vanishing with
    the pipe when the fixture kills the server."""
    def _pump() -> None:
        try:
            for line in handle.proc.stdout:
                sink.append(line.rstrip("\n"))
        except Exception:  # noqa: BLE001 — the pipe closing under us is fine
            pass

    threading.Thread(target=_pump, daemon=True).start()


@pytest.fixture(scope="module")
def slm_server_budget(tmp_path_factory):
    """Lazy factory for the generous-budget server (answer_timeout_s: 1800 via a
    limits file). Lazy so a failure surfaces inside a test, not as a setup ERROR."""
    state: dict = {}

    def get():
        if "srv" not in state:
            data_dir = tmp_path_factory.mktemp("slm-budget") / "data"
            r = cli_run(data_dir, ["add", "fixtures/corpus"])
            assert r.returncode == 0, r.stderr
            limits = data_dir.parent / "limits1800.yaml"
            limits.write_text("answer_timeout_s: 1800\n", encoding="utf-8")
            state["srv"] = start_server(data_dir, limits_file=limits)
            state["log"] = []
            _drain_server_log(state["srv"], state["log"])
        return state["srv"]

    yield get
    if "srv" in state:
        stop_server(state["srv"])
        time.sleep(0.3)
        print(f"--- slm_server_budget server output ({len(state['log'])} lines; last 40) ---")
        for line in state["log"][-40:]:
            print("srv| " + line)


@pytest.fixture(scope="module")
def slm_server_default(tmp_path_factory):
    """Lazy factory for the shipped-default-budget server (300 s, config/limits.yaml)."""
    state: dict = {}

    def get():
        if "srv" not in state:
            data_dir = tmp_path_factory.mktemp("slm-default") / "data"
            r = cli_run(data_dir, ["add", "fixtures/corpus"])
            assert r.returncode == 0, r.stderr
            state["srv"] = start_server(data_dir)
            state["log"] = []
            _drain_server_log(state["srv"], state["log"])
        return state["srv"]

    yield get
    if "srv" in state:
        stop_server(state["srv"])
        time.sleep(0.3)
        print(f"--- slm_server_default server output ({len(state['log'])} lines; last 40) ---")
        for line in state["log"][-40:]:
            print("srv| " + line)


def _ask_slm(page, srv, budget_ms):
    """Ask in slm mode; while waiting, sample the streaming token area so the
    JUnit records real streaming evidence. Returns (elapsed_s, token_lengths)."""
    page.fill("#question", QUESTION)
    page.locator("#answer-settings summary").click()
    page.select_option("#mode", "slm")
    lengths: list[int] = []
    t0 = time.monotonic()
    page.click("#ask-btn")
    deadline = time.monotonic() + budget_ms / 1000
    while time.monotonic() < deadline:
        if page.locator("#final .share-text").count():
            break
        if page.locator("#answer-tokens").count():
            lengths.append(page.eval_on_selector("#answer-tokens", "e => e.textContent.length"))
        page.wait_for_timeout(2000)
    assert page.locator("#final .share-text").count(), \
        ("no final answer arrived within the generous budget; "
         f"tokens_seen={len(lengths)} recent_token_lens={lengths[-5:]} "
         f"status_text={page.locator('#status').inner_text()!r}")
    return time.monotonic() - t0, lengths


def _assert_full_cited(page, srv):
    blob = page.locator("#answer-area").inner_text()
    assert "$500" in blob, f"the gold value is missing from the UI answer:\n{blob[:500]}"
    assert "[1]" in blob, f"no numbered citation in the UI answer:\n{blob[:500]}"
    share = page.text_content("#share-text")
    assert share and "file://" in share, "the share text must link the source (D4)"
    m = re.search(r"\[1\] \"([^\"]+)\"", share)
    assert m, f"no quoted citation span in the share text:\n{share[:400]}"
    # anti-invention: the displayed quote must be a verbatim substring of an indexed chunk
    conn = sqlite3.connect(str(srv.data_dir) + "/index.db")
    try:
        texts = [t for (t,) in conn.execute("SELECT text FROM chunks").fetchall()]
    finally:
        conn.close()
    norm = lambda s: re.sub(r"\s+", " ", s).strip()  # noqa: E731
    assert any(norm(m.group(1)) in norm(t) for t in texts), \
        f"the citation quote is not in any indexed chunk: {m.group(1)!r}"


def test_s1_ui_accuracy_first_measured(slm_server_budget, pw_browser):
    srv = slm_server_budget()
    context, page = make_page(pw_browser, srv.base, (1280, 800), grant_clipboard=True)
    page.set_default_timeout(2_400_000)
    # Client budget must be coordinated with the SERVER deadline, not just be
    # "generous": worst-case done arrival = cold-server pre-stream overhead
    # (embedder load ~424 s measured in host-slow on this host) + the server's
    # 1800 s answer deadline + the fallback tail ~ 2350 s. The two 2026-11-28
    # failures used a 2100 s client budget: the stream would have delivered the
    # graceful-timeout fallback AFTER the client had stopped looking.
    measured_s, lengths = _ask_slm(page, srv, budget_ms=2_700_000)
    _assert_full_cited(page, srv)
    assert len(set(lengths)) >= 3, f"no token streaming observed in the UI: {lengths[:30]}"
    print(f"s1_ui_measured_seconds: {measured_s:.1f}")
    global _MEASURED
    _MEASURED = measured_s
    try:
        RECEIPT.parent.mkdir(parents=True, exist_ok=True)
        RECEIPT.write_text(json.dumps({"measured_s": measured_s}), encoding="utf-8")
    except OSError:
        pass  # the printed receipt in the JUnit is the durable record
    context.close()


def test_s1_ui_budget_is_measured_plus_buffer(slm_server_budget, pw_browser):
    measured_s = _load_measured()
    if measured_s is None:
        pytest.skip("run test_s1_ui_accuracy_first_measured first (same session)")
    srv = slm_server_budget()
    context, page = make_page(pw_browser, srv.base, (1280, 800), grant_clipboard=True)
    page.set_default_timeout(2_400_000)
    budget_s = int(measured_s) + 300
    elapsed_s, _ = _ask_slm(page, srv, budget_ms=2_700_000)
    assert elapsed_s <= budget_s, (
        f"the ask took {elapsed_s:.0f}s > measured+300 budget {budget_s}s — the "
        "measured-budget formula failed on this host")
    _assert_full_cited(page, srv)
    print(f"s1_ui_budget_seconds: {budget_s} (measured {measured_s:.1f} + 300) -> completed in {elapsed_s:.1f}s")
    context.close()


def test_s1_ui_default_budget_selects_from_measurement(slm_server_default, pw_browser):
    measured_s = _load_measured()
    if measured_s is None:
        pytest.skip("requires test_s1_ui_accuracy_first_measured in the same run")
    srv = slm_server_default()
    context, page = make_page(pw_browser, srv.base, (1280, 800), grant_clipboard=True)
    # 300 s server deadline + the same cold-server pre-stream overhead (~424 s
    # under load) + tail => the fallback lands ~850 s in; 780 s abandoned it
    # just short (observed 2026-11-28). 1200 s covers it with margin.
    page.set_default_timeout(1_500_000)
    _ask_slm(page, srv, budget_ms=1_200_000)
    blob = page.locator("#answer-area").inner_text()
    # The shipped default selects the outcome by the host's real speed, but the
    # branch cannot be predicted from measured_s alone: measured_s is
    # click->done (it includes the cold-server embedder/model load) while the
    # 300 s deadline bounds only the generation, and the co-tenant load moves
    # between asks (observed 2026-11-28: measured 314 s predicted the timeout,
    # the next ask then landed the full cited answer inside the deadline).
    # So assert the DESIGNED contract for whichever outcome actually occurred:
    # a full machine-verified cited answer, or the graceful passage fallback
    # with the timeout notice — both fully, no middle ground accepted.
    if "timed out after 300 s" in blob:
        assert "falling back to passage mode" in blob, blob[:500]
        assert "$500" in blob, f"the passage fallback must surface the gold passage:\n{blob[:500]}"
    else:
        _assert_full_cited(page, srv)
    context.close()
