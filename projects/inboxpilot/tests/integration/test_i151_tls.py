"""I151 (issue #151, the email-client-engineering posture 9): TLS is verified,
always - and it is the default.

The 2026-12-08 review found ``ImapConn`` constructing ``imaplib.IMAP4_SSL(host,
port)`` with NO ssl_context and defaulting to ``ssl=False``. On THIS
interpreter (3.11.18) imaplib's default context is ``ssl._create_stdlib_context``
- ``check_hostname=False, verify_mode=CERT_NONE`` (probed: it ACCEPTS a
self-signed certificate) - so a network-path attacker (cafe Wi-Fi, a hostile
resolver) could impersonate the mail server and capture the password and mail,
and the product reached for plaintext unless told otherwise.

The fix (the issue's contract): an explicitly VERIFIED context
(``ssl.create_default_context()`` - ``check_hostname=True`` and
``CERT_REQUIRED`` written in the code, not inherited from the interpreter
version), ``ssl=True`` by default in ``ImapConn.__init__`` (the form's
checkbox is already default-on), plaintext only for loopback hosts (the fake
test server's shape) or behind an explicit test-only flag - refused otherwise
with a visible error - and an optional custom CA bundle path via settings
(``INBOXPILOT_IMAP_CA_BUNDLE``, persisted as ``imap_ca_bundle``) for
self-hosted mail servers. There is no switch that turns verification off, and
this suite asserts its absence.

RED on the pre-fix tree (the issue's RED line first): a local TLS IMAP server
with a SELF-SIGNED certificate - today ``ImapConn(..., ssl=True)`` connects,
logs in and lists folders; the test asserts the refusal and fails with that
receipt. The remaining failures: the default is plaintext, no CA-bundle
parameter exists, non-loopback plaintext is attempted (the offline guard's
tripwire fires), and nothing threads or persists a bundle.
"""
from __future__ import annotations

import datetime
import inspect
import ipaddress
import json
import pathlib
import re
import threading
import urllib.parse

import pytest

from conftest import IMAP_CONTRACTS

pytestmark = pytest.mark.fast

_CSRF_FIELD = "csrf_token"


