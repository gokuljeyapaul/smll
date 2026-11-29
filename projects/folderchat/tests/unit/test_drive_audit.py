"""S2 audit tests (A15): the app requests only read-only Drive scopes and
contains no Drive write call — a static code + dependency audit whose detector
is proven live by a seeded violation.
"""
from __future__ import annotations

import pathlib
import re

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = PROJECT_ROOT / "src" / "folderchat"

ALLOWED_SCOPES = {
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.metadata.readonly",
}
FORBIDDEN_PATTERNS = [
    r"googleapis\.com/auth/drive(?!\.readonly|\.metadata\.readonly)[\"'/]",
    r"auth/drive\.file",
    r"auth/drive\.appdata",
    r"auth/drive\.scripts",
    r"auth/drive\.install",
    r"files\.update",
    r"files\.create\(",
    r"files\(\)\.create\(",
    r"files\(\)\.update\(",
    r"files\(\)\.trash\(",
    r"files\.trash",
    r"permissions\.create",
    r"permissions\.update",
    r"replies\.create",
    r"comments\.create",
    r"\"/upload/drive",
    r"multipart/related",
]

DRIVE_SDK_PACKAGES = [
    "google-api-python-client",
    "google-api-core",
    "googleapiclient",
    "google-auth",
    "google-auth-oauthlib",
    "google-auth-httplib2",
    "pydrive",
    "pydrive2",
]


def audit_text(text: str) -> list[str]:
    """The A15 code detector: returns a finding per forbidden pattern hit and
    per non-read-only Google scope found."""
    findings: list[str] = []
    scopes = set(re.findall(r"https://www\.googleapis\.com/auth/[a-z.]+", text))
    for s in sorted(scopes - ALLOWED_SCOPES):
        findings.append(f"non-read-only Google scope requested: {s}")
    for pattern in FORBIDDEN_PATTERNS:
        for m in re.finditer(pattern, text):
            findings.append(f"Drive write call pattern {pattern!r}: {m.group(0)!r}")
    return findings


def _source_text() -> str:
    parts = []
    for p in sorted(SRC.rglob("*.py")):
        parts.append(f"### {p.relative_to(PROJECT_ROOT)}\n" + p.read_text(encoding="utf-8"))
    return "\n".join(parts)


def test_audit_passes_on_the_real_source():
    assert audit_text(_source_text()) == [], "the shipped source must be free of Drive write calls"


def test_only_read_only_drive_scopes_in_source():
    text = _source_text()
    found = set(re.findall(r"https://www\.googleapis\.com/auth/[a-z.]+", text))
    assert found, "the read-only scope constant must exist (the direct connection uses it)"
    assert found <= ALLOWED_SCOPES, f"non-read-only Google scopes requested in src/: {found}"


def test_audit_catches_a_seeded_violation():
    """The detector must actually flag violations (seeded sample), or a green
    audit proves nothing."""
    seeded = (
        'SCOPES = ("https://www.googleapis.com/auth/drive",)\n'
        'service.files().create(body={"name": "x"}).execute()\n'
        'requests.post("https://www.googleapis.com/upload/drive/v3/files",\n'
        '             data=open("payload.bin", "rb"), headers={"Content-Type": "multipart/related"})\n'
    )
    findings = audit_text(seeded)
    assert any("auth/drive" in f for f in findings), findings
    assert any("create" in f and "files" in f for f in findings), findings
    assert any("upload/drive" in f or "multipart" in f for f in findings), findings


def test_drive_http_calls_are_get_only_and_token_post_only():
    """The adapter speaks GET to every Drive endpoint; the only POST goes to
    the OAuth token endpoint (refresh + code exchange) — checked on the actual
    request-invocation code, not just endpoint strings."""
    drive_py = (SRC / "drive.py").read_text(encoding="utf-8")
    verbs = set(re.findall(r"self\._request\(\s*[\"'](\w+)[\"']", drive_py))
    assert verbs == {"GET", "POST"}, (
        f"the adapter's audited request helper may only ever be called with GET "
        f"(Drive reads) or POST (the OAuth token endpoint): {verbs}")
    # every POST must be the token exchange, not a Drive write
    posts = re.findall(r"self\._request\(\s*[\"']POST[\"'],\s*([^)]+)", drive_py)
    for call in posts:
        assert "token" in call.lower(), f"a POST that is not the token exchange: {call}"


def test_dependencies_contain_no_drive_sdk():
    """Dependency audit: the app pins no Google Drive SDK — every Drive call is
    one our own audited code makes over stdlib HTTP."""
    req = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    for pkg in DRIVE_SDK_PACKAGES:
        assert pkg.lower() not in req, f"pinned dependency {pkg} is a Drive SDK (A15 dependency audit)"
    assert "keyring" in req, "the keyring pin must be present (tokens live in the OS keyring, D3)"
