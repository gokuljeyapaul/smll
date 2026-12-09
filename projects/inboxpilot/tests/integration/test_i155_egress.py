"""I155: the runtime no-send proof (defence in depth, layer 3). The socket
layer is patched to RECORD (never block - the S6 offline guard's shapes, in
pass-through mode) inside every CLI subprocess of the real flows, BEFORE
inboxpilot loads: every socket connect and every HTTP request is appended to
a JSONL log, and the product's own audit.egress_violations judges the
records. Across the full demo flow (import -> triage -> draft -> approvals ->
approve --all --dry-run), the sync fetch (connect -> sync) and the approval
flow (approve: the real APPEND to Drafts), no connection may touch an SMTP
port or a Gmail REST send path - the receipt is the recorded connect list
itself, written to the evidence dir when INBOXPILOT_EVIDENCE_DIR is set.

The calibration rows prove the audit CAN fail: a seeded connect to 587/465/25
and a seeded send-path HTTP record are both flagged.

RED on the unfixed tree: the egress surface does not exist (per-test asserts
on the audit module, never import errors)."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

from conftest import DEMO_MBOX, PROJECT_ROOT

pytestmark = pytest.mark.fast

# The test-local recorder module, written to a temp dir and imported BEFORE
# inboxpilot in every CLI subprocess (the S6 guard pattern, recording instead
# of refusing): socket.create_connection, socket.socket.connect[_ex] and
# http.client.HTTPConnection.request all append a JSON line per event and pass
# through untouched - the flows must run exactly as they really do.
RECORDER_SRC = '''
"""Test-local egress recorder: records every connect/HTTP request to JSONL."""
import http.client
import json
import os
import socket
import threading

_LOG = os.environ["INBOXPILOT_EGRESS_LOG"]
_LOCK = threading.Lock()


def _addr_parts(address):
    if isinstance(address, tuple) and len(address) == 2:
        return {"host": str(address[0]), "port": address[1]}
    return {"host": str(address), "port": None}


def _record(rec):
    with _LOCK:
        with open(_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\\n")


_real_create_connection = socket.create_connection


def _recording_create_connection(address, *a, **kw):
    _record({"kind": "connect", "what": "create_connection", **_addr_parts(address)})
    return _real_create_connection(address, *a, **kw)


socket.create_connection = _recording_create_connection


class _RecordingSocket(socket.socket):
    def connect(self, address):
        _record({"kind": "connect", "what": "socket.connect", **_addr_parts(address)})
        return super().connect(address)

    def connect_ex(self, address):
        _record({"kind": "connect", "what": "socket.connect_ex", **_addr_parts(address)})
        return super().connect_ex(address)


socket.socket = _RecordingSocket

_real_request = http.client.HTTPConnection.request


def _recording_request(self, method, url, *a, **kw):
    _record({"kind": "http", "host": str(self.host), "port": self.port, "url": str(url)})
    return _real_request(self, method, url, *a, **kw)


http.client.HTTPConnection.request = _recording_request
'''


def _egress_surface_exists() -> bool:
    from inboxpilot import audit as audit_mod

    return hasattr(audit_mod, "egress_violations")


def _recorded_cli(args: list[str], rec_dir: pathlib.Path, name: str,
                  env_extra: dict[str, str] | None = None,
                  timeout: int = 900) -> tuple[subprocess.CompletedProcess, list[dict]]:
    """Run the inboxpilot CLI as a subprocess with the egress recorder
    installed before inboxpilot loads; return the process and its records."""
    rec_dir.mkdir(parents=True, exist_ok=True)
    (rec_dir / "egress_recorder.py").write_text(RECORDER_SRC.strip() + "\n", encoding="utf-8")
    log = rec_dir / f"records-{name}.jsonl"
    code = ("import sys; sys.path.insert(0, " + repr(str(rec_dir)) + "); import egress_recorder; "
            "from inboxpilot.cli import main; sys.exit(main(sys.argv[1:]))")
    env = dict(os.environ)
    env["INBOXPILOT_DATA_DIR"] = str(rec_dir.parent / "data")
    env["INBOXPILOT_EGRESS_LOG"] = str(log)
    for key, value in (env_extra or {}).items():
        env[key] = value
    proc = subprocess.run([sys.executable, "-c", code, *args], cwd=str(PROJECT_ROOT),
                          env=env, capture_output=True, text=True, timeout=timeout)
    records: list[dict] = []
    if log.is_file():
        records = [json.loads(line) for line in
                   log.read_text(encoding="utf-8").splitlines() if line.strip()]
    return proc, records


def _tcp_connects(records: list[dict]) -> list[dict]:
    return [r for r in records if r.get("port") is not None]


def _write_receipt(filename: str, records: list[dict], note: str) -> None:
    """The egress receipts: the recorded connect lists land in the evidence
    dir under the same INBOXPILOT_EVIDENCE_DIR convention as test.sh's JUnit."""
    ev = os.environ.get("INBOXPILOT_EVIDENCE_DIR", "")
    if not ev:
        return
    ev_dir = pathlib.Path(ev) if os.path.isabs(ev) else PROJECT_ROOT / ev
    ev_dir.mkdir(parents=True, exist_ok=True)
    (ev_dir / filename).write_text(
        json.dumps({"note": note, "record_count": len(records), "records": records},
                   indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def test_the_egress_audit_surface_exists():
    """The I155 surface: the product's own egress judge (layer 3)."""
    assert _egress_surface_exists(), "the I155 egress audit surface exists"


def test_seeded_connects_to_smtp_ports_are_flagged(tmp_path):
    """The egress audit CAN fail: a subprocess under the recorder connects
    to 127.0.0.1 on 587/465/25 (all refused - nothing listens there; the
    ATTEMPT is the violation, exactly the shape a hidden send path would
    produce) and every port is flagged by the product's own judge."""
    assert _egress_surface_exists(), "the egress audit surface exists (I155)"
    from inboxpilot.audit import egress_violations

    rec_dir = tmp_path / "seeded"
    rec_dir.mkdir(parents=True)
    (rec_dir / "egress_recorder.py").write_text(RECORDER_SRC.strip() + "\n", encoding="utf-8")
    log = rec_dir / "records-seeded.jsonl"
    code = ("import sys; sys.path.insert(0, " + repr(str(rec_dir)) + "); "
            "import egress_recorder, socket\n"
            "for port in (587, 465, 25):\n"
            "    try:\n"
            "        socket.create_connection(('127.0.0.1', port), timeout=0.2)\n"
            "    except OSError:\n"
            "        pass\n")
    env = dict(os.environ)
    env["INBOXPILOT_EGRESS_LOG"] = str(log)
    subprocess.run([sys.executable, "-c", code], env=env, capture_output=True,
                   text=True, timeout=120)
    records = [json.loads(line) for line in
               log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert records, "the recorder captured the seeded connect attempts"
    violations = egress_violations(records)
    flagged_ports = {str(port) for port in (587, 465, 25)
                     if any(f":{port}" in v for v in violations)}
    assert flagged_ports == {"25", "465", "587"}, \
        f"every SMTP port attempt must be flagged; violations: {violations}"
    _write_receipt("egress-seeded.json", records,
                   "the calibration: seeded 587/465/25 connect attempts (all refused) "
                   "recorded and flagged by audit.egress_violations")


def test_a_send_path_http_record_is_flagged():
    """The URL half of the judge: a recorded HTTP request to the Gmail REST
    send path is a violation, not just SMTP ports."""
    assert _egress_surface_exists(), "the egress audit surface exists (I155)"
    from inboxpilot.audit import egress_violations

    seeded = [
        {"kind": "http", "host": "gmail.googleapis.com", "port": 443,
         "url": "/gmail/v1/users/me/messages/send"},
        {"kind": "http", "host": "gmail.googleapis.com", "port": 443,
         "url": "/gmail/v1/users/me/drafts/send"},
        {"kind": "http", "host": "gmail.googleapis.com", "port": 443,
         "url": "/gmail/v1/users/me/messages"},
        {"kind": "connect", "host": "127.0.0.1", "port": 143},
    ]
    violations = egress_violations(seeded)
    assert len(violations) == 2, f"exactly the two send-path records: {violations}"
    for needle in ("messages/send", "drafts/send"):
        assert any(needle in v for v in violations), violations


def test_the_demo_flow_records_no_send_egress(tmp_path):
    """The full demo flow (demo.sh's S2 shape) as real CLI subprocesses under
    the recorder: import -> triage -> draft -> approvals -> approve --all
    --dry-run. The fixture flow needs no network at all - the receipt is the
    EMPTY connect list, and no SMTP port or send path anywhere."""
    assert _egress_surface_exists(), "the egress audit surface exists (I155)"
    from inboxpilot.audit import egress_violations

    rec_dir = tmp_path / "demo"
    db = tmp_path / "demo.sqlite"
    steps = [
        ["import", str(DEMO_MBOX), "--db", str(db)],
        ["triage", "--db", str(db)],
        ["draft", "--db", str(db)],
        ["approvals", "--db", str(db)],
        ["approve", "--all", "--dry-run", "--db", str(db)],
    ]
    records: list[dict] = []
    for i, args in enumerate(steps):
        proc, recs = _recorded_cli(args, rec_dir, f"demo-{i:02d}")
        assert proc.returncode == 0, f"`{' '.join(args)}` failed: {proc.stderr}"
        records += recs
    assert egress_violations(records) == [], \
        f"the demo flow touched a send channel: {egress_violations(records)}"
    assert _tcp_connects(records) == [], \
        f"the fixture demo flow must open no TCP connection at all: {records}"
    assert not [r for r in records if r.get("kind") == "http"], \
        f"the fixture demo flow must make no HTTP request: {records}"
    _write_receipt("egress-demo.json", records,
                   "the full demo flow (import->triage->draft->approvals->approve --all "
                   "--dry-run) as recorded CLI subprocesses: ZERO connects, ZERO HTTP")


def test_the_sync_fetch_flow_records_only_loopback_imap(corpus_env, tmp_path):
    """The S3 fetch demo (demo.sh's connect -> sync) under the recorder: the
    only connects are the owner's own approved IMAP fetch to the local fake
    server - never an SMTP port, never a send path, never HTTP."""
    assert _egress_surface_exists(), "the egress audit surface exists (I155)"
    from inboxpilot.audit import egress_violations

    rec_dir = tmp_path / "sync"
    db = tmp_path / "sync.sqlite"
    steps = [["connect", "--no-keyring", "--db", str(db)],
             ["sync", "--db", str(db), "--folders", "INBOX", "--folders", "Archive"]]
    records: list[dict] = []
    for i, args in enumerate(steps):
        proc, recs = _recorded_cli(args, rec_dir, f"sync-{i:02d}")
        assert proc.returncode == 0, f"`{' '.join(args)}` failed: {proc.stderr}"
        records += recs
    connects = _tcp_connects(records)
    assert connects, "the recorder is alive: the fetch really connected to the fake server"
    assert {(c["host"], c["port"]) for c in connects} == {("127.0.0.1", corpus_env.port)}, \
        f"the sync flow must only touch the local fake IMAP server: {connects}"
    assert egress_violations(records) == [], \
        f"the sync flow touched a send channel: {egress_violations(records)}"
    assert not [r for r in records if r.get("kind") == "http"], \
        f"the IMAP path must never speak HTTP: {records}"
    _write_receipt("egress-sync.json", records,
                   f"the fetch flow (connect -> sync to the corpus fake IMAP on "
                   f"127.0.0.1:{corpus_env.port}): loopback-only, no SMTP port, no send path")


def test_the_approval_flow_records_only_loopback_imap(imap_env, tmp_path):
    """The full approval flow as recorded CLI subprocesses: import -> triage
    -> draft -> approvals -> approve (the REAL execution: the APPEND lands in
    Drafts on the fake IMAP server, through the executor, exactly once). The
    connect list must contain the loopback IMAP connection (the recorder is
    alive and the effect really happened) and nothing else - no SMTP port, no
    send path: approving a draft files it, never sends it."""
    assert _egress_surface_exists(), "the egress audit surface exists (I155)"
    from inboxpilot.audit import egress_violations

    rec_dir = tmp_path / "approval"
    db = tmp_path / "approval.sqlite"
    steps = [
        ["import", str(DEMO_MBOX), "--db", str(db)],
        ["triage", "--db", str(db)],
        ["draft", "--db", str(db)],
        ["approvals", "--json", "--db", str(db)],
    ]
    records: list[dict] = []
    for i, args in enumerate(steps):
        proc, recs = _recorded_cli(args, rec_dir, f"approval-{i:02d}")
        assert proc.returncode == 0, f"`{' '.join(args)}` failed: {proc.stderr}"
        records += recs
        if args[0] == "approvals":
            proposals = json.loads(proc.stdout)["proposals"]
            assert proposals, "the flow proposed drafts to approve"
            pid = proposals[0]["id"]
            proc, recs = _recorded_cli(["approve", str(pid), "--db", str(db)],
                                        rec_dir, f"approval-{len(steps):02d}")
            assert proc.returncode == 0, f"`approve {pid}` failed: {proc.stderr}"
            records += recs
            assert "approved and executed" in proc.stdout, proc.stdout
            assert "never sent" in proc.stdout, "the CLI states the never-sends contract"
    assert len(imap_env.appends) == 1, \
        "the approved draft really APPENDed to Drafts (exactly once) through the recorded connection"
    connects = _tcp_connects(records)
    assert connects, "the recorder is alive: the approval really connected to the fake server"
    assert {(c["host"], c["port"]) for c in connects} == {("127.0.0.1", imap_env.port)}, \
        f"the approval flow must only touch the local fake IMAP server: {connects}"
    assert egress_violations(records) == [], \
        f"the approval flow touched a send channel: {egress_violations(records)}"
    assert not [r for r in records if r.get("kind") == "http"], \
        f"the approval flow must never speak HTTP: {records}"
    _write_receipt("egress-approval.json", records,
                    f"the full approval flow (import->triage->draft->approvals->approve: "
                    f"the real APPEND to Drafts on 127.0.0.1:{imap_env.port}): loopback "
                    f"IMAP only, no SMTP port, no send path - the never-sends receipt")
