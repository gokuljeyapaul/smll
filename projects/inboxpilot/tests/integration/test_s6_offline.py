"""S6/A19 host contract: the offline posture (UC12). After sync, the whole
processing path - triage, summary, actions, draft, the new daily briefing,
the doctor - runs with the network CUT: provably ZERO socket creations in
the offline path (an in-process guard AND a CLI-subprocess guard that
fails the process on any socket call), and NO mail content in the logs
(the store's audit table, every command's stderr, the doctor lines are
audited against the corpus's subjects and body sentences; stdout is the
user-facing display surface, not a log). No telemetry: the processing tree
imports no outbound/telemetry library - the only outbound-capable modules
are the user's own approved fetch/UI surfaces.

RED on the S5 tree: the briefing module is absent and the audit surface
(the log/telemetry checkers) does not exist (per-test asserts, never
import errors)."""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import socket
import sys

import pytest

from conftest import PROJECT_ROOT, SYNC_CORPUS

pytestmark = pytest.mark.fast


def _briefing_module_exists() -> bool:
    return importlib.util.find_spec("inboxpilot.briefing") is not None


def _audit_has_s6_surface() -> bool:
    from inboxpilot import audit as audit_mod

    return all(hasattr(audit_mod, name) for name in
               ("log_leaks", "audit_telemetry", "audit_outbound_imports"))


def _cut_network(monkeypatch) -> None:
    """The real zero-request proof: ANY socket creation, connection attempt,
    DNS lookup or server bind inside this process raises (the network is
    fully cut, not merely unreachable)."""

    class _NoNetwork(socket.socket):
        def __init__(self, *a, **kw):  # noqa: ANN002, ANN003
            raise AssertionError("network access attempted while offline guard is active")

    def _refuse(name: str):
        def _raise(*a, **kw):  # noqa: ANN002, ANN003
            raise AssertionError(f"network access attempted while offline guard is active ({name})")
        return _raise

    monkeypatch.setattr(socket, "socket", _NoNetwork)
    monkeypatch.setattr(socket, "create_connection", _refuse("create_connection"))
    monkeypatch.setattr(socket, "getaddrinfo", _refuse("getaddrinfo"))
    monkeypatch.setattr(socket, "create_server", _refuse("create_server"))


def _synced_store(tmp_path, imap_conn_factory):
    """A real synced store: the corpus mailbox through the product's own sync
    (the fetch - network allowed; the fake local test server, G3 synthetic)."""
    from inboxpilot.store import Store
    from inboxpilot.sync import sync_mailbox

    db = tmp_path / "s6-offline.sqlite"
    store = Store(db)
    store.init_schema()
    report = sync_mailbox(store, conn_factory=imap_conn_factory)
    assert report.new > 0, "the corpus synced"
    return db, report


def test_after_sync_triage_summary_draft_briefing_run_with_network_denied(
        tmp_path, monkeypatch, imap_conn_factory):
    """A19/UC12: after the sync, the FULL processing path runs under the cut
    network - provably zero socket creations in-process (the guard raises on
    any attempt)."""
    assert _briefing_module_exists(), "the briefing module is committed (RED on the missing behaviour)"
    from inboxpilot.actions.engine import actions_db
    from inboxpilot.briefing import briefing_data, briefing_text
    from inboxpilot.drafts.engine import draft_db
    from inboxpilot.store import Store
    from inboxpilot.summarise.engine import summary_db
    from inboxpilot.triage.engine import triage_db

    db, _ = _synced_store(tmp_path, imap_conn_factory)
    # THE NETWORK IS NOW FULLY CUT (any socket creation fails the test)
    _cut_network(monkeypatch)
    triage_db(db, engine="default")
    srep = summary_db(db, engine="default")
    arep = actions_db(db, engine="default")
    drep = draft_db(db, engine="default")
    text = briefing_text(db)
    data = briefing_data(db)
    assert srep.n_threads > 0 and arep.n_threads > 0 and drep.n_threads >= 0, \
        "the engines processed the synced store offline"
    assert data["counts"]["threads"] > 0, "the briefing read the synced store offline"
    assert "Needs your reply" in text, "the briefing reads well offline"
    # the guard bites: a seeded socket attempt under the cut raises
    with pytest.raises(AssertionError):
        socket.create_connection(("127.0.0.1", 1), timeout=0.1)
    with pytest.raises(AssertionError):
        socket.getaddrinfo("example.com", 443)
    # the offline path left the store consistent (the guard was active the whole time)
    n, t = Store(db).counts()
    assert n > 0 and t > 0


