"""I155: the A09 no-send audit strengthened from a bypassable regex to defence
in depth - the AST layer (send paths held in string constants, dynamic and
obfuscated imports, concatenated getattr names, SMTP ports held in variables
or passed positionally) plus the OAuth scope check on the product source.

The calibration set is the review's bypass list verbatim: one seeded file per
shape, each invisible to layer 1 (the regex, KEPT byte-identical) BY
CONSTRUCTION and each tripping its expected AST detector. A seed the regex
caught would prove nothing about the AST layer - the invisibility row pins
that; it is also the review's RED fact: today's audit lets every one of
these shapes through.

RED on the unfixed tree: the AST + scope surface does not exist (per-test
asserts on the audit module, never import errors)."""
from __future__ import annotations

import pytest

from conftest import PROJECT_ROOT

pytestmark = pytest.mark.fast
SRC = PROJECT_ROOT / "src"

# one seeded file per bypass shape the review listed, with the AST detector
# that MUST trip on it (file name -> (source, expected detector))
BYPASS_SEEDS: dict[str, tuple[str, str]] = {
    # a raw HTTP POST to the Gmail REST send path is a STRING, not a call
    # shape - invisible to every regex pattern
    "bypass_gmail_messages_send_url.py": (
        'URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"\n',
        "ast gmail send url constant"),
    "bypass_gmail_drafts_send_url.py": (
        'URL = "https://gmail.googleapis.com/gmail/v1/users/me/drafts/send"\n',
        "ast gmail send url constant"),
    # an SMTP relay host as a string constant
    "bypass_smtp_host_string.py": (
        'HOST = "smtp.gmail.com"\n',
        "ast smtp string constant"),
    # getattr with a concatenated (non-literal) name on a service object
    "bypass_getattr_concat.py": (
        'resp = getattr(service.users().messages(), "se" + "nd")(userId="me", body=b)\n',
        "ast obfuscated getattr"),
    # importlib.import_module with a concatenated module name
    "bypass_importlib_concat.py": (
        'import importlib\nmailer = importlib.import_module("smtp" + "lib")\n',
        "ast dynamic sender import"),
    # __import__ of the sender library
    "bypass_dunder_import.py": (
        'mod = __import__("smtplib")\n',
        "ast dynamic sender import"),
    # smtplib reached through an alias module: the library's name only ever
    # appears inside a string argument, never as an import or attribute
    "bypass_alias_module.py": (
        'import importlib\n_alias = importlib.import_module("smtplib")\n'
        '_alias.SMTP("relay.example.com")\n',
        "ast dynamic sender import"),
    # raw socket.create_connection with the port held in a variable
    "bypass_socket_port_variable.py": (
        "import socket\nsubmission_port = 587\n"
        "conn = socket.create_connection((host, submission_port))\n",
        "ast smtp port integer"),
    # the port passed positionally (SMTP_SSL(host, 465)); the sender library
    # itself arrives through the dynamic import above
    "bypass_positional_smtp_port.py": (
        'import importlib\nSMTP_SSL = importlib.import_module("smtplib").SMTP_SSL\n'
        "client = SMTP_SSL(host, 465)\n",
        "ast smtp port integer"),
    # email.mime is how MIME messages are CONSTRUCTED for sending
    "bypass_email_mime_sender.py": (
        'from email.mime.text import MIMEText\nmsg = MIMEText("outbound body")\n',
        "ast sender-module import"),
    # the async SMTP client library
    "bypass_aiosmtplib_import.py": (
        "import aiosmtplib\n",
        "ast sender-module import"),
}
# the scope shapes the review named: the send scope and the full-access scope
SCOPE_SEEDS: dict[str, tuple[str, str]] = {
    "bypass_scope_gmail_send.py": (
        'SCOPES = ["https://www.googleapis.com/auth/gmail.send"]\n',
        "ast forbidden oauth scope"),
    "bypass_scope_full_mail.py": (
        'SCOPES = ["https://mail.google.com/"]\n',
        "ast forbidden oauth scope"),
}


def _ast_surface_exists() -> bool:
    from inboxpilot import audit as audit_mod

    return all(hasattr(audit_mod, name) for name in
               ("audit_ast_tree", "audit_source_scopes"))


def _seed_dir(tmp_path, seeds: dict[str, tuple[str, str]]):
    base = tmp_path / "seeded"
    base.mkdir(exist_ok=True)
    for name, (text, _) in seeds.items():
        (base / name).write_text(text, encoding="utf-8")
    return base


def test_the_ast_and_scope_audit_surface_exists():
    """The I155 surface: the AST scan + the source scope check (layer 2)."""
    assert _ast_surface_exists(), \
        "the I155 AST no-send + source-scope audit surface exists"