# --------------------------------------------------------- synthetic TLS certs
@pytest.fixture(scope="module")
def tls_material(tmp_path_factory):
    """Synthetic certificates generated per run with the pinned ``cryptography``
    package (G3: no real identity, no secret - every key lives in a tmp_path):
    a self-signed server certificate NO CA anywhere trusts (the attacker shape
    and the RED premise), a local CA with a server certificate it signed (the
    issue's fix item 4: an honestly-obtained, locally-generated CA in the
    bundle path), and a second, different CA whose bundle trusts nothing the
    servers present. Every server certificate carries SANs for 127.0.0.1, ::1
    and localhost, so a refusal can only ever be about trust, never about the
    hostname."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    out = tmp_path_factory.mktemp("i151-tls")
    utc = datetime.UTC
    now = datetime.datetime.now(utc)
    not_before = now - datetime.timedelta(days=1)
    not_after = now + datetime.timedelta(days=825)

    def server_key() -> rsa.RSAPrivateKey:
        return rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def ca(name: str) -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
        key = server_key()
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        cert = (x509.CertificateBuilder()
                .subject_name(subject).issuer_name(subject)
                .public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(not_before).not_valid_after(not_after)
                .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                .sign(key, hashes.SHA256()))
        return key, cert

    def server_cert(common_name: str, sign_key: rsa.RSAPrivateKey,
                    issuer: x509.Name) -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
        key = server_key()
        cert = (x509.CertificateBuilder()
                .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)]))
                .issuer_name(issuer)
                .public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(not_before).not_valid_after(not_after)
                .add_extension(x509.SubjectAlternativeName([
                    x509.DNSName("localhost"),
                    x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                    x509.IPAddress(ipaddress.ip_address("::1")),
                ]), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .sign(sign_key, hashes.SHA256()))
        return key, cert

    def combined(path: pathlib.Path, key: rsa.RSAPrivateKey, cert: x509.Certificate) -> str:
        path.write_bytes(cert.public_bytes(serialization.Encoding.PEM)
                         + key.private_bytes(serialization.Encoding.PEM,
                                              serialization.PrivateFormat.TraditionalOpenSSL,
                                              serialization.NoEncryption()))
        return str(path)

    def bundle(path: pathlib.Path, cert: x509.Certificate) -> str:
        path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        return str(path)

    # the attacker / RED shape: a server certificate signed by nobody
    self_key = server_key()
    self_subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "selfsigned.example.test")])
    self_cert = (x509.CertificateBuilder()
                 .subject_name(self_subject).issuer_name(self_subject)
                 .public_key(self_key.public_key())
                 .serial_number(x509.random_serial_number())
                 .not_valid_before(not_before).not_valid_after(not_after)
                 .add_extension(x509.SubjectAlternativeName([
                     x509.DNSName("localhost"),
                     x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                     x509.IPAddress(ipaddress.ip_address("::1")),
                 ]), critical=False)
                 .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                 .sign(self_key, hashes.SHA256()))
    # the self-hosted shape: a local CA the operator configures in the bundle
    ca_key, ca_cert = ca("inboxpilot local test CA")
    signed_key, signed_cert = server_cert("ca-signed.example.test", ca_key, ca_cert.subject)
    # a different CA: a configured bundle that still trusts nothing here
    other_key, other_cert = ca("inboxpilot OTHER test CA")

    return {
        "selfsigned_cert": combined(out / "selfsigned.pem", self_key, self_cert),
        "ca_bundle": bundle(out / "local-ca-bundle.pem", ca_cert),
        "ca_signed_cert": combined(out / "ca-signed.pem", signed_key, signed_cert),
        "other_ca_bundle": bundle(out / "other-ca-bundle.pem", other_cert),
    }


@pytest.fixture
def selfsigned_imap(tls_material):
    """The fake IMAP contract server behind TLS with a certificate no CA
    trusts - the issue's RED server."""
    from fake_imap import FakeImapServer

    server = FakeImapServer(IMAP_CONTRACTS).start(tls_certfile=tls_material["selfsigned_cert"])
    yield server
    server.stop()


@pytest.fixture
def ca_signed_imap(tls_material):
    """The fake IMAP contract server behind TLS with a certificate the local
    test CA signed - the custom-CA-bundle shape a self-hosted server has."""
    from fake_imap import FakeImapServer

    server = FakeImapServer(IMAP_CONTRACTS).start(tls_certfile=tls_material["ca_signed_cert"])
    yield server
    server.stop()


def _creds(server) -> dict:
    return {"user": server.credentials["user"], "password": server.credentials["password"]}


def _logins(server) -> list[str]:
    return [c for c in server.commands if "LOGIN" in c.upper()]


# ------------------------------------------------- the issue's acceptance lines
def test_self_signed_tls_imap_server_is_refused(selfsigned_imap):
    """The issue's RED line verbatim: a local TLS IMAP server with a
    self-signed certificate. Post-fix ``ImapConn(..., ssl=True)`` must REFUSE
    it with a visible ``certificate verify failed`` error, and the LOGIN (the
    password) must never reach the server. On the pre-fix tree this test FAILS
    with the receipt below - the connection is accepted."""
    from inboxpilot.imapconn import ImapConn, MailboxUnreachable

    creds = _creds(selfsigned_imap)
    err: Exception | None = None
    conn = None
    try:
        conn = ImapConn("127.0.0.1", selfsigned_imap.port, creds["user"],
                        creds["password"], ssl=True)
    except Exception as e:  # noqa: BLE001 - the refusal is the expected path
        err = e
    if conn is not None:
        folders = conn.list_folders()
        conn.logout()
        pytest.fail("I151 RED: the self-signed TLS IMAP server was ACCEPTED - "
                    f"ImapConn(ssl=True) connected, logged in and listed {folders} without "
                    "verifying the server's certificate (imaplib's default context does no "
                    "verification: the password and mail were one network hop from capture)")
    assert isinstance(err, MailboxUnreachable), f"the refusal must be the visible error, got {err!r}"
    assert "certificate verify failed" in str(err).lower(), err
    assert _logins(selfsigned_imap) == [], "the LOGIN (the password) must never reach the server"