GUARD_SRC = '''
"""Test-local network cut, installed BEFORE inboxpilot is imported: the
subprocess fails on ANY socket creation, connection attempt or DNS lookup
(the real zero-request proof at the CLI-process level)."""
import socket


class _NoNetwork(socket.socket):
    def __init__(self, *a, **kw):
        raise SystemExit("NETWORK ACCESS ATTEMPTED WHILE OFFLINE (guard): " + str(a))


def _refuse(name):
    def _raise(*a, **kw):
        raise SystemExit(f"NETWORK ACCESS ATTEMPTED WHILE OFFLINE (guard): {name}")
    return _raise


socket.socket = _NoNetwork
socket.create_connection = _refuse("create_connection")
socket.getaddrinfo = _refuse("getaddrinfo")
socket.create_server = _refuse("create_server")
'''


def _guarded_cli(args: list[str], data_dir, extra_env: dict | None = None,
                timeout: int = 600):
    """Run the inboxpilot CLI as a subprocess with the network cut at process
    level (the guard module patches socket before inboxpilot loads)."""
    import subprocess

    guard_dir = data_dir / "guard"
    guard_dir.mkdir(parents=True, exist_ok=True)
    (guard_dir / "guard.py").write_text(GUARD_SRC.strip() + "\n", encoding="utf-8")
    code = ("import sys; sys.path.insert(0, " + repr(str(guard_dir)) + "); import guard; "
            "from inboxpilot.cli import main; sys.exit(main(sys.argv[1:]))")
    env = dict(os.environ)
    env["INBOXPILOT_DATA_DIR"] = str(data_dir)
    for k, v in (extra_env or {}).items():
        env[k] = v
    return subprocess.run([sys.executable, "-c", code, *args],
                          cwd=str(PROJECT_ROOT), env=env, capture_output=True,
                          text=True, timeout=timeout)


def test_the_offline_cli_flow_is_zero_request(corpus_env, cli, data_dir, tmp_path):
    """The A19 receipt at the CLI level: after a real CLI sync (the fetch),
    every processing command runs green in a subprocess whose network is
    fully cut - triage, summary, actions, draft, the briefing, the doctor."""
    assert _briefing_module_exists(), "the briefing module is committed (RED on the missing behaviour)"
    s = cli(["sync"])  # the fetch: the fake local server, network allowed
    assert s.returncode == 0, f"sync (the fetch) must succeed first: {s.stderr}"
    results = {}
    for args in (["triage"], ["summary"], ["actions"], ["draft"], ["briefing"], ["doctor"]):
        r = _guarded_cli(args, data_dir)
        results[" ".join(args)] = (r.returncode, r.stderr.strip()[-400:] if r.stderr else "")
        assert r.returncode == 0, \
            f"`inboxpilot {args[0]}` failed with the network fully cut (rc={r.returncode}):\n" \
            f"{r.stdout[-500:]}\n{r.stderr[-500:]}"
        assert "NETWORK ACCESS ATTEMPTED" not in (r.stdout + r.stderr), \
            f"`{args[0]}` touched the network offline: {r.stderr}"
    assert set(results) == {"triage", "summary", "actions", "draft", "briefing", "doctor"}
    # the offline briefing read the synced store and produced the sections
    r = _guarded_cli(["briefing", "--json"], data_dir)
    assert r.returncode == 0, r.stderr
    b = json.loads(r.stdout)
    assert b["counts"]["threads"] > 0 and b["counts"]["untriaged"] == 0, b["counts"]
    assert b["needs_reply"] or b["deadlines"] or b["waiting"], \
        "the synced corpus surfaces in the offline briefing"


