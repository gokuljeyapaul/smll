"""R2 conversation lifecycle (A29) at the process level: the wipe is
negative-proven on REAL server shutdown (the atexit path) and on TTL expiry of
an abandoned session (the sweeper thread) — the spool file must be ABSENT, with
the before-state asserted as a control so the negative is proven, not assumed.
"""
from __future__ import annotations

import pathlib
import time

from tests.helpers import http_get, sse_events, start_server, stop_server


def _limits_file(tmp_path, **overrides) -> pathlib.Path:
    lines = [
        f"conv_ttl_s: {overrides.get('conv_ttl_s', 3600)}",
    ]
    path = tmp_path / "limits-conv.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _make_conversation(srv, question: str = "What is the travel reimbursement limit?") -> str:
    import urllib.parse

    q = urllib.parse.quote(question)
    status, body, _ = http_get(srv.url(f"/ask?q={q}&mode=passages"))
    assert status == 200, body[:300]
    cid = body.split('data-new-cid="')[1].split('"')[0]
    # the user turn is spooled at ASK time, so the control (the spool exists
    # while live) is asserted here — never racing the short-TTL sweeper below
    spool = srv.data_dir / "tmp" / "sessions" / f"{cid}.jsonl"
    assert spool.is_file(), "CONTROL: a fresh ask must spool immediately"
    connect = body.split('sse-connect="')[1].split('"')[0]
    events = list(sse_events(srv.url(connect)))
    assert events and events[-1][0] == "done", "the turn must complete to spool the pair"
    return cid


def test_server_shutdown_wipes_every_session_spool(tmp_path):
    """A29 shutdown: a graceful SIGTERM (uvicorn's shutdown path, which runs
    the registered atexit wipe) must leave NO session spool behind."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    srv = start_server(data_dir)
    try:
        _make_conversation(srv)
    finally:
        stop_server(srv)  # SIGTERM → graceful shutdown → the re-raised signal hits our wipe
    remaining = list((data_dir / "tmp" / "sessions").glob("*.jsonl")) \
        if (data_dir / "tmp" / "sessions").is_dir() else []
    assert not remaining, \
        f"the server shut down but session spool files remain: {[p.name for p in remaining]} (A29)"


def test_abandoned_session_expires_via_ttl_sweeper(tmp_path):
    """A29 TTL: a session left idle past its TTL is wiped by the sweeper
    thread — memory gone, spool file gone, thread no longer restorable."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    srv = start_server(data_dir, limits_file=_limits_file(tmp_path, conv_ttl_s=5))
    try:
        cid = _make_conversation(srv)  # asserts the spool exists at ask time (no sweeper race)
        spool = data_dir / "tmp" / "sessions" / f"{cid}.jsonl"
        # abandon it: no further activity past the TTL (+ sweep margin)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if not spool.exists():
                break
            time.sleep(0.5)
        assert not spool.exists(), \
            "the abandoned session's spool must be wiped after the TTL (A29)"
        status, page, _ = http_get(srv.url("/"), headers={"Cookie": f"fc_cid={cid}"})
        assert status == 200
        assert "What is the travel reimbursement limit?" not in page, \
            "the expired conversation must no longer render (memory wiped)"
    finally:
        stop_server(srv)


def test_live_session_survives_within_ttl_control(tmp_path):
    """The control side of the TTL negative: an ACTIVE session inside its TTL
    keeps its spool (the sweeper must not wipe live conversations)."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    srv = start_server(data_dir, limits_file=_limits_file(tmp_path, conv_ttl_s=3600))
    try:
        cid = _make_conversation(srv)
        spool = data_dir / "tmp" / "sessions" / f"{cid}.jsonl"
        time.sleep(3)  # several sweeper ticks pass
        assert spool.is_file(), "a live session inside its TTL must keep its spool"
        status, page, _ = http_get(srv.url("/"), headers={"Cookie": f"fc_cid={cid}"})
        assert "What is the travel reimbursement limit?" in page, \
            "a live session inside its TTL must still restore its thread"
    finally:
        stop_server(srv)