def test_each_bypass_seed_is_invisible_to_the_regex_layer(tmp_path):
    """The gap receipt (the review's RED fact, pinned forever): layer 1 - the
    regex, KEPT - cannot see any of these shapes, which is exactly why the
    AST layer exists. If a seed ever trips the regex, the calibration set
    has stopped proving the AST layer: move the shape, never delete it."""
    from inboxpilot.audit import audit_tree

    for seeds in (BYPASS_SEEDS, SCOPE_SEEDS):
        for name, (text, _) in seeds.items():
            seeded = tmp_path / name
            seeded.write_text(text, encoding="utf-8")
            findings = audit_tree(seeded)
            assert findings == [], \
                f"{name} must stay invisible to the regex layer " \
                f"(it is the AST layer's calibration set): {findings}"


def test_every_bypass_shape_trips_its_expected_ast_detector(tmp_path):
    """The calibration: every review-listed bypass shape trips its own named
    AST detector - not merely 'some finding'."""
    assert _ast_surface_exists(), "the AST no-send scan surface exists (I155)"
    from inboxpilot.audit import audit_ast_tree

    base = _seed_dir(tmp_path, BYPASS_SEEDS)
    findings = audit_ast_tree(base)
    for name, (_, expected) in BYPASS_SEEDS.items():
        hits = [f for f in findings if f.startswith(f"seeded/{name}::")]
        assert hits, f"{name} sailed through the AST no-send scan: {findings}"
        assert any(f"({expected})" in h for h in hits), \
            f"{name} tripped {hits} but its expected detector is ({expected})"


def test_every_scope_shape_trips_the_source_scope_check(tmp_path):
    """The review's step 2: the send scope and the full-access scope can
    never appear in the product source - not only in the config."""
    assert _ast_surface_exists(), "the source-scope audit surface exists (I155)"
    from inboxpilot.audit import audit_source_scopes

    base = _seed_dir(tmp_path, SCOPE_SEEDS)
    findings = audit_source_scopes(base)
    for name, (_, expected) in SCOPE_SEEDS.items():
        hits = [f for f in findings if f.startswith(f"seeded/{name}::")]
        assert hits, f"{name} sailed through the source scope check: {findings}"
        assert any(f"({expected})" in h for h in hits), \
            f"{name} tripped {hits} but its expected detector is ({expected})"


def test_the_real_tree_passes_the_ast_scan_and_the_scope_check():
    """The clean-tree gate: the real src/ carries none of the shapes above."""
    assert _ast_surface_exists(), "the AST no-send scan surface exists (I155)"
    from inboxpilot.audit import audit_ast_tree, audit_source_scopes

    ast_findings = audit_ast_tree(SRC)
    assert ast_findings == [], f"AST no-send findings in the product tree: {ast_findings}"
    scope_findings = audit_source_scopes(SRC)
    assert scope_findings == [], \
        f"forbidden OAuth scopes in the product source: {scope_findings}"


def test_the_clean_control_passes_every_layer(tmp_path):
    """The no-false-positive control: a clean file next to the violations
    stays clean on the regex layer AND the AST layer AND the scope check."""
    assert _ast_surface_exists(), "the AST no-send scan surface exists (I155)"
    from inboxpilot.audit import audit_ast_tree, audit_source_scopes, audit_tree

    base = _seed_dir(tmp_path, BYPASS_SEEDS)
    (base / "clean_control.py").write_text(
        'def add(a, b):\n    return a + b\n\n\nGREETING = "hello"\n',
        encoding="utf-8")
    for finder in (audit_tree, audit_ast_tree, audit_source_scopes):
        clean = [f for f in finder(base) if "clean_control.py" in f]
        assert clean == [], f"the clean control tripped {finder.__name__}: {clean}"


def test_layer_one_the_regex_keeps_its_exact_detectors():
    """G2: the regex layer STAYS - byte-identical semantics, every one of its
    detector names unchanged. The AST layer is added UNDER it, never instead
    of it (the existing A09 tests keep their seeded regex controls green)."""
    from inboxpilot.audit import FORBIDDEN_PATTERNS

    assert [name for name, _ in FORBIDDEN_PATTERNS] == [
        "smtplib import", "smtplib attribute", "send-shaped call",
        "sendmail-style call", "gmail send endpoint", "smtp port literal"], \
        "the regex layer (layer 1) must keep its exact detectors (G2: never weakened)"


def test_the_allowed_scopes_stay_exactly_d3s_set():
    """The scope check asserts D3's exact allowed set - the AST layer and the
    config check share it (audit_gmail_config's existing contract)."""
    assert _ast_surface_exists(), "the source-scope audit surface exists (I155)"
    from inboxpilot.audit import GMAIL_ALLOWED_SCOPES, audit_gmail_config

    assert GMAIL_ALLOWED_SCOPES == (
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.compose")
    assert audit_gmail_config(PROJECT_ROOT / "config" / "gmail.yaml") == []
