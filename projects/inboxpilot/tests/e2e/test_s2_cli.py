"""S2 CLI e2e (A08/A09/D4's CLI surface): the observable flow - import, triage,
draft (propose), approvals with exact previews, dry-run, approve -> the draft
lands in the fake IMAP server's Drafts folder; no approval / no mailbox ->
fail closed, visible."""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from conftest import DEMO_MBOX, PROJECT_ROOT

pytestmark = pytest.mark.fast


def _run(args, env_extra=None, timeout=300):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    return subprocess.run([sys.executable, "-m", "inboxpilot", *args], cwd=str(PROJECT_ROOT),
                          env=env, capture_output=True, text=True, timeout=timeout)


def test_draft_command_proposes_drafts(cli, data_dir):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    r = cli(["draft", "--json"])
    assert r.returncode == 0, (r.stdout, r.stderr)
    out = json.loads(r.stdout)
    assert out["engine"] in ("templates", "slm")
    assert out["proposals"], out
    assert all(p["kind"] == "save_draft" for p in out["proposals"])
    assert all("APPEND" in p["preview"] for p in out["proposals"]), out["proposals"][0]["preview"]


def test_draft_refuses_when_nothing_needs_a_reply(cli, data_dir):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    r = cli(["draft", "--json"])
    assert r.returncode == 1
    assert "triage" in (r.stdout + r.stderr).lower()


def test_approvals_list_and_dry_run_show_exact_operations(cli, data_dir, imap_env):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    assert cli(["draft"]).returncode == 0
    r = cli(["approvals", "--json"])
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["proposals"], out
    p = out["proposals"][0]
    assert p["status"] == "proposed"
    assert p["preview"].startswith('APPEND "Drafts"'), p["preview"]
    ids = [p["id"] for p in out["proposals"]]
    d = cli(["approve", *[str(i) for i in ids], "--dry-run"])
    assert d.returncode == 0, d.stderr
    assert 'APPEND "Drafts"' in d.stdout
    assert "DRY-RUN" in d.stdout, "the dry-run is labelled, never confused with doing it"
    assert imap_env.appends == [], "dry-run touches nothing"


def test_approve_saves_to_drafts_on_the_fake_server(cli, data_dir, imap_env):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    assert cli(["draft"]).returncode == 0
    out = json.loads(cli(["approvals", "--json"]).stdout)
    pid = out["proposals"][0]["id"]
    r = cli(["approve", str(pid)])
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "Drafts" in r.stdout and "approved" in r.stdout.lower()
    assert len(imap_env.appends) == 1, "exactly one APPEND for the approved draft"
    # executing again from the CLI: refused (exactly once)
    r2 = cli(["approve", str(pid)])
    assert r2.returncode == 1
    assert "once" in (r2.stdout + r2.stderr).lower()
    assert len(imap_env.appends) == 1


def test_approve_without_a_mailbox_fails_closed_visible(cli, data_dir, monkeypatch):
    for var in ("INBOXPILOT_IMAP_HOST", "INBOXPILOT_IMAP_PORT",
                "INBOXPILOT_IMAP_USER", "INBOXPILOT_IMAP_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    assert cli(["draft"]).returncode == 0
    out = json.loads(cli(["approvals", "--json"]).stdout)
    pid = out["proposals"][0]["id"]
    r = cli(["approve", str(pid)])
    assert r.returncode == 1
    combined = r.stdout + r.stderr
    assert "no mailbox is connected" in combined, combined
    assert "approved" in combined, "the approval itself is recorded"
    out2 = json.loads(cli(["approvals", "--json"]).stdout)
    same = [p for p in out2["proposals"] if p["id"] == pid]
    assert same and same[0]["status"] == "approved", out2


def test_approve_unknown_id_refused(cli, data_dir):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    r = cli(["approve", "999"])
    assert r.returncode == 1
    assert "999" in (r.stdout + r.stderr)


def test_draft_edit_updates_the_proposal_text(cli, data_dir, tmp_path):
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    assert cli(["draft"]).returncode == 0
    out = json.loads(cli(["approvals", "--json"]).stdout)
    p = out["proposals"][0]
    new_text = "Hi there,\n\nEdited by the owner before approving.\n\nPriya"
    f = tmp_path / "edited.txt"
    f.write_text(new_text, encoding="utf-8")
    r = cli(["draft", str(p["thread_id"]), "--text-file", str(f)])
    assert r.returncode == 0, (r.stdout, r.stderr)
    out2 = json.loads(cli(["approvals", "--json"]).stdout)
    p2 = [q for q in out2["proposals"] if q["id"] == p["id"]][0]
    assert new_text.splitlines()[0] in p2["preview"], p2["preview"][:200]
    assert new_text.splitlines()[1] in p2["preview"], p2["preview"][-200:]
    assert p2["preview"].rstrip().endswith("Priya"), "the edited body replaced the scaffold"


def test_serve_runs_the_approval_ui(cli, data_dir, imap_env):
    """The S2 observable result runs through the real server: `serve` starts,
    /healthz answers and the approvals page renders (the Playwright suite
    drives the full browser flow)."""
    port = 47654
    while True:
        try:
            with socket.socket() as s:
                s.bind(("127.0.0.1", port))
            break
        except OSError:
            port += 1
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    assert cli(["draft"]).returncode == 0
    env = dict(os.environ)
    env["INBOXPILOT_IMAP_PORT"] = str(imap_env.port)
    proc = subprocess.Popen([sys.executable, "-m", "inboxpilot", "serve", "--port", str(port)],
                            cwd=str(PROJECT_ROOT), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        deadline = time.monotonic() + 60
        ok = False
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as r:
                    ok = r.status == 200 and b"inboxpilot" in r.read()
                    break
            except (urllib.error.URLError, OSError):
                if proc.poll() is not None:
                    out = proc.stdout.read() if proc.stdout else ""
                    raise AssertionError(f"serve exited rc={proc.returncode}:\n{out}") from None
                time.sleep(0.3)
        assert ok, "serve never became healthy"
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/approvals", timeout=5) as r:
            body = r.read().decode()
        assert "APPEND" in body, "the approvals page shows the exact IMAP operation"
        # the page's OWN words and controls: email-derived data (the draft
        # preview quotes the sender, e.g. "Could you send over ...") sits in
        # data-dyn elements and is content, not an affordance
        chrome = re.sub(r"<(\w+)[^>]*\bdata-dyn\b[^>]*>.*?</\1>", " ", body, flags=re.S)
        assert "send" not in [w for w in chrome.lower().split() if w == "send"], \
            "the UI has no send affordance"
        controls = re.findall(r"<(?:button|a|input|form)\b[^>]*>(?:[^<]*)", body, flags=re.I)
        assert not [c for c in controls if re.search(r"\bsend\b", c, re.I)], \
            "no button, link, input or form names a send action"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            proc.kill()
