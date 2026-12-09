"""I150 (issue #150, the local-web-security skill rule 5): no request value
reaches process-global config, and a stored password is never sent to a new
endpoint.

The 2026-12-08 review found POST /connect copying the submitted host/port/
user/SSL into ``os.environ`` before ``connect_mailbox(...)`` logged in with
the password. Two evils: a forged SAME-ORIGIN post (the #149 CSRF gate
refuses only the foreign request) could point the product at an attacker's
server and the stored mailbox password left for it there in clear text - and
the values STAYED in ``os.environ``, so every later sync read the attacker's
host too. The env write is also a correctness bug: concurrent requests race
through one process-global dict.

Every flow below runs the REAL app (``create_app`` over raw ASGI, so the test
process can assert ``os.environ`` - the full TrustedHost pin + CSRF session +
guard stack runs) against REAL local IMAP test servers (the fake-server
fixtures) with a REAL file-backed keyring backend installed over keyring's
own API: the CI host has no desktop keyring, the owner's machine does - that
is the shape in which the exfiltration completes. The capture server is the
attacker: a real socket on 127.0.0.1 recording every IMAP line it receives.

RED on the pre-fix tree (every failure behavioural):
  * a same-origin POST naming the capture server's port, with no password
    re-entry: today the capture server RECEIVES the LOGIN with the stored
    password (the receipt is in the assertion output) and the generic error
    state - not a visible re-entry refusal - is all the user sees;
  * the password typed into the form is IGNORED (the field does not exist):
    the stored env password is what leaves for the new server;
  * the same-settings reconnect still writes the env vars;
  * two parallel connects race through the one process-global dict.
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import re
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

from conftest import IMAP_CONTRACTS

pytestmark = pytest.mark.fast

_CSRF_FIELD = "csrf_token"
_BASE = "http://127.0.0.1:8000"
_STORED_PW = "synthetic-stored-password-7f3a"   # the victim's stored app password
_OLD_PW = "synthetic-old-password-4b2c"          # the previous mailbox's password


# ------------------------------------------------------------- a real keyring
def _file_keyring(path: pathlib.Path):
    """A real, file-backed keyring backend (the keyrings.alt FileKeyring
    pattern): the same set_password/get_password/delete_password API the OS
    keyring ships, over a JSON file - thread-safe, no secrets in git (a
    tmp_path). The product's credential store works through it unchanged;
    the CI host's own backend is the fail one, and the desktop shape is what
    the exfiltration completes in."""
    import keyring.backend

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

    return _Backend(path)


@pytest.fixture
def usable_keyring(tmp_path):
    """Install the real file-backed keyring backend for this process (and
    always restore the host's own backend after)."""
    import keyring
    import keyring.core

    before = keyring.get_keyring()
    keyring.core.set_keyring(_file_keyring(tmp_path / "test-keyring.json"))
    yield keyring.get_keyring()
    keyring.core.set_keyring(before)


# --------------------------------------------------- the app over raw ASGI
class _RawSession:
    """The browser's same-origin posture over raw ASGI: the session cookie set
    by the first GET plus the CSRF token rendered into the page's forms (the
    I149 _Session shape), driving the real app object in-process so the test
    can snapshot os.environ around a request."""

    def __init__(self, app) -> None:
        self.app, self.cookie, self.token = app, "", ""

    def _call(self, method: str, path: str, data: dict | None = None,
              headers: dict | None = None) -> tuple[int, str, dict[str, str]]:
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

        # drive from a dedicated thread: an ambient event loop left running in
        # the main thread by an earlier suite member would refuse asyncio.run
        # (and the app's sync endpoints run in a threadpool either way)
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
        return self._call("POST", path, data=d or None, headers={"Origin": _BASE})


def _make_app(db_path):
    from inboxpilot.webapp import create_app

    return create_app(db_path, imap_configured=True)


def _seed_connected(db_path, host: str, port, user: str) -> None:
    """The store's recorded connect state (the product's own persisted
    non-secret settings) for an already-connected mailbox."""
    from inboxpilot.store import Store

    store = Store(pathlib.Path(db_path))
    store.init_schema()
    store.meta_set("imap_host", host)
    store.meta_set("imap_port", str(port))
    store.meta_set("imap_user", user)
    store.meta_set("imap_ssl", "0")


def _stored_settings(db_path) -> dict[str, str]:
    from inboxpilot.store import Store

    store = Store(pathlib.Path(db_path))
    return {k: (store.meta_get(k) or "") for k in
            ("imap_host", "imap_port", "imap_user", "imap_ssl", "sync_folders")}


def _env_snapshot() -> dict[str, str]:
    import os

    return {k: v for k, v in os.environ.items() if k.startswith("INBOXPILOT_")}


def _assert_env_unchanged(before: dict[str, str], label: str) -> None:
    after = _env_snapshot()
    assert after == before, (
        f"{label}: a /connect request changed the process environment "
        f"(before: {before}, after: {after}) - request values must never "
        "reach os.environ")


def _logins(server) -> list[str]:
    return [raw for raw in server.raw_commands if " LOGIN " in f" {raw} "]


def _contract_creds() -> dict[str, str]:
    spec = json.loads((pathlib.Path(IMAP_CONTRACTS) / "server_responses.json")
                      .read_text(encoding="utf-8"))
    return dict(spec["credentials"])


def _second_server(fake_imap):
    return fake_imap.__class__(pathlib.Path(IMAP_CONTRACTS)).start()


def _keyring_password(user: str) -> str | None:
    import keyring

    from inboxpilot.credentials import KEYRING_SERVICE

    return keyring.get_password(KEYRING_SERVICE, user)


# ------------------------------------------------------------- the attacks
def test_a_same_origin_connect_to_a_capture_server_is_refused_and_the_password_never_leaves(
        fake_imap, tmp_path, monkeypatch, usable_keyring):
    """THE exfiltration proof (the RED receipt). A mailbox is connected (the
    store's recorded settings point at the live fake server) and the app
    password is stored (the env home, the documented test/CI path). A
    same-origin POST - the #149 gate's own token, an attacker's page riding
    the user's session - retargets /connect at a capture server on another
    local port, SSL off, no password re-entry.

    The fixed contract: the request is REFUSED VISIBLY (the re-entry state),
    the capture server receives NOTHING (not one IMAP line, above all no
    LOGIN carrying the stored password), nothing is persisted and no
    credential is touched - a stored password may never travel to an endpoint
    it was not stored for."""
    creds = _contract_creds()
    capture = _second_server(fake_imap)
    try:
        db = tmp_path / "exfil.sqlite"
        _seed_connected(db, "127.0.0.1", fake_imap.port, creds["user"])
        monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", _STORED_PW)
        sess = _RawSession(_make_app(db))
        sess.get("/")
        assert sess.cookie and sess.token, "the session cookie and token are minted"
        env = _env_snapshot()
        status, _, headers = sess.post("/connect", data={
            "host": "127.0.0.1", "port": str(capture.port), "user": creds["user"]})
        assert capture.raw_commands == [], (
            "the capture server received the IMAP LOGIN - the stored password "
            f"was exfiltrated to {capture.port}: {capture.raw_commands!r}")
        _assert_env_unchanged(env, "the refused connect")
        assert status == 303, f"the refused request redirects (got {status})"
        assert headers.get("location") == "/connect?connect=reentry", \
            ("the changed endpoint without password re-entry is refused visibly "
             f"(got {headers.get('location')!r})")
        assert _logins(fake_imap) == [], "the live mailbox was not touched either"
        assert _stored_settings(db) == {
            "imap_host": "127.0.0.1", "imap_port": str(fake_imap.port),
            "imap_user": creds["user"], "imap_ssl": "0", "sync_folders": ""}, \
            "the recorded settings still name the user's own mailbox"
        assert _keyring_password(creds["user"]) is None, \
            "no credential was stored for the refused connect"
        # the refusal is visible on the connect screen, and the form the user
        # re-enters the password into is right there
        status, body, _ = sess.get("/connect?connect=reentry")
        assert status == 200
        assert 'id="connect-reentry"' in body, "the re-entry state renders its panel"
        assert "Enter the app password again" in body
        assert re.search(r'<input[^>]*name="password"', body), \
            "the form carries the password field to re-enter"
    finally:
        capture.stop()


def test_a_changed_server_with_the_password_in_the_form_connects_with_that_password(
        fake_imap, tmp_path, monkeypatch, usable_keyring):
    """The design's allowed flow: the user deliberately changes the server and
    types the app password for IT in the same form. THAT password - never the
    stored one - is what travels to the new endpoint; the new settings and
    the password land in the store/keyring, and no process-global state
    moves."""
    creds = _contract_creds()
    new_server = _second_server(fake_imap)
    try:
        db = tmp_path / "changed.sqlite"
        _seed_connected(db, "127.0.0.1", fake_imap.port, creds["user"])
        monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", _OLD_PW)
        sess = _RawSession(_make_app(db))
        sess.get("/")
        env = _env_snapshot()
        status, _, headers = sess.post("/connect", data={
            "host": "127.0.0.1", "port": str(new_server.port), "user": creds["user"],
            "password": creds["password"], "folders": "INBOX"})
        logins = _logins(new_server)
        assert logins and creds["password"] in logins[0], (
            "the new server must receive the LOGIN with the password TYPED FOR "
            f"IT in the form (the stored one must never leave): received {logins!r}")
        blob = str(new_server.raw_commands)
        assert _STORED_PW not in blob and _OLD_PW not in blob, \
            "neither the current nor the previous stored password left the machine"
        _assert_env_unchanged(env, "the allowed connect")
        assert status == 303 and headers.get("location") == "/connect?connect=ok", \
            ("the changed server with the typed password connects "
             f"(got {headers.get('location')!r})")
        assert _logins(fake_imap) == [], "the old mailbox was not touched"
        assert _stored_settings(db) == {
            "imap_host": "127.0.0.1", "imap_port": str(new_server.port),
            "imap_user": creds["user"], "imap_ssl": "0",
            "sync_folders": "INBOX"}, "the new settings are the recorded ones"
        assert _keyring_password(creds["user"]) == creds["password"], \
            "the typed password is what the keyring now holds for the new mailbox"
    finally:
        new_server.stop()


def test_the_stored_settings_path_connects_without_reentry(
        fake_imap, tmp_path, monkeypatch, usable_keyring):
    """The unchanged endpoint needs no re-entry: the same host/port/user POST
    connects through the STORED password sources (the keyring, then the
    documented env home) - the S3 connect contract - and still writes nothing
    to os.environ."""
    creds = _contract_creds()
    db = tmp_path / "same.sqlite"
    _seed_connected(db, "127.0.0.1", fake_imap.port, creds["user"])
    monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", creds["password"])
    sess = _RawSession(_make_app(db))
    sess.get("/")
    env = _env_snapshot()
    status, _, headers = sess.post("/connect", data={
        "host": "127.0.0.1", "port": str(fake_imap.port), "user": creds["user"]})
    _assert_env_unchanged(env, "the same-settings connect")
    assert status == 303 and headers.get("location") == "/connect?connect=ok", \
        ("the stored-settings path connects without re-entry "
         f"(got {headers.get('location')!r})")
    logins = _logins(fake_imap)
    assert logins and creds["password"] in logins[0], \
        f"the live mailbox saw the LOGIN through the stored password: {logins!r}"
    assert _stored_settings(db)["imap_port"] == str(fake_imap.port), \
        "the recorded settings are unchanged by the reconnect"


def test_os_environ_is_unchanged_across_every_connect_flow(
        fake_imap, tmp_path, monkeypatch, usable_keyring):
    """The acceptance's env assertion across the flows: refused (changed
    endpoint, no re-entry), allowed (changed endpoint, typed password),
    unreachable (a dead local port), and the stored-settings reconnect - the
    process environment is identical after each, whatever the outcome."""
    creds = _contract_creds()
    other = _second_server(fake_imap)
    with _free_port() as dead_port:
        try:
            db = tmp_path / "flows.sqlite"
            _seed_connected(db, "127.0.0.1", fake_imap.port, creds["user"])
            monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", creds["password"])
            sess = _RawSession(_make_app(db))
            sess.get("/")
            # the last flow re-connects whatever endpoint is recorded by then
            flows = [
                ("refused", {"host": "127.0.0.1", "port": str(other.port),
                             "user": creds["user"]}, "/connect?connect=reentry"),
                ("allowed", {"host": "127.0.0.1", "port": str(other.port),
                             "user": creds["user"],
                             "password": creds["password"]}, "/connect?connect=ok"),
                ("unreachable", {"host": "127.0.0.1", "port": str(dead_port),
                                 "user": creds["user"], "password": creds["password"],
                                 "ssl": "on"}, "/connect?connect=error"),
                ("stored-settings", {"host": "127.0.0.1", "port": str(other.port),
                                     "user": creds["user"]}, "/connect?connect=ok"),
            ]
            for label, data, expect in flows:
                env = _env_snapshot()
                status, _, headers = sess.post("/connect", data=data)
                _assert_env_unchanged(env, f"the {label} flow")
                assert status == 303, f"the {label} flow redirects (got {status})"
                assert headers.get("location") == expect, \
                    (f"the {label} flow lands on {expect} "
                     f"(got {headers.get('location')!r})")
        finally:
            other.stop()


def test_concurrent_connects_never_mix_the_stored_settings(
        fake_imap, tmp_path, monkeypatch, usable_keyring):
    """The correctness bug the env write also was: two parallel /connect posts
    to different endpoints must not cross-contaminate - each settings set
    travels with its own request, the store row is written in ONE
    transaction, and the final recorded settings are exactly one of the two
    posted sets, never a mix."""
    creds = _contract_creds()
    second = _second_server(fake_imap)
    try:
        db = tmp_path / "concurrent.sqlite"
        monkeypatch.setenv("INBOXPILOT_IMAP_PASSWORD", creds["password"])
        app = _make_app(db)
        sets = {
            "a": {"host": "127.0.0.1", "port": str(fake_imap.port),
                  "user": creds["user"], "password": creds["password"],
                  "folders": "INBOX"},
            "b": {"host": "localhost", "port": str(second.port),
                  "user": creds["user"], "password": creds["password"],
                  "folders": "Archive"},
        }
        results: dict[str, int] = {}

        def _post(tag: str, data: dict) -> None:
            sess = _RawSession(app)
            sess.get("/")
            status, _, _ = sess.post("/connect", data=data)
            results[tag] = status

        env = _env_snapshot()
        threads = [threading.Thread(target=_post, args=(t, d))
                   for t, d in sets.items()]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        assert set(results) == {"a", "b"}, \
            f"both connects must complete to prove the no-mix contract: {results}"
        _assert_env_unchanged(env, "the concurrent connects")
        for tag, status in results.items():
            assert status == 303, f"the {tag} connect completed (got {status})"
        final = _stored_settings(db)
        assert final["imap_user"] == creds["user"]
        coherent = {"a": (final["imap_host"] == "127.0.0.1"
                          and final["imap_port"] == str(fake_imap.port)
                          and final["sync_folders"] == "INBOX"),
                    "b": (final["imap_host"] == "localhost"
                          and final["imap_port"] == str(second.port)
                          and final["sync_folders"] == "Archive")}
        assert coherent["a"] or coherent["b"], (
            "the recorded settings must be exactly one of the two posted sets, "
            f"never a mix: {final}")
        assert final["imap_ssl"] == "0"
    finally:
        second.stop()


def test_the_refusal_is_visible_on_the_real_served_connect_screen(
        fake_imap, tmp_path):
    """The same refusal over the real served app (the I149 subprocess
    pattern): the changed endpoint without password re-entry lands on the
    re-entry state - visible on the served screen - and the IMAP server
    receives not one line."""
    from test_web_security import _Session, _start_ui

    class _NoFollow(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
            raise urllib.error.HTTPError(newurl, code, msg, headers, fp)

    def _post_nofollow(url, data, headers):
        body = urllib.parse.urlencode(data).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST")
        for k, v in headers.items():
            req.add_header(k, v)
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        opener = urllib.request.build_opener(_NoFollow)
        try:
            with opener.open(req, timeout=60) as r:
                return r.status, {k.lower(): v for k, v in r.headers.items()}
        except urllib.error.HTTPError as e:
            return e.code, {k.lower(): v for k, v in e.headers.items()}

    creds = _contract_creds()
    db = tmp_path / "served-refusal.sqlite"
    _seed_connected(db, "127.0.0.1", fake_imap.port, creds["user"])
    server = _start_ui(fake_imap, db)
    try:
        sess = _Session(server.base)
        sess.get("/")
        assert sess.cookie and sess.token, "the served app mints the session"
        status, headers = _post_nofollow(server.base + "/connect", {
            "host": "127.0.0.1", "port": str(fake_imap.port + 1),
            "user": creds["user"], _CSRF_FIELD: sess.token},
            {"Origin": server.base, "Cookie": sess.cookie})
        assert status == 303, f"the served refusal redirects (got {status})"
        assert headers.get("location") == "/connect?connect=reentry", \
            (f"the changed endpoint is refused visibly on the served app "
             f"(got {headers.get('location')!r})")
        status, body, _ = sess.get("/connect?connect=reentry")
        assert status == 200 and 'id="connect-reentry"' in body, \
            "the re-entry panel renders on the served screen"
        assert "Enter the app password again" in body
        assert fake_imap.raw_commands == [], "no IMAP server was contacted"
    finally:
        server.stop()


# --------------------------------------------------------------- utilities
class _free_port:
    """A context manager yielding a local port that is (very probably) dead:
    bound, closed, left unassigned - the unreachable-server target."""

    def __enter__(self) -> int:
        import socket

        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        return self.port

    def __exit__(self, *exc: object) -> None:
        return None