def _corpus_mail_spans() -> list[str]:
    """The mail content that must never appear in a log: every corpus subject
    and every distinctive body line (the synced messages themselves)."""
    corpus = json.loads(SYNC_CORPUS.read_text(encoding="utf-8"))
    spans: list[str] = []
    for m in corpus["messages"]:
        raw = m["raw"]
        for line in raw.splitlines():
            if line.startswith("Subject: "):
                spans.append(line[len("Subject: "):].strip())
        body = raw.split("\r\n\r\n", 1)[-1] if "\r\n\r\n" in raw else raw.split("\n\n", 1)[-1]
        for para in body.replace("\r\n", "\n").split("\n\n"):
            line = next((ln for ln in para.splitlines() if len(ln.strip()) >= 25), "")
            if line:
                spans.append(line.strip())
    assert spans, "the corpus carries mail content spans for the log audit"
    return spans


def test_the_offline_flow_leaves_no_mail_content_in_the_logs(
        corpus_env, cli, data_dir, tmp_path, monkeypatch, imap_conn_factory):
    """A19's log audit: after the sync and the full offline processing flow,
    no mail content (subjects or body sentences) appears in the store's audit
    table, in any command's stderr, or in the doctor's lines. stdout is the
    product's display surface (the user reads their mail there by design);
    the logs are where it must never leak."""
    assert _audit_has_s6_surface(), "the S6 audit surface (log/telemetry checkers) exists"
    from inboxpilot import audit as audit_mod
    from inboxpilot.store import Store

    assert cli(["sync"]).returncode == 0, "the fetch first"
    stderr_texts = []
    for args in (["triage"], ["summary"], ["actions"], ["draft"], ["briefing"], ["doctor"]):
        r = _guarded_cli(args, data_dir)
        assert r.returncode == 0, f"{args} offline failed: {r.stderr}"
        stderr_texts.append((args[0], r.stderr))
    # the store's audit table (every recorded line)
    store = Store(data_dir / "inboxpilot.sqlite")
    audit_lines = [f"{kind}: {detail}" for kind, detail in store.audit_entries()]
    # the doctor's own output lines
    doctor = _guarded_cli(["doctor"], data_dir)
    assert doctor.returncode == 0, doctor.stderr
    log_surfaces = {
        "audit table": "\n".join(audit_lines),
        **{f"stderr({name})": text for name, text in stderr_texts},
        "doctor lines": doctor.stdout,
    }
    spans = _corpus_mail_spans()
    leaks: list[str] = []
    for surface, text in log_surfaces.items():
        found = audit_mod.log_leaks(text, spans)
        if found:
            leaks.append(f"{surface}: leaked {found[:3]}")
    assert not leaks, f"mail content leaked into the logs: {leaks}"
    # the audit table DID record the flow (the audit is alive, not empty)
    assert any(kind == "sync" for kind, _ in store.audit_entries()), \
        "the audit table records the flow"
    assert len(spans) >= 20, "the span set is a real corpus sample"


def test_the_processing_tree_has_no_telemetry_and_no_outbound_imports():
    """The no-telemetry receipt: the product tree imports no telemetry SDK and
    no outbound-capable library outside the approved fetch/UI surfaces (the
    user's own IMAP/Gmail fetch and the localhost UI)."""
    assert _audit_has_s6_surface(), "the S6 audit surface (log/telemetry checkers) exists"
    from inboxpilot import audit as audit_mod

    src = pathlib.Path(PROJECT_ROOT) / "src" / "inboxpilot"
    tel = audit_mod.audit_telemetry(src)
    assert tel == [], f"telemetry found in the product tree: {tel}"
    out = audit_mod.audit_outbound_imports(src)
    assert out == [], f"outbound-capable imports outside the approved surfaces: {out}"


def test_the_doctor_checks_run_offline_after_sync(tmp_path, monkeypatch, imap_conn_factory):
    """The doctor (A01's offline integrity check) re-verified the synced store
    with the network fully cut: the store opens, the manifest resolves."""
    from inboxpilot.doctor import run_doctor

    db, _ = _synced_store(tmp_path, imap_conn_factory)
    _cut_network(monkeypatch)
    rc, lines = run_doctor(db_path=db,
                           manifest={"default_engine": "rules", "roles": {}})
    assert rc == 0, f"the doctor passes offline on the synced store: {lines}"
    assert any("store" in ln and "ok" in ln for ln in lines), f"the store check ran: {lines}"
    assert any("manifest" in ln and "ok" in ln for ln in lines), lines