def test_tls_is_the_default_and_it_is_verified(ca_signed_imap, tls_material):
    """The fix's item 2: ``ssl=True`` is the DEFAULT in ``ImapConn.__init__``
    (aligning the connection class with the form's default-on checkbox), and
    the default connection is a VERIFIED TLS one - connecting with no ``ssl``
    choice at all reaches the CA-signed server over verified TLS, not
    plaintext."""
    from inboxpilot.imapconn import ImapConn

    default = inspect.signature(ImapConn.__init__).parameters["ssl"].default
    assert default is True, "ImapConn.__init__ must default to ssl=True (the issue's fix item 2)"
    creds = _creds(ca_signed_imap)
    conn = ImapConn("127.0.0.1", ca_signed_imap.port, creds["user"], creds["password"],
                    ssl_ca_bundle=tls_material["ca_bundle"])
    folders = conn.list_folders()
    conn.logout()
    assert "INBOX" in folders, "the no-kwarg (default-TLS) connection listed the mailbox"
    assert _logins(ca_signed_imap), "the login reached the server over verified TLS"


def test_plaintext_is_refused_for_non_loopback_hosts_before_any_connection(offline):
    """The fix's item 3: plaintext is a loopback-only shape. A non-loopback
    host with SSL off is refused with a VISIBLE error BEFORE any socket is
    opened (the offline guard's tripwire proves no connection was attempted -
    the refusal must not depend on the network answering)."""
    from inboxpilot.imapconn import ImapConn, MailboxUnreachable

    with pytest.raises(MailboxUnreachable, match="plaintext"):
        ImapConn("mail.example.test", 143, "user@example.test", "pw", ssl=False)


def test_the_plaintext_test_only_flag_permits_the_attempt(offline):
    """The fix's item 3's escape hatch: an EXPLICIT test-only flag permits a
    non-loopback plaintext ATTEMPT (a test server bound to another interface).
    With the flag the refusal is gone and the connection attempt begins - the
    offline guard's tripwire fires; without it (the test above) the attempt
    never starts."""
    from inboxpilot.imapconn import ImapConn

    with pytest.raises(AssertionError, match="network access attempted"):
        ImapConn("mail.example.test", 143, "user@example.test", "pw", ssl=False,
                 test_only_plaintext=True)


def test_the_plaintext_allowance_is_exactly_the_loopback_set(fake_imap):
    """The loopback allowance keeps every fake-server fixture working: a real
    plaintext connection to 127.0.0.1 still connects, and the allowance is
    exactly the set the /connect form enforces (127.0.0.1, localhost, ::1) -
    nothing else, not even adjacent loopback octets."""
    from inboxpilot.imapconn import ImapConn, _is_loopback_host

    creds = _creds(fake_imap)
    conn = ImapConn("127.0.0.1", fake_imap.port, creds["user"], creds["password"], ssl=False)
    assert "INBOX" in conn.list_folders()
    conn.logout()
    assert _is_loopback_host("127.0.0.1") and _is_loopback_host("localhost") \
        and _is_loopback_host("::1") and _is_loopback_host("LOCALHOST")
    assert not _is_loopback_host("mail.example.test") and not _is_loopback_host("127.0.0.2") \
        and not _is_loopback_host("127.1.2.3")


def test_a_server_trusted_via_the_configured_ca_bundle_connects(ca_signed_imap, tls_material):
    """The issue's GREEN line: a server whose certificate is trusted via the
    configured CA bundle CONNECTS - the self-hosted shape (a locally-generated
    CA in the bundle path), verified end to end through the real imaplib TLS
    stack."""
    from inboxpilot.imapconn import ImapConn

    creds = _creds(ca_signed_imap)
    conn = ImapConn("127.0.0.1", ca_signed_imap.port, creds["user"], creds["password"],
                    ssl=True, ssl_ca_bundle=tls_material["ca_bundle"])
    assert "INBOX" in conn.list_folders()
    conn.logout()
    assert _logins(ca_signed_imap), "the verified login reached the CA-trusted server"


