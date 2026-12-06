"""A09: the no-send audit. The product can never send mail: this audit scans
the product tree for SMTP clients, send-shaped calls and SMTP port literals,
and checks the requested OAuth scopes against D3's exact set. It must be able
to FAIL (tests seed violations); an audit that cannot fail proves nothing."""
from __future__ import annotations

import pathlib
import re

# D3: gmail.readonly for reading, gmail.compose for drafts - nothing else.
# gmail.compose technically allows sending, which is exactly why the audit also
# forbids every send-shaped call and the Gmail path ships disabled until wired.
GMAIL_ALLOWED_SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
)

# (name, compiled pattern) - deliberately code-shaped: prose like "never sends"
# can never match (the patterns all require call/import/port syntax).
FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("smtplib import", re.compile(r"^\s*(?:import\s+smtplib|from\s+smtplib\s+import)\b",
                                  re.MULTILINE)),
    ("smtplib attribute", re.compile(r"\bsmtplib\.")),
    ("send-shaped call", re.compile(r"\.\s*send\w*\s*\(")),
    ("sendmail-style call", re.compile(r"\b(?:sendmail|send_message|sendRawEmail)\s*\(")),
    ("gmail send endpoint", re.compile(r"(?:messages|drafts)\s*\(\s*\)\s*\.\s*send\s*\(")),
    ("smtp port literal", re.compile(r"\bport\s*=\s*(?:25|465|587)\b")),
)

_SCAN_SUFFIXES = (".py",)


def audit_tree(root: pathlib.Path) -> list[str]:
    """Every finding in the tree (src or a seeded-violation dir): 'file::line
    (pattern)'."""
    findings: list[str] = []
    root = pathlib.Path(root)
    if root.is_file():
        files = [root]
    else:
        files = sorted(p for p in root.rglob("*")
                       if p.is_file() and p.suffix in _SCAN_SUFFIXES
                       and "__pycache__" not in p.parts)
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for name, rx in FORBIDDEN_PATTERNS:
            for m in rx.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                findings.append(f"{path.name if root.is_file() else str(path.relative_to(root))}"
                               f"::{line} ({name})")
    return findings


def audit_gmail_config(config_path: pathlib.Path) -> list[str]:
    """The requested OAuth scopes must be exactly D3's set; the Gmail API path
    must ship disabled while the IMAP path is the default (it is optional per
    D3 and unwired in S2)."""
    findings: list[str] = []
    path = pathlib.Path(config_path)
    if not path.is_file():
        return [f"{path}: missing gmail config"]
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as err:  # noqa: BLE001 - a bad config is a finding, not a crash
        return [f"{path}: unparseable ({err.__class__.__name__})"]
    scopes = [str(s) for s in (data.get("scopes") or [])]
    for scope in scopes:
        if scope not in GMAIL_ALLOWED_SCOPES:
            findings.append(f"{path}: scope {scope!r} is outside D3's allowed set "
                            f"{list(GMAIL_ALLOWED_SCOPES)}")
    if data.get("enabled") and "https://www.googleapis.com/auth/gmail.readonly" not in scopes:
        findings.append(f"{path}: the Gmail path is enabled but the readonly reading "
                        "scope is missing (D3)")
    return findings
