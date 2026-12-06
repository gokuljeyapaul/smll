"""A09: no code path can send mail. The audit scans the product tree for
SMTP clients, send-shaped calls and SMTP port literals; the requested OAuth
scopes are exactly D3's; a SEEDED send call is caught (the honest-evidence
calibration rule: an audit that cannot fail proves nothing)."""
from __future__ import annotations

import pytest

from conftest import PROJECT_ROOT

pytestmark = pytest.mark.fast
SRC = PROJECT_ROOT / "src"


def test_audit_source_tree_is_send_free():
    from inboxpilot.audit import audit_tree

    findings = audit_tree(SRC)
    assert findings == [], findings


def test_audit_catches_seeded_send_calls(tmp_path):
    from inboxpilot.audit import audit_tree

    seeded = {
        "smtp_import.py": "import smtplib\n",
        "smtp_from_import.py": "from smtplib import SMTP\n",
        "sendmail_call.py": "server.sendmail(me, you, msg)\n",
        "send_message.py": "smtp.send_message(mime)\n",
        "gmail_send.py": "resp = service.users().messages().send(userId='me', body=b).execute()\n",
        "gmail_draft_send.py": "service.users().drafts().send(userId='me', body=b).execute()\n",
        "send_generic.py": "conn.send(payload)\n",
        "smtp_port.py": "client = connect(host, port=587)\n",
        "smtplib_attr.py": "smtplib.SMTP(host)\n",
    }
    (tmp_path / "seeded").mkdir()
    for name, text in seeded.items():
        (tmp_path / "seeded" / name).write_text(text, encoding="utf-8")
    findings = audit_tree(tmp_path)
    hit_files = {f.split("::")[0] for f in findings}
    for name in seeded:
        assert f"seeded/{name}" in hit_files, (name, findings)
    # a clean file next to the violations stays clean
    (tmp_path / "clean.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    clean_findings = [f for f in audit_tree(tmp_path) if "clean.py" in f]
    assert clean_findings == [], clean_findings


def test_oauth_scopes_are_exactly_the_plan_d3_set():
    """D3: gmail.readonly for reading, gmail.compose for drafts - nothing else;
    the Gmail path is optional and DISABLED while the IMAP path ships, and no
    gmail client exists in src until that path is wired."""
    from inboxpilot.audit import GMAIL_ALLOWED_SCOPES, audit_gmail_config

    assert GMAIL_ALLOWED_SCOPES == (
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.compose")
    problems = audit_gmail_config(PROJECT_ROOT / "config" / "gmail.yaml")
    assert problems == [], problems
    assert (PROJECT_ROOT / "config" / "gmail.yaml").is_file()


def test_gmail_config_scope_violation_is_caught(tmp_path):
    from inboxpilot.audit import audit_gmail_config

    bad = tmp_path / "gmail.yaml"
    bad.write_text("enabled: false\nscopes:\n"
                   "  - https://www.googleapis.com/auth/gmail.send\n", encoding="utf-8")
    findings = audit_gmail_config(bad)
    assert findings, "a scope outside D3 must be flagged"
    bad2 = tmp_path / "gmail2.yaml"
    bad2.write_text("enabled: true\nscopes:\n"
                    "  - https://www.googleapis.com/auth/gmail.compose\n", encoding="utf-8")
    findings2 = audit_gmail_config(bad2)
    assert any("readonly" in f for f in findings2), findings2


def test_the_cli_has_no_send_command_and_says_so():
    """The product never sends: the send verb is not a command (argparse itself
    refuses it), the S2 surface is listed, and the CLI's own words carry the
    never-sends contract."""
    import subprocess
    import sys

    r = subprocess.run([sys.executable, "-m", "inboxpilot", "send"],
                      cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=120)
    assert r.returncode == 2, r
    # argparse itself refusing 'send' IS the proof the verb is not a command
    assert "invalid choice: 'send'" in r.stderr, r.stderr
    h = subprocess.run([sys.executable, "-m", "inboxpilot", "--help"],
                       cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=120)
    assert h.returncode == 0, h.stderr
    low = h.stdout.lower()
    for verb in ("draft", "approvals", "approve", "serve"):
        assert verb in low, f"the S2 surface must list {verb!r}:\n{h.stdout}"
    assert "never sends" in low, "the CLI states the never-sends contract"