def test_a_bundle_that_does_not_trust_the_server_still_refuses(ca_signed_imap, tls_material):
    """The bundle is a TRUST ANCHOR, not a bypass: a configured CA bundle that
    did not sign the server's certificate still refuses with the visible
    certificate error, and the LOGIN never reaches the server."""
    from inboxpilot.imapconn import ImapConn, MailboxUnreachable

    creds = _creds(ca_signed_imap)
    with pytest.raises(MailboxUnreachable, match="certificate verify failed"):
        ImapConn("127.0.0.1", ca_signed_imap.port, creds["user"], creds["password"],
                 ssl=True, ssl_ca_bundle=tls_material["other_ca_bundle"])
    assert _logins(ca_signed_imap) == []


def test_an_unusable_ca_bundle_fails_closed_visibly(ca_signed_imap):
    """A configured bundle path that does not exist is a VISIBLE fail-closed
    error, never a crash and never a silent fallback to no verification."""
    from inboxpilot.imapconn import ImapConn, MailboxUnreachable

    creds = _creds(ca_signed_imap)
    with pytest.raises(MailboxUnreachable, match="CA bundle"):
        ImapConn("127.0.0.1", ca_signed_imap.port, creds["user"], creds["password"],
                 ssl=True, ssl_ca_bundle="/nonexistent/i151-bundle.pem")
    assert _logins(ca_signed_imap) == []


def test_connect_imap_threads_the_bundle_and_never_retries_a_cert_failure(
        ca_signed_imap, selfsigned_imap, tls_material):
    """The settings-dict path end to end: ``connect_imap`` threads the
    configured CA bundle into the verified context (the CA-signed server
    connects on the first attempt), and a certificate failure is NOT transient
    - the bounded-retry loop refuses visibly on the FIRST attempt and burns no
    backoff sleeps (the password is never re-sent to a server whose
    certificate already failed verification)."""
    from inboxpilot.imapconn import MailboxUnreachable, connect_imap

    creds = _creds(ca_signed_imap)
    good = {"host": "127.0.0.1", "port": ca_signed_imap.port, "user": creds["user"],
            "password": creds["password"], "ssl": True, "ca_bundle": tls_material["ca_bundle"]}
    conn, used = connect_imap(good, attempts=2, delay=0.01)
    assert used == 1 and "INBOX" in conn.list_folders()
    conn.logout()

    bad = dict(good, port=selfsigned_imap.port)
    sleeps: list[float] = []
    with pytest.raises(MailboxUnreachable, match="certificate verify failed"):
        connect_imap(bad, attempts=3, delay=1.0, sleeper=lambda s: sleeps.append(s))
    assert sleeps == [], "a certificate failure is not transient: no retries, no backoff"
    assert _logins(selfsigned_imap) == []


# ------------------------------------------------------- the settings surfaces
def test_imap_settings_and_from_env_carry_the_ca_bundle(ca_signed_imap, tls_material,
                                                        monkeypatch):
    """The env settings surface (the documented test/CI path): the optional
    CA bundle travels as ``INBOXPILOT_IMAP_CA_BUNDLE`` (empty = the system
    default trust store), and ``ImapConn.from_env`` - the full product path -
    connects over verified TLS through it."""
    from inboxpilot.config import imap_settings
    from inboxpilot.imapconn import ImapConn

    creds = _creds(ca_signed_imap)
    for key, value in (("INBOXPILOT_IMAP_HOST", "127.0.0.1"),
                       ("INBOXPILOT_IMAP_PORT", str(ca_signed_imap.port)),
                       ("INBOXPILOT_IMAP_USER", creds["user"]),
                       ("INBOXPILOT_IMAP_PASSWORD", creds["password"])):
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("INBOXPILOT_IMAP_CA_BUNDLE", tls_material["ca_bundle"])
    settings = imap_settings()
    assert settings["ca_bundle"] == tls_material["ca_bundle"], \
        "the optional CA bundle is a settings key (INBOXPILOT_IMAP_CA_BUNDLE)"
    monkeypatch.setenv("INBOXPILOT_IMAP_CA_BUNDLE", "")
    assert imap_settings()["ca_bundle"] == "", "empty = the system default trust store"
    monkeypatch.setenv("INBOXPILOT_IMAP_CA_BUNDLE", tls_material["ca_bundle"])
    conn = ImapConn.from_env()  # no INBOXPILOT_IMAP_SSL set: TLS is the default
    assert "INBOX" in conn.list_folders(), "the env path connects over verified TLS"
    conn.logout()


