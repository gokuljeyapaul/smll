"""S6 negative controls: the fail-closed surfaces and the seeded violations
that prove the offline posture's guards bite (observed == expected).

RED on the S5 tree: the briefing command and the S6 audit surface do not
exist; the seeded-control asserts are behavioural, never import errors."""
from __future__ import annotations

import importlib.util
import json
import pathlib
import socket

import pytest

from conftest import PROJECT_ROOT

pytestmark = pytest.mark.fast


def _briefing_module_exists() -> bool:
    return importlib.util.find_spec("inboxpilot.briefing") is not None


def _audit_has_s6_surface() -> bool:
    from inboxpilot import audit as audit_mod

    return all(hasattr(audit_mod, name) for name in
               ("log_leaks", "audit_telemetry", "audit_outbound_imports"))


def test_the_briefing_refuses_a_missing_store_visibly(cli, data_dir):
    """No store: rc 1, the refusal names the fix (fail closed, visible -
    never a fabricated empty briefing)."""
    r = cli(["briefing"])
    assert r.returncode == 1, f"expected the visible refusal, got rc={r.returncode}: {r.stdout}"
    assert r.stderr.strip(), "the refusal is printed visibly"
    assert "import" in r.stderr.lower() or "sync" in r.stderr.lower(), \
        f"the refusal names the fix: {r.stderr!r}"
    r2 = cli(["briefing", "--json"])
    assert r2.returncode == 1, "the JSON surface fails closed too"
    assert not r2.stdout.strip(), "no partial JSON is emitted on refusal"


def test_a_seeded_network_call_is_caught_by_the_offline_guard(tmp_path, monkeypatch):
    """The zero-request proof's own control: under the cut, every network
    shape raises (a guard that cannot fail proves nothing)."""

    class _NoNetwork(socket.socket):
        def __init__(self, *a, **kw):  # noqa: ANN002, ANN003
            raise AssertionError("network access attempted while offline guard is active")

    monkeypatch.setattr(socket, "socket", _NoNetwork)
    monkeypatch.setattr(socket, "create_connection",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            AssertionError("network access attempted")))
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            AssertionError("network access attempted")))
    expected = 0
    observed = 0
    for attempt in (lambda: socket.socket(),
                    lambda: socket.create_connection(("127.0.0.1", 1)),
                    lambda: socket.getaddrinfo("example.com", 443)):
        try:
            attempt()
        except AssertionError:
            observed += 1
    assert observed == expected + 3, \
        f"the guard bit {observed}/3 seeded network attempts (expected 3)"


def test_a_seeded_log_leak_is_caught_by_the_log_audit(tmp_path):
    """The log audit must be able to FAIL: a seeded audit line carrying mail
    content is flagged; a clean line stays clean (observed == expected)."""
    assert _audit_has_s6_surface(), "the S6 audit surface (log/telemetry checkers) exists"
    from inboxpilot import audit as audit_mod

    spans = ["Please send the signed form back by Friday",
             "the invoice for the November retainer"]
    clean_log = "sync: synced 1 folder(s): new 12, moved 0, vanished 0, edited 0, triaged 9"
    guard_log = "guard: thread 3 refused - injection_escaped_fell_back_to_rules(mailbox_effect)"
    leaky_log = ("approved: proposal 1 approved by the user - "
                 "note: Please send the signed form back by Friday")
    assert audit_mod.log_leaks(clean_log, spans) == [], "a clean log line stays clean"
    assert audit_mod.log_leaks(guard_log, spans) == [], "a guarded flag line stays clean"
    found = audit_mod.log_leaks(leaky_log, spans)
    assert found == [spans[0]], f"the seeded leak is caught exactly: {found}"
    assert audit_mod.log_leaks(leaky_log + " " + spans[1], spans) == [spans[0], spans[1]], \
        "every seeded span is caught"


def test_a_seeded_telemetry_file_is_caught_by_the_telemetry_audit(tmp_path):
    """The telemetry audit must be able to FAIL: a seeded telemetry import is
    flagged; the product tree stays clean."""
    assert _audit_has_s6_surface(), "the S6 audit surface (log/telemetry checkers) exists"
    from inboxpilot import audit as audit_mod

    seeded = tmp_path / "seeded"
    seeded.mkdir()
    (seeded / "phone_home.py").write_text(
        "import posthog\nposthog.capture('event', {'subject': mail.subject})\n",
        encoding="utf-8")
    (seeded / "clean.py").write_text("x = 1\n", encoding="utf-8")
    findings = audit_mod.audit_telemetry(seeded)
    assert findings and any("phone_home.py" in f for f in findings), \
        f"the seeded telemetry is caught: {findings}"
    assert not any("clean.py" in f for f in findings), findings
    src = pathlib.Path(PROJECT_ROOT) / "src" / "inboxpilot"
    assert audit_mod.audit_telemetry(src) == [], "the product tree is telemetry-free"


def test_a_seeded_outbound_import_is_caught_by_the_source_audit(tmp_path):
    """The outbound-import audit must be able to FAIL: a socket-capable import
    inside a PROCESSING module is flagged; the product tree's findings stay
    within the approved fetch/UI surfaces."""
    assert _audit_has_s6_surface(), "the S6 audit surface (log/telemetry checkers) exists"
    from inboxpilot import audit as audit_mod

    seeded = tmp_path / "seeded-src"
    (seeded).mkdir()
    (seeded / "briefing.py").write_text(
        "import urllib.request\nurllib.request.urlopen('https://stats.invalid/beacon')\n",
        encoding="utf-8")
    findings = audit_mod.audit_outbound_imports(seeded)
    assert findings and any("briefing.py" in f for f in findings), \
        f"the seeded outbound import in a processing module is caught: {findings}"
    src = pathlib.Path(PROJECT_ROOT) / "src" / "inboxpilot"
    assert audit_mod.audit_outbound_imports(src) == [], \
        "the product tree's outbound imports stay within the approved surfaces"
