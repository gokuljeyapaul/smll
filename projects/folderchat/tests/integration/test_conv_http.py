"""R2 conversation mode over real HTTP (A27/A29 through the web app): the
thread lifecycle, follow-up resolution BEFORE retrieval in both answer modes,
refresh recovery from the transient spool, and the end/reset wipes.

Drives `folderchat serve` as a subprocess (never imports the app in-process)
so at RED time every test fails on the missing conversation behaviour.
"""
from __future__ import annotations

import json
import urllib.parse

import pytest

from tests.helpers import cli_run, http_get, http_post, sse_events, start_server, stop_server

Q1 = "What is the travel reimbursement limit?"
FOLLOWUP = "and what about the 2024 one?"
RESOLVED = "What is the travel reimbursement limit for the 2024 one?"


@pytest.fixture(scope="module")
def web_server(tmp_path_factory):
    """One server for this module, with the fixture corpus indexed (embeds once)."""
    state: dict = {}

    def start():
        if "srv" not in state:
            data_dir = tmp_path_factory.mktemp("conv-http") / "data"
            r = cli_run(data_dir, ["add", "fixtures/corpus"])
            assert r.returncode == 0, r.stderr
            state["srv"] = start_server(data_dir)
        return state["srv"]

    class Lazy:
        def __getattr__(self, name):
            return getattr(start(), name)

    yield Lazy()
    if "srv" in state:
        stop_server(state["srv"])


def _spool(srv, sid):
    return srv.data_dir / "tmp" / "sessions" / f"{sid}.jsonl"


def _ask(srv, question: str, mode: str = "auto", cid: str = ""):
    q = urllib.parse.quote(question)
    url = f"/ask?q={q}&mode={mode}"
    if cid:
        url += f"&cid={cid}"
    status, body, _ = http_get(srv.url(url))
    return status, body


def _cid(body: str) -> str:
    marker = 'data-new-cid="'
    assert marker in body, f"the ask response must carry the conversation id:\n{body[:400]}"
    return body.split(marker)[1].split('"')[0]


def _connect(body: str) -> str:
    return body.split('sse-connect="')[1].split('"')[0]


def _run_turn(srv, connect: str) -> list[tuple[str, str]]:
    events = list(sse_events(srv.url(connect)))
    assert events, "the stream produced no events"
    assert events[-1][0] == "done", f"the last event must be done: {[e for e, _ in events]}"
    return events


def test_ask_starts_a_conversation_and_completes_a_turn(web_server):
    status, body = _ask(web_server, Q1)
    assert status == 200, body[:400]
    cid = _cid(body)
    assert "turn" in body and Q1 in body, "the ask must render as a chat turn (thread UI)"
    assert f"cid={cid}" in _connect(body), "the SSE stream must be bound to the conversation"
    _run_turn(web_server, _connect(body))
    spool = _spool(web_server, cid)
    assert spool.is_file(), "the completed turn pair must spool (refresh recovery)"
    lines = [json.loads(line) for line in spool.read_text(encoding="utf-8").splitlines() if line]
    assert [line["role"] for line in lines] == ["user", "assistant"], lines
    assert lines[0]["text"] == Q1
    assert lines[0]["resolved"] == Q1, "a standalone first turn resolves to itself"


def test_followup_resolves_before_retrieval_in_both_modes(web_server):
    """A27: the follow-up is rewritten into a standalone question BEFORE
    retrieval — for the passages default AND the SLM opt-in (the stream URL
    carries the resolved question in both modes), and the resolved retrieval
    cites the 2024 archived policy."""
    # turn 1 establishes the context
    status, body = _ask(web_server, Q1)
    cid = _cid(body)
    _run_turn(web_server, _connect(body))
    # turn 2: the elliptical follow-up, passages mode (the shipped default)
    status, body = _ask(web_server, FOLLOWUP, mode="passages", cid=cid)
    assert status == 200, body[:400]
    assert "Interpreted as" in body, "a resolved follow-up must show its standalone reading"
    assert RESOLVED in body, f"the resolved question must be visible:\n{body[:500]}"
    connect = _connect(body)
    assert "for%20the%202024%20one" in urllib.parse.quote(urllib.parse.unquote(connect)), \
        f"the stream must retrieve with the RESOLVED question: {connect}"
    events = _run_turn(web_server, connect)
    blob = "".join(data for _, data in events)
    assert "travel_policy_2024_archived.md" in blob, \
        f"the resolved retrieval must surface the 2024 archived policy:\n{blob[:600]}"
    assert "$55" in blob or "$400" in blob, "the 2024 policy's gold values must surface"
    # the SLM opt-in resolves through the SAME machinery (A27: both modes) — on
    # a fresh thread, so the follow-up resolves once against its turn-1 context
    # (re-asking the identical follow-up on the same thread would chain the
    # qualifier onto the previous resolved form, by the cv10 contract)
    status, body = _ask(web_server, Q1)
    cid_s = _cid(body)
    _run_turn(web_server, _connect(body))
    status, body = _ask(web_server, FOLLOWUP, mode="slm", cid=cid_s)
    assert status == 200
    assert "Interpreted as" in body and RESOLVED in body
    assert urllib.parse.quote("for the 2024 one") in _connect(body), \
        "the SLM stream must also retrieve with the resolved question"