def test_connect_mailbox_persists_the_bundle_and_mailbox_settings_reads_it(
        ca_signed_imap, tls_material, tmp_path, monkeypatch):
    """The recorded-settings surface: ``connect_mailbox`` persists the
    non-secret CA bundle path as ``imap_ca_bundle`` (one transaction with the
    other settings), and ``mailbox_settings`` reads it back - the recorded
    value when the env is silent, the env value when it is set."""
    from inboxpilot.credentials import connect_mailbox
    from inboxpilot.store import Store
    from inboxpilot.sync import mailbox_settings

    creds = _creds(ca_signed_imap)
    db = tmp_path / "i151-store.sqlite"
    settings = {"host": "127.0.0.1", "port": ca_signed_imap.port, "user": creds["user"],
                "password": creds["password"], "ssl": True,
                "ca_bundle": tls_material["ca_bundle"], "drafts_folder": "Drafts"}
    report = connect_mailbox(str(db), store_password_in_keyring=False,
                             settings=settings, password=creds["password"])
    assert report["folders"], "the CA-trusted server connected through the connect path"
    store = Store(db)
    assert store.meta_get("imap_ca_bundle") == tls_material["ca_bundle"], \
        "the CA bundle persists with the other non-secret settings"
    assert store.meta_get("imap_ssl") == "1"

    for key in ("INBOXPILOT_IMAP_HOST", "INBOXPILOT_IMAP_PORT", "INBOXPILOT_IMAP_USER",
                "INBOXPILOT_IMAP_SSL", "INBOXPILOT_IMAP_CA_BUNDLE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", creds["password"])
    read_back = mailbox_settings(store)
    assert read_back["ca_bundle"] == tls_material["ca_bundle"], \
        "mailbox_settings resolves the bundle from the recorded connect state"
    monkeypatch.setenv("INBOXPILOT_IMAP_CA_BUNDLE", tls_material["other_ca_bundle"])
    assert mailbox_settings(store)["ca_bundle"] == tls_material["other_ca_bundle"], \
        "the env value overrides the recorded one"


def test_no_switch_that_turns_verification_off_exists():
    """The issue's fix item 4's negative: there is NO switch that disables
    certificate verification - not in the connection class, not in the
    settings surfaces, not in the connect form. The only trust control is the
    CA bundle path, which ADDS an anchor; it never removes verification."""
    src = pathlib.Path(__file__).resolve().parents[2] / "src" / "inboxpilot"
    banned = re.compile(r"(?i)CERT_NONE|check_hostname\s*=\s*False|verify_mode\s*=\s*(0|ssl"
                        r"\.CERT_NONE)|insecure|no[_-]?verify|ignore[_-]?cert|verify\s*=\s*False")
    for name in ("imapconn.py", "config.py", "credentials.py", "sync.py", "webapp.py"):
        text = (src / name).read_text(encoding="utf-8")
        assert not banned.search(text), \
            f"{name} carries a switch that turns TLS verification off - the issue forbids one"
    from inboxpilot.imapconn import ImapConn

    for pname in inspect.signature(ImapConn.__init__).parameters:
        assert not re.search(r"(?i)insecure|no.?verify|ignore|skip.?verify|verify.?false", pname), \
            f"ImapConn must not grow a verification-disabling parameter (found {pname!r})"
    form = (src / "templates" / "connect.html").read_text(encoding="utf-8")
    checkbox = re.search(r'<input type="checkbox" name="ssl"[^>]*>', form)
    assert checkbox and "checked" in checkbox.group(0), \
        "the connect form's TLS checkbox stays default-on (#150's shape, kept)"


# ------------------------------------------------------- the web /connect path
class _FileKeyring:
    """A real, file-backed keyring backend (the I150 pattern): the OS
    keyring's own API over a JSON file in a tmp_path - thread-safe, no
    secrets in git. The product's credential store works through it
    unchanged; the CI host's own backend is the fail one."""

    def __init__(self, path: pathlib.Path) -> None:
        import keyring.backend

        self._path = pathlib.Path(path)

        class _Backend(keyring.backend.KeyringBackend):
            priority = 10  # type: ignore[assignment]  # beats the fail backend (0)

            def __init__(self, file_path: pathlib.Path) -> None:
                self._path = pathlib.Path(file_path)
                self._lock = threading.Lock()
                super().__init__()

            def _load(self) -> dict:
                if self._path.exists():
                    return dict(json.loads(self._path.read_text(encoding="utf-8")))
                return {}

            def _save(self, data: dict) -> None:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._path.write_text(json.dumps(data), encoding="utf-8")

            def set_password(self, service: str, username: str, password: str) -> None:
                with self._lock:
                    data = self._load()
                    data.setdefault(service, {})[username] = password
                    self._save(data)

            def get_password(self, service: str, username: str) -> str | None:
                with self._lock:
                    return self._load().get(service, {}).get(username)

            def delete_password(self, service: str, username: str) -> None:
                with self._lock:
                    data = self._load()
                    data.get(service, {}).pop(username, None)
                    self._save(data)

        self._backend = _Backend(self._path)

    def install(self) -> None:
        import keyring.core

        self._before = keyring.core.get_keyring()
        keyring.core.set_keyring(self._backend)

    def restore(self) -> None:
        import keyring.core

        keyring.core.set_keyring(self._before)


class _RawSession:
    """The browser's same-origin posture over raw ASGI (the I150 shape, kept
    verbatim): the session cookie the first GET mints plus the CSRF token
    rendered into the page's forms, driving the real app object in-process
    from a dedicated thread (an ambient event loop left by an earlier suite
    member must not break asyncio.run)."""

    def __init__(self, app) -> None:
        self.app, self.cookie, self.token = app, "", ""

    def _call(self, method: str, path: str, data: dict | None = None,
              headers: dict | None = None) -> tuple[int, str, dict[str, str]]:
        import asyncio

        body = urllib.parse.urlencode(data or {}).encode("utf-8") \
            if data is not None else b""
        raw = [(b"host", b"127.0.0.1:8000")]
        for k, v in (headers or {}).items():
            raw.append((k.lower().encode("utf-8"), str(v).encode("utf-8")))
        if data is not None:
            raw.append((b"content-type", b"application/x-www-form-urlencoded"))
            raw.append((b"content-length", str(len(body)).encode("utf-8")))
        if self.cookie:
            raw.append((b"cookie", self.cookie.encode("utf-8")))
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
                 "http_version": "1.1", "method": method, "scheme": "http",
                 "path": path.split("?")[0], "raw_path": path.encode("utf-8"),
                 "query_string": (path.split("?")[1].encode("utf-8")
                                  if "?" in path else b""),
                 "root_path": "", "server": ("127.0.0.1", 8000),
                 "client": ("127.0.0.1", 54321), "headers": raw, "state": {}}
        out: dict = {"status": 0, "headers": [], "body": b""}

        async def receive() -> dict:
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message: dict) -> None:
            if message["type"] == "http.response.start":
                out["status"] = message["status"]
                out["headers"] = list(message.get("headers") or [])
            elif message["type"] == "http.response.body":
                out["body"] += message.get("body", b"")

        driver = threading.Thread(
            target=lambda: asyncio.run(self.app(scope, receive, send)))
        driver.start()
        driver.join(timeout=60)
        assert not driver.is_alive(), "the ASGI call did not finish in 60s"
        head = {k.decode("latin-1").lower(): v.decode("latin-1", "replace")
                for k, v in out["headers"]}
        return int(out["status"]), out["body"].decode("utf-8", "replace"), head

    def get(self, path: str) -> tuple[int, str, dict[str, str]]:
        status, body, headers = self._call("GET", path)
        if status == 200 and not self.cookie:
            first = headers.get("set-cookie", "").split(";")[0]
            if "=" in first:
                self.cookie = first.strip()
        if status == 200 and not self.token:
            m = re.search(rf'name="{_CSRF_FIELD}" value="([^"]+)"', body)
            if m:
                self.token = m.group(1)
        return status, body, headers

    def post(self, path: str, data: dict | None = None) -> tuple[int, str, dict[str, str]]:
        d = dict(data or {})
        if self.token:
            d.setdefault(_CSRF_FIELD, self.token)
        return self._call("POST", path, data=d or None, headers={"Origin": "http://127.0.0.1:8000"})