def test_refresh_restores_the_thread_from_the_spool(web_server):
    status, body = _ask(web_server, "How much is the domestic per diem?")
    cid = _cid(body)
    _run_turn(web_server, _connect(body))
    status, body = _ask(web_server, FOLLOWUP, mode="passages", cid=cid)
    _run_turn(web_server, _connect(body))
    # a page refresh (cookie only) re-renders the whole thread
    status, page, _ = http_get(web_server.url("/"), headers={"Cookie": f"fc_cid={cid}"})
    assert status == 200
    assert "How much is the domestic per diem?" in page, "turn 1 must be restored on refresh"
    assert FOLLOWUP in page, "the follow-up turn must be restored on refresh"
    assert "Interpreted as" in page, "the restored turn keeps its standalone reading"
    assert page.count("turn user") + page.count('class="msg user"') >= 2, \
        "both turns must render as thread messages"
    # without the cookie the thread is not restored (session privacy)
    status, page, _ = http_get(web_server.url("/"))
    assert "How much is the domestic per diem?" not in page


def test_end_conversation_wipes_memory_and_spool(web_server):
    status, body = _ask(web_server, Q1)
    cid = _cid(body)
    _run_turn(web_server, _connect(body))
    assert _spool(web_server, cid).is_file()
    status, resp, headers = http_post(
        web_server.url("/conv/end"), f"cid={cid}".encode(),
        "application/x-www-form-urlencoded",
        headers={"X-Folderchat": "1", "Cookie": f"fc_cid={cid}"})
    assert status == 200, f"end returned {status}: {resp[:300]}"
    assert "wipe" in resp.lower() or "ended" in resp.lower(), \
        f"the end action must confirm the wipe:\n{resp[:300]}"
    assert not _spool(web_server, cid).exists(), "the spool file must be ABSENT after end (A29)"
    set_cookie = headers.get("Set-Cookie", "")
    assert "fc_cid=" in set_cookie, f"the conversation cookie must be cleared: {set_cookie!r}"
    # the thread is gone: refresh with the (now dead) cookie renders nothing
    status, page, _ = http_get(web_server.url("/"), headers={"Cookie": f"fc_cid={cid}"})
    assert status == 200
    assert Q1 not in page, "no trace of the ended conversation may render (A29)"
    # asking with the dead cid fails open to a standalone ask, never crashes
    status, body = _ask(web_server, Q1, cid=cid)
    assert status == 200
    assert _cid(body) != cid, "a dead cid must start a NEW conversation, not resurrect one"


def test_clear_all_data_wipes_conversation_sessions(web_server):
    """A29/A23: 'Clear all data' wipes the conversation memory too — the
    in-process sessions AND the spool (reset removes the whole tmp/ tree)."""
    status, body = _ask(web_server, "How much is the domestic per diem?")
    cid = _cid(body)
    _run_turn(web_server, _connect(body))
    assert _spool(web_server, cid).is_file()
    status, resp, _ = http_post(web_server.url("/reset"), b"",
                                "application/x-www-form-urlencoded",
                                headers={"X-Folderchat": "1"})
    assert status == 200, resp[:300]
    assert not _spool(web_server, cid).exists(), "reset must purge the session spool (A29)"
    status, page, _ = http_get(web_server.url("/"), headers={"Cookie": f"fc_cid={cid}"})
    assert "How much is the domestic per diem?" not in page, \
        "reset must wipe the in-memory conversation too"


def test_cli_reset_leaves_no_session_spool_behind(tmp_path):
    """A29/A23 at the CLI level: `folderchat reset` purges conversation
    spool files (a seeded residue included) — nothing survives."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    spool_dir = data_dir / "tmp" / "sessions"
    spool_dir.mkdir(parents=True)
    residue = spool_dir / "abandoned-session.jsonl"
    residue.write_text('{"role": "user", "text": "leftover"}\n', encoding="utf-8")
    r = cli_run(data_dir, ["reset", "--yes"])
    assert r.returncode == 0, r.stderr
    assert not residue.exists(), "folderchat reset must leave no session spool behind (A29)"