def _recorded_settings(db_path) -> dict[str, str]:
    from inboxpilot.store import Store

    store = Store(pathlib.Path(db_path))
    return {k: (store.meta_get(k) or "") for k in
            ("imap_host", "imap_port", "imap_user", "imap_ssl", "imap_ca_bundle")}


def test_web_connect_verifies_tls_and_threads_the_env_ca_bundle(
        ca_signed_imap, selfsigned_imap, tls_material, tmp_path, monkeypatch):
    """The web path end to end: behind #149's CSRF gate, the /connect form
    (TLS on by default) connects to a TLS server whose certificate the
    configured CA bundle trusts and records the settings (``imap_ssl``=1,
    ``imap_ca_bundle``=the bundle); the SAME form naming a SELF-SIGNED server
    is refused visibly (the error state) with NOTHING recorded and no LOGIN
    reaching it. RED on the pre-fix tree: the self-signed server is ACCEPTED
    there, so the refusal assertion fails."""
    from inboxpilot.webapp import create_app

    db = tmp_path / "i151-web.sqlite"
    app = create_app(str(db), imap_configured=True)
    keyring_backend = _FileKeyring(tmp_path / "i151-keyring.json")
    keyring_backend.install()
    try:
        # the env CA bundle is READ by the web path (never written - I150 holds)
        monkeypatch.setenv("INBOXPILOT_IMAP_CA_BUNDLE", tls_material["ca_bundle"])
        sess = _RawSession(app)
        assert sess.get("/connect")[0] == 200 and sess.token, "the session and token mint"
        creds = _creds(ca_signed_imap)

        status, _, headers = sess.post("/connect", data={
            "host": "127.0.0.1", "port": str(ca_signed_imap.port), "user": creds["user"],
            "password": creds["password"], "folders": "INBOX", "ssl": "on"})
        assert status == 303 and headers.get("location") == "/connect?connect=ok", \
            "the CA-trusted TLS server connects through the web form"
        recorded = _recorded_settings(db)
        assert recorded["imap_ssl"] == "1" and recorded["imap_ca_bundle"] == tls_material["ca_bundle"]
        assert _logins(ca_signed_imap), "the verified login reached the CA-trusted server"

        before = _recorded_settings(db)
        status, _, headers = sess.post("/connect", data={
            "host": "127.0.0.1", "port": str(selfsigned_imap.port), "user": creds["user"],
            "password": creds["password"], "folders": "INBOX", "ssl": "on"})
        assert status == 303 and headers.get("location") == "/connect?connect=error", \
            "the self-signed TLS server must be refused visibly over the web connect"
        assert _logins(selfsigned_imap) == [], \
            "the LOGIN (the typed password) never reached the self-signed server"
        assert _recorded_settings(db) == before, "a refused connect records nothing"
    finally:
        keyring_backend.restore()
