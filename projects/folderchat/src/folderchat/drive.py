"""Google Drive sources (S2, issue #95): synced folder by default, direct
connection optional, respect sharing.

Two ways in, both READ-ONLY (BUILD_PLAN D3):

(a) Synced Drive folder (default, zero setup) — Google's own "Drive for
    desktop" app mirrors My Drive and Shared drives into a normal folder.
    We auto-detect it at its default location and index it like any local
    folder: no OAuth, no client config. Google Docs/Sheets/Slides appear there
    only as `.gdoc`/`.gsheet`/`.gslides` shortcut placeholders, so they are
    LISTED with the reason "Google-native file: connect Drive directly to
    index its text" and never indexed empty. Shortcut contents are untrusted:
    only the document id is read (to build the Drive link); any account email
    in them is ignored and never stored.

(b) Direct Drive connection (optional) — the OAuth "installed app" flow with
    the read-only `drive.readonly` scope, for Google-native file text, files
    shared with me, and machines without Drive for desktop. It needs the
    owner's OAuth client config (`FOLDERCHAT_GOOGLE_CLIENT_SECRETS`); without
    it the option is hidden in the UI and refused on the command line. Tokens
    live in the OS keyring — never on disk. Incremental sync runs through the
    Drive Changes API.

If both are configured for the same files the direct connection wins and the
synced copies are not indexed twice. The app NEVER writes to Drive: every
Drive request is a GET; the only POST goes to the OAuth token endpoint (A15).

No credentials, accounts or recorded responses are committed: the contract
tests run this adapter against `fixtures/drive_contracts` through a local fake
server (`tests/fake_drive.py`). The live sign-in (A11) is owner-gated.
"""
from __future__ import annotations

import datetime
import http.client
import json
import os
import pathlib
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

SCOPES: tuple[str, ...] = ("https://www.googleapis.com/auth/drive.readonly",)
SHORTCUT_EXTS = frozenset({".gdoc", ".gsheet", ".gslides"})
GOOGLE_NATIVE_REASON = "Google-native file: connect Drive directly to index its text"
SYNCED_DISPLAY = "Google Drive (synced folder)"
DIRECT_DISPLAY = "Google Drive (connected directly)"
DEFAULT_BASE_URL = "https://www.googleapis.com"
DEDUP_REASON = ("already indexed through the direct Drive connection — "
                "the direct connection wins (D3)")
SECRETS_ENV = "FOLDERCHAT_GOOGLE_CLIENT_SECRETS"
_ACCOUNTS_META = "drive_accounts"


class DriveError(Exception):
    """A Drive request failed after bounded retries — sync fails closed with this."""


class DriveUnavailable(Exception):
    """The direct connection is refused (no client config, no keyring, …)."""


class AddError(Exception):
    """Adding this Drive folder is refused (missing path, already added)."""


# --------------------------------------------------------------------------- shortcuts

@dataclass(frozen=True)
class ShortcutInfo:
    doc_id: str
    drive_link: str


def drive_link_for_id(doc_id: str) -> str:
    return f"https://drive.google.com/file/d/{doc_id}/view"


def parse_shortcut(path: pathlib.Path) -> ShortcutInfo | None:
    """Parse a Google-native shortcut placeholder (.gdoc/.gsheet/.gslides) in
    Google's documented format. UNTRUSTED content: only the document id (or a
    URL) may be read, to build the Drive link; every other field — including
    any account email — is ignored and never stored."""
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
        if not raw.strip():
            return None
        data = json.loads(raw)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    doc_id = data.get("doc_id") or data.get("resource_id") or data.get("url")
    if not isinstance(doc_id, str) or not doc_id:
        return None
    for prefix in ("google:doc:", "google:sheet:", "google:slide:", "google:"):
        if doc_id.startswith(prefix):
            doc_id = doc_id[len(prefix):]
            break
    if "/" in doc_id:  # a URL was stored: keep only the id inside it
        parts = [p for p in doc_id.split("/") if p]
        if len(parts) < 2:
            return None
        doc_id = parts[-1]
    if not doc_id.strip():
        return None
    return ShortcutInfo(doc_id=doc_id.strip(), drive_link=drive_link_for_id(doc_id.strip()))


def shortcut_reason(path: pathlib.Path) -> tuple[str, ShortcutInfo | None]:
    """(reason, info) for a shortcut file: the Google-native notice with the
    Drive link when it parses, or the specific malformed/empty reason."""
    if path.stat().st_size == 0:
        return "empty Google-native shortcut file (zero bytes)", None
    info = parse_shortcut(path)
    if info is None:
        return "malformed Google-native shortcut file (no document id)", None
    return f"{GOOGLE_NATIVE_REASON} — {info.drive_link}", info


# --------------------------------------------------------------------------- locations

def drive_location(relpath: str) -> str:
    """The readable Drive location for a file inside a synced mirror (D4):
    'Google Drive › My Drive › Policies › travel.pdf'. Shared drives may sit
    at the mirror root or under My Drive — both render identically."""
    parts = [p for p in relpath.split("/") if p]
    if parts and parts[0] == "My Drive" and len(parts) > 1 and parts[1] == "Shared drives":
        parts = parts[1:]
    return " › ".join(["Google Drive"] + parts)


# --------------------------------------------------------------------------- detection

def is_drive_for_desktop_root(p: pathlib.Path) -> bool:
    try:
        return (p / "My Drive").is_dir()
    except OSError:
        return False


def windows_drive_roots(roots: list[pathlib.Path]) -> list[pathlib.Path]:
    """The Windows Drive for desktop drive letters among candidate roots: a
    Drive for desktop drive contains 'My Drive' at its root."""
    return [r for r in roots if is_drive_for_desktop_root(r)]


def detect_synced_drive_folders(home: pathlib.Path | None = None) -> list[pathlib.Path]:
    """The default Drive for desktop locations (macOS CloudStorage pattern;
    Windows drive letters). Offers NOTHING when absent (A25)."""
    base = pathlib.Path(home) if home is not None else pathlib.Path.home()
    found: list[pathlib.Path] = []
    mac = base / "Library" / "CloudStorage"
    if mac.is_dir():
        for p in sorted(mac.glob("GoogleDrive-*")):
            if p.is_dir() and is_drive_for_desktop_root(p):
                found.append(p)
    if os.name == "nt":
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            root = pathlib.Path(f"{letter}:/")
            if root.is_dir() and is_drive_for_desktop_root(root):
                found.append(root)
    return found


# --------------------------------------------------------------------------- tokens

class TokenStore:
    """The Drive token lives in the OS keyring (D3), never on disk. With no
    usable keyring backend every operation fails closed (DriveUnavailable) —
    a token is never written anywhere else."""

    SERVICE = "folderchat"

    def __init__(self, account: str) -> None:
        self.account = account
        self.entry = f"drive-token-{account}"

    def _keyring(self) -> Any:
        import keyring

        return keyring

    def store(self, access_token: str, refresh_token: str) -> None:
        payload = json.dumps({"access_token": access_token, "refresh_token": refresh_token})
        try:
            self._keyring().set_password(self.SERVICE, self.entry, payload)
        except Exception as e:  # noqa: BLE001 — NoKeyringError and friends all fail closed
            raise DriveUnavailable(
                f"no usable OS keyring backend is available ({type(e).__name__}), so the Google "
                "Drive token cannot be stored safely — refusing to connect directly. The synced "
                "Drive folder needs no sign-in.") from e

    def get(self) -> dict[str, str] | None:
        try:
            raw = self._keyring().get_password(self.SERVICE, self.entry)
        except Exception:  # noqa: BLE001 — no backend: no token (fail closed)
            return None
        if raw is None:
            return None
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and "access_token" in data:
                return data
        except ValueError:
            pass
        return None

    def update_access(self, access_token: str) -> None:
        got = self.get() or {}
        self.store(access_token, got.get("refresh_token", ""))

    def delete(self) -> None:
        try:
            self._keyring().delete_password(self.SERVICE, self.entry)
        except Exception:  # noqa: BLE001 — already gone / no backend: nothing left behind
            pass


# --------------------------------------------------------------------------- client

@dataclass(frozen=True)
class DriveFileMeta:
    id: str | None = None
    location: str | None = None
    link: str | None = None
    shared: int | None = None
    can_download: int | None = None
    owner: str | None = None


EXPORT_MIME = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
}


class DriveClient:
    """The direct-connection Drive API client. Every Drive request is a GET;
    the only POST is the OAuth token exchange (A15) — audited by tests and by
    the static audit in the test suite."""

    def __init__(self, token_store: TokenStore, account: str, *,
                 base_url: str = DEFAULT_BASE_URL,
                 sleeper: Callable[[float], None] = time.sleep,
                 max_retries: int = 4,
                 client_id: str = "",
                 client_secret: str = "",
                 token_uri: str = "https://oauth2.googleapis.com/token") -> None:
        self.token_store = token_store
        self.account = account
        self.base_url = base_url.rstrip("/")
        self._sleep = sleeper
        self.max_retries = max_retries
        self.client_id = client_id
        self.client_secret = client_secret
        self.token_uri = token_uri

    # -- transport ------------------------------------------------------
    def _request(self, method: str, path: str, params: dict[str, str] | None = None,
                 data: bytes | None = None, auth: bool = True) -> tuple[int, Any, bytes]:
        """The ONE audited request helper. GET for Drive reads, POST only for
        the OAuth token exchange. Bounded backoff on 403/429 (honouring
        Retry-After), one refresh + retry on 401, DriveError otherwise."""
        url = path if path.startswith("http") else self.base_url + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        refreshed = False
        attempt = 0
        while True:
            headers = {"User-Agent": "folderchat/0.1 (read-only Drive sync)"}
            if data is not None:
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            if auth:
                token = self.token_store.get()
                if token is None:
                    raise DriveUnavailable(
                        f"no Google Drive token for {self.account} — run "
                        "`folderchat drive connect` (the synced folder needs no sign-in)")
                headers["Authorization"] = f"Bearer {token['access_token']}"
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    return resp.status, dict(resp.headers), resp.read()
            except urllib.error.HTTPError as e:
                body = b""
                try:
                    body = e.read()
                except Exception:  # noqa: BLE001
                    pass
                status = e.code
                if status == 401 and auth and not refreshed:
                    refreshed = True
                    self._refresh()
                    continue
                if status in (403, 429) and attempt < self.max_retries:
                    retry_after = _retry_after_seconds(e.headers or {})
                    backoff = 2.0 ** attempt
                    self._sleep(max(retry_after, backoff))
                    attempt += 1
                    continue
                raise DriveError(f"Drive request failed: {method} {path} -> {status} "
                                 f"{body[:200]!r} (after {attempt} backoff retries)") from e
            except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                if attempt < self.max_retries:
                    self._sleep(2.0 ** attempt)
                    attempt += 1
                    continue
                raise DriveError(f"Drive request failed: {method} {path}: {type(e).__name__}: {e}") from e

    def _refresh(self) -> None:
        token = self.token_store.get()
        refresh_token = (token or {}).get("refresh_token", "")
        form = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }).encode()
        _, _, body = self._request("POST", self.token_uri, data=form, auth=False)
        data = json.loads(body)
        access = data.get("access_token")
        if not access:
            raise DriveError(f"token refresh returned no access_token: {data!r}")
        self.token_store.update_access(str(access))

    # -- API surface ------------------------------------------------------
    def list_files(self, query: str | None = None) -> list[dict[str, Any]]:
        """files.list with pagination: every file exactly once."""
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        page_token = ""
        while True:
            params: dict[str, str] = {"pageSize": "100"}
            if page_token:
                params["pageToken"] = page_token
            if query:
                params["q"] = query
            params["fields"] = ("nextPageToken,files(id,name,mimeType,webViewLink,shared,"
                               "owners(emailAddress,displayName,me),capabilities(canDownload),"
                               "size,modifiedTime)")
            _, _, body = self._request("GET", "/drive/v3/files", params)
            page = json.loads(body)
            for f in page.get("files", []):
                if f.get("id") not in seen:
                    seen.add(str(f.get("id")))
                    out.append(f)
            page_token = str(page.get("nextPageToken") or "")
            if not page_token:
                return out

    def export(self, meta: dict[str, Any]) -> str:
        mime = EXPORT_MIME.get(str(meta.get("mimeType")), "text/plain")
        _, _, body = self._request(
            "GET", f"/drive/v3/files/{meta['id']}/export", {"mimeType": mime})
        return body.decode("utf-8", errors="replace")

    def download(self, meta: dict[str, Any]) -> bytes:
        _, _, body = self._request("GET", f"/drive/v3/files/{meta['id']}",
                                   {"alt": "media"})
        return body

    def list_permissions(self, file_id: str) -> list[dict[str, Any]]:
        _, _, body = self._request("GET", f"/drive/v3/files/{file_id}/permissions",
                                   {"fields": "permissions(id,type,role,emailAddress,deleted)"})
        return list(json.loads(body).get("permissions", []))

    def start_page_token(self) -> str:
        _, _, body = self._request("GET", "/drive/v3/changes/startPageToken")
        return str(json.loads(body)["startPageToken"])

    def list_changes(self, page_token: str) -> tuple[list[dict[str, Any]], str]:
        """changes.list with pagination; returns (changes, newStartPageToken)."""
        changes: list[dict[str, Any]] = []
        new_start = ""
        token = page_token
        while True:
            _, _, body = self._request("GET", "/drive/v3/changes",
                                       {"pageToken": token, "pageSize": "100",
                                        "includeRemoved": "true",
                                        "fields": ("newStartPageToken,nextPageToken,"
                                                   "changes(fileId,removed,time,file("
                                                   "id,name,mimeType,webViewLink,shared,"
                                                   "owners(emailAddress,displayName,me),"
                                                   "capabilities(canDownload),size,"
                                                   "modifiedTime))")})
            page = json.loads(body)
            changes.extend(page.get("changes", []))
            new_start = str(page.get("newStartPageToken") or new_start)
            token = str(page.get("nextPageToken") or "")
            if not token:
                return changes, new_start

    def about_user(self) -> str:
        """The signed-in user's email (drive.about.get, read-only)."""
        _, _, body = self._request("GET", "/drive/v3/about", {"fields": "user(emailAddress)"})
        return str(json.loads(body)["user"]["emailAddress"])


def _retry_after_seconds(headers: Any) -> float:
    raw = None
    getter = getattr(headers, "get", None)
    if callable(getter):
        raw = getter("Retry-After") or getter("retry-after")
    if raw is None:
        return 0.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


# --------------------------------------------------------------------------- OAuth

def load_client_secrets() -> dict[str, Any] | None:
    """The owner's OAuth 'Desktop app' client config (env var, D3(b)). None
    when unset — the direct option is hidden/refused then (A25)."""
    path = os.environ.get(SECRETS_ENV)
    if not path:
        return None
    p = pathlib.Path(path)
    if not p.is_file():
        raise DriveUnavailable(f"{SECRETS_ENV} points to a missing file: {path}")
    data: dict[str, Any] = dict(json.loads(p.read_text(encoding="utf-8")))
    if "installed" not in data and "web" not in data:
        raise DriveUnavailable(f"OAuth client config at {path} has no 'installed'/'web' section")
    return data


def _installed_section(secrets: dict[str, Any]) -> dict[str, Any]:
    section = secrets.get("installed") or secrets.get("web")
    if not isinstance(section, dict):
        raise DriveUnavailable("OAuth client config has no 'installed'/'web' section")
    return dict(section)


def build_auth_url(secrets: dict[str, Any], redirect_uri: str, state: str) -> str:
    installed = _installed_section(secrets)
    params = {
        "response_type": "code",
        "client_id": str(installed["client_id"]),
        "redirect_uri": redirect_uri,
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{installed['auth_uri']}?{urllib.parse.urlencode(params)}"


def exchange_code(secrets: dict[str, Any], code: str, redirect_uri: str) -> dict[str, Any]:
    installed = _installed_section(secrets)
    form = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "client_id": str(installed["client_id"]),
        "client_secret": str(installed.get("client_secret", "")),
        "redirect_uri": redirect_uri,
    }).encode()
    _, _, body = _token_request(str(installed["token_uri"]), form)
    return dict(json.loads(body))


def _token_request(token_uri: str, form: bytes) -> tuple[int, Any, bytes]:
    req = urllib.request.Request(token_uri, data=form,
                                 headers={"Content-Type": "application/x-www-form-urlencoded"},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        raise DriveError(f"OAuth token exchange failed: {e.code} {e.read()[:200]!r}") from e
    except (urllib.error.URLError, OSError) as e:
        raise DriveError(f"OAuth token exchange failed: {type(e).__name__}: {e}") from e


def run_connect_flow(secrets_path: str | None, open_browser: bool = True) -> str:
    """The live direct-connection sign-in (A11; owner-gated). Starts a local
    redirect listener, prints the read-only consent URL, exchanges the code
    and stores the token in the OS keyring. Returns the account email."""
    if secrets_path is None and not os.environ.get(SECRETS_ENV):
        raise DriveUnavailable(
            f"drive connect: no OAuth client config — set {SECRETS_ENV} to the Google "
            "'Desktop app' client config path from the owner. The synced Drive folder "
            "(folderchat drive add) needs no sign-in.")
    try:
        secrets = load_client_secrets()
    except DriveUnavailable:
        raise
    if secrets is None:
        raise DriveUnavailable(
            f"drive connect: no OAuth client config — set {SECRETS_ENV} to the Google "
            "'Desktop app' client config path from the owner. The synced Drive folder "
            "(folderchat drive add) needs no sign-in.")
    port = _free_port()
    redirect_uri = f"http://localhost:{port}"
    state = os.urandom(16).hex()
    url = build_auth_url(secrets, redirect_uri, state)
    code_box: dict[str, str] = {}
    listener = _RedirectListener(port, state, code_box)
    listener.start()
    try:
        print("Open this URL to sign in to Google (read-only Drive access):")
        print(url)
        if open_browser:
            try:
                import webbrowser

                webbrowser.open(url)
            except Exception:  # noqa: BLE001 — headless hosts just use the printed URL
                pass
        deadline = time.monotonic() + 600
        while not code_box.get("code") and time.monotonic() < deadline:
            time.sleep(0.5)
        code = code_box.get("code")
        if not code:
            raise DriveUnavailable(
                "sign-in timed out (10 minutes) — the direct connection was not completed")
        token = exchange_code(secrets, code, redirect_uri)
        pending = TokenStore("pending-connect")
        pending.store(str(token["access_token"]), str(token.get("refresh_token", "")))
        client = DriveClient(pending, "pending-connect",
                             client_id=str(secrets["installed"]["client_id"]),
                             client_secret=str(secrets["installed"].get("client_secret", "")))
        account = client.about_user()
        store = TokenStore(account)
        store.store(str(token["access_token"]), str(token.get("refresh_token", "")))
        pending.delete()
        return account
    finally:
        listener.stop()


class _RedirectListener:
    """The OAuth loopback redirect listener (one request, then it stops)."""

    def __init__(self, port: int, state: str, box: dict[str, str]) -> None:
        self.port = port
        self.state = state
        self.box = box
        outer = self

        import http.server

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:  # noqa: ANN002, N802
                pass

            def do_GET(self) -> None:  # noqa: N802
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                if q.get("state", [""])[0] != outer.state:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b"folderchat: state mismatch - sign-in refused.")
                    return
                outer.box["code"] = q.get("code", [""])[0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"<html><body><p>folderchat: Google sign-in complete. "
                                 b"You can close this tab.</p></body></html>")

        self._handler = H
        self._server: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        import http.server

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), self._handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = int(s.getsockname()[1])
    s.close()
    return port


# --------------------------------------------------------------------------- account registry

def _accounts(conn: Any) -> list[str]:
    from folderchat import db

    raw = db.get_meta(conn, _ACCOUNTS_META)
    accounts: list[str] = []
    if raw:
        try:
            accounts = [a for a in json.loads(raw) if isinstance(a, str)]
        except ValueError:
            accounts = []
    for row in conn.execute("SELECT path FROM sources WHERE kind='drive_direct'").fetchall():
        accounts.append(str(row[0]).removeprefix("drive://"))
    return list(dict.fromkeys(accounts))


def register_account(conn: Any, account: str) -> None:
    from folderchat import db

    accounts = _accounts(conn)
    if account not in accounts:
        accounts.append(account)
        db.set_meta(conn, _ACCOUNTS_META, accounts)
        conn.commit()


def unregister_account(conn: Any, account: str) -> None:
    from folderchat import db

    accounts = [a for a in _accounts(conn) if a != account]
    db.set_meta(conn, _ACCOUNTS_META, accounts)
    conn.commit()


def purge_all_tokens(data_dir: Any = None) -> None:
    """A23/reset: delete every stored Google Drive token (OS keyring entries
    included) — every account ever registered, plus every direct source."""
    from folderchat import db
    from folderchat.config import data_dir as default_data_dir

    d = pathlib.Path(data_dir) if data_dir is not None else default_data_dir()
    db_file = d / "index.db"
    accounts: list[str] = []
    if db_file.is_file():
        conn = db.open_db(d)
        try:
            accounts = _accounts(conn)
        finally:
            conn.close()
    for account in accounts:
        TokenStore(account).delete()


# --------------------------------------------------------------------------- sync

@dataclass
class SyncReport:
    indexed: int = 0
    reindexed: int = 0
    moved: int = 0
    purged: int = 0
    unchanged: int = 0
    listed: int = 0
    skipped: list[tuple[str, str]] = field(default_factory=list)
    source_id: int = 0
    source_path: str = ""

    def counts_line(self) -> str:
        return (f"added {self.indexed}, updated {self.reindexed}, moved {self.moved}, "
                f"purged {self.purged}, unchanged {self.unchanged}")

    def summary(self) -> str:
        lines = [f"synced: {self.counts_line()}"]
        for rel, reason in self.skipped:
            lines.append(f"  {rel} — {reason}")
        return "\n".join(lines)


def _walk(root: pathlib.Path) -> list[str]:
    return sorted(
        p.relative_to(root).as_posix() for p in root.rglob("*")
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(root).parts))


def _now() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def _touch_source(conn: Any, source_id: int, file_count: int, listed_count: int,
                  chunk_count: int) -> None:
    conn.execute("UPDATE sources SET file_count=?, skipped_count=?, chunk_count=?, synced_at=? "
                 "WHERE id=?", (file_count, listed_count, chunk_count, _now(), source_id))
    conn.commit()


def _counts(conn: Any, source_id: int) -> tuple[int, int, int]:
    row = conn.execute(
        "SELECT (SELECT COUNT(*) FROM files WHERE source_id=? AND status='indexed'), "
        "(SELECT COUNT(*) FROM files WHERE source_id=? AND status='listed'), "
        "(SELECT COUNT(*) FROM chunks c JOIN files f ON c.file_id=f.id WHERE f.source_id=?)",
        (source_id, source_id, source_id)).fetchone()
    return int(row[0]), int(row[1]), int(row[2])


def _direct_dups(conn: Any) -> set[tuple[str, int]]:
    """(basename, size) of every file already indexed through a direct Drive
    connection — the direct connection wins (D3), the synced copy is listed
    with a reason instead of being indexed twice."""
    rows = conn.execute(
        "SELECT f.relpath, f.size_bytes FROM files f JOIN sources s ON f.source_id=s.id "
        "WHERE s.kind='drive_direct' AND f.status='indexed'").fetchall()
    return {(str(r[0]).rsplit("/", 1)[-1], int(r[1])) for r in rows}


def _load_embedder(embedder: Any) -> Any:
    if embedder is not None:
        return embedder
    from folderchat.embedder import load_embedder

    return load_embedder()


def _place_synced_file(conn: Any, embedder_in: Any, source_id: int, root: pathlib.Path,
                       rel: str, limits: Any, dups: set[tuple[str, int]],
                       report: SyncReport) -> tuple[str, Any]:
    """Index/list one file of a synced mirror. Returns (status, embedder)."""
    path = root / rel
    ext = pathlib.PurePosixPath(rel).suffix.lower()
    if ext in SHORTCUT_EXTS:
        reason, info = shortcut_reason(path)
        from folderchat import db

        db.insert_listed_file(conn, source_id, rel, _try_size(path), reason,
                              drive_id=info.doc_id if info else None,
                              drive_link=info.drive_link if info else None)
        report.skipped.append((rel, reason))
        report.listed += 1
        return "listed", embedder_in
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    if (rel.rsplit("/", 1)[-1], size) in dups:
        from folderchat import db

        db.insert_listed_file(conn, source_id, rel, size, DEDUP_REASON)
        report.skipped.append((rel, DEDUP_REASON))
        report.listed += 1
        return "listed", embedder_in
    from folderchat.indexer import index_file

    embedder = _load_embedder(embedder_in)
    res = index_file(conn, embedder, source_id, root, rel, limits,
                     drive=DriveFileMeta(location=drive_location(rel)))
    if res["status"] != "indexed":
        report.skipped.append((rel, str(res["reason"])))
        report.listed += 1
        return "listed", embedder
    return "indexed", embedder


def _try_size(path: pathlib.Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def add_synced_source(conn: Any, embedder: Any, root: pathlib.Path, limits: Any) -> SyncReport:
    """(a) The zero-setup synced Drive folder: index the mirror like any local
    folder, listing Google-native shortcuts (and deduped copies) with reasons."""
    from folderchat.indexer import ensure_source

    root = pathlib.Path(root).resolve()
    if not root.is_dir():
        raise AddError(f"folder not found: {root}")
    row = conn.execute("SELECT id FROM sources WHERE path=?", (str(root),)).fetchone()
    if row is not None:
        raise AddError(f"{root} is already a source (id {row[0]}) — run `folderchat drive sync`")
    rel_files = _walk(root)
    if len(rel_files) > limits.max_files_per_source:
        raise AddError(f"too many files in source: {len(rel_files)} > "
                       f"{limits.max_files_per_source} (per-source limit)")
    source_id = ensure_source(conn, "drive_synced", str(root))
    report = SyncReport(source_id=source_id, source_path=str(root))
    dups = _direct_dups(conn)
    for rel in rel_files:
        status, embedder = _place_synced_file(conn, embedder, source_id, root, rel, limits,
                                              dups, report)
        if status == "indexed":
            report.indexed += 1
    conn.commit()
    indexed, listed, chunks = _counts(conn, source_id)
    _touch_source(conn, source_id, indexed, listed, chunks)
    return report


def sync_synced_source(conn: Any, embedder: Any, source_id: int, root: pathlib.Path,
                       limits: Any) -> SyncReport:
    """Incremental sync of a synced mirror (A13/A14): new files are indexed,
    edits re-index only that file, renames/moves update the path without
    re-embedding, files that vanished (unshared or deleted upstream — Drive
    for desktop removes them locally) are purged and never cited again.
    Unchanged files are never re-embedded (no full re-index)."""
    from folderchat import db

    root = pathlib.Path(root)
    report = SyncReport(source_id=source_id, source_path=str(root))
    current = _walk(root)
    cur_set = set(current)
    db_files = {f["relpath"]: f for f in db.list_source_files(conn, source_id)}
    dups = _direct_dups(conn)
    vanished = [rel for rel in db_files if rel not in cur_set]
    moved_shas: dict[str, str] = {}  # sha -> old relpath
    for rel in vanished:
        if db_files[rel]["status"] == "indexed" and db_files[rel]["sha256"]:
            moved_shas.setdefault(db_files[rel]["sha256"], rel)
    # moves first: an appeared file with a vanished file's exact bytes is a rename
    appeared: list[str] = []
    moved_old: set[str] = set()
    for rel in current:
        if rel in db_files:
            continue
        sha = _sha_or_empty(root / rel)
        if sha and sha in moved_shas:
            old = moved_shas.pop(sha)
            db.update_file_relpath(conn, db_files[old]["id"], rel, drive_location(rel))
            report.moved += 1
            moved_old.add(old)
        else:
            appeared.append(rel)
    # true vanishings (unshared or deleted upstream): purge rows (+ chunks)
    for rel in vanished:
        if rel in moved_old:
            continue
        db.delete_file(conn, db_files[rel]["id"])
        report.purged += 1
    # appeared: index/list (the embedder loads lazily — only when needed)
    for rel in appeared:
        status, embedder = _place_synced_file(conn, embedder, source_id, root, rel, limits,
                                              dups, report)
        if status == "indexed":
            report.indexed += 1
    # common paths: reindex on change, re-list shortcuts, else unchanged
    for rel in current:
        if rel not in db_files:
            continue
        f = db_files[rel]
        if f["status"] == "listed":
            if pathlib.PurePosixPath(rel).suffix.lower() in SHORTCUT_EXTS:
                reason, info = shortcut_reason(root / rel)
                db.insert_listed_file(conn, source_id, rel, _try_size(root / rel), reason,
                                      drive_id=info.doc_id if info else None,
                                      drive_link=info.drive_link if info else None)
            report.unchanged += 1
            continue
        sha = _sha_or_empty(root / rel)
        if sha and sha == f["sha256"]:
            report.unchanged += 1
            continue
        db.delete_file(conn, f["id"])
        status, embedder = _place_synced_file(conn, embedder, source_id, root, rel, limits,
                                              dups, report)
        if status == "indexed":
            report.reindexed += 1
    conn.commit()
    indexed, listed, chunks = _counts(conn, source_id)
    _touch_source(conn, source_id, indexed, listed, chunks)
    return report


def _sha_or_empty(path: pathlib.Path) -> str:
    import hashlib

    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def sync_direct_source(conn: Any, embedder: Any, client: DriveClient, limits: Any,
                       data_dir: Any) -> SyncReport:
    """(b) Incremental sync of the direct connection through the Drive
    Changes API: the first run indexes everything the account can read (My
    Drive + shared with me + shared drives), later runs apply only changes —
    new/edited files re-export only themselves, removed/unshared files are
    purged (A13/A14). canDownload=false files are listed, never indexed (D7).
    Downloaded/exported content goes through a temp file that is deleted
    after text extraction (D9)."""
    import tempfile

    from folderchat import db
    from folderchat.indexer import ensure_source, index_file

    account = client.account
    source_path = f"drive://{account}"
    source_id = ensure_source(conn, "drive_direct", source_path)
    register_account(conn, account)
    report = SyncReport(source_id=source_id, source_path=source_path)
    token_meta = f"drive_page_token:{account}"
    stored_raw = db.get_meta(conn, token_meta)  # set_meta stores json text
    stored = stored_raw.strip('"') if stored_raw else None
    tmp_dir = pathlib.Path(data_dir) / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    def apply(meta: dict[str, Any]) -> tuple[str, bool]:
        fid = str(meta.get("id"))
        existing = db.file_id_by_drive_id(conn, fid)
        replaced = existing is not None
        if existing is not None:
            db.delete_file(conn, existing)
        caps = meta.get("capabilities") or {}
        can_download = 1 if caps.get("canDownload", True) else 0
        name = str(meta.get("name") or fid)
        meta2 = DriveFileMeta(
            id=fid, link=str(meta.get("webViewLink") or drive_link_for_id(fid)),
            shared=1 if meta.get("shared") else 0,
            can_download=can_download,
            owner=_owner_of(meta, client))
        if not can_download:
            db.insert_listed_file(
                conn, source_id, name, int(meta.get("size") or 0),
                "cannot be downloaded (Drive restriction) — listed, not indexed",
                drive_id=fid, drive_link=meta2.link, can_download=0)
            report.skipped.append((name, "cannot be downloaded (Drive restriction)"))
            report.listed += 1
            return "listed", replaced
        mime = str(meta.get("mimeType") or "")
        try:
            if mime.startswith("application/vnd.google-apps"):
                raw = client.export(meta).encode("utf-8")
                ext = ".txt"
            else:
                raw = client.download(meta)
                ext = pathlib.PurePosixPath(name).suffix.lower() or ".txt"
                if ext not in {".pdf", ".docx", ".md", ".markdown", ".txt", ".html", ".htm", ".csv"}:
                    ext = ".txt"
        except DriveError as e:
            db.insert_listed_file(conn, source_id, name, 0,
                                  f"Drive fetch failed: {e}", drive_id=fid, drive_link=meta2.link)
            report.skipped.append((name, "Drive fetch failed"))
            report.listed += 1
            return "listed", replaced
        fd, tmp_name = tempfile.mkstemp(dir=str(tmp_dir), suffix=ext)
        os.close(fd)
        tmp = pathlib.Path(tmp_name)
        try:
            tmp.write_bytes(raw)
            embedder_ = _load_embedder(embedder)
            res = index_file(conn, embedder_, source_id, tmp_dir, tmp.name, limits, drive=meta2)
        finally:
            tmp.unlink(missing_ok=True)
        conn.execute("UPDATE files SET relpath=? WHERE id=?", (name, res["file_id"]))
        conn.commit()
        if res["status"] != "indexed":
            report.skipped.append((name, str(res["reason"])))
            report.listed += 1
            return "listed", replaced
        return "indexed", replaced

    if stored is None:
        start = client.start_page_token()
        seen: set[str] = set()
        for meta in client.list_files():
            if meta.get("id") not in seen:
                seen.add(str(meta.get("id")))
                status, _ = apply(meta)
                if status == "indexed":
                    report.indexed += 1
        for meta in client.list_files(query="sharedWithMe"):
            if meta.get("id") not in seen:
                seen.add(str(meta.get("id")))
                status, _ = apply(meta)
                if status == "indexed":
                    report.indexed += 1
        db.set_meta(conn, token_meta, start)
    else:
        before_ids = {str(r[0]) for r in conn.execute(
            "SELECT drive_id FROM files WHERE source_id=? AND drive_id IS NOT NULL",
            (source_id,)).fetchall()}
        touched: set[str] = set()
        changes, new_start = client.list_changes(stored)
        for ch in changes:
            if ch.get("removed"):
                fid = str(ch.get("fileId"))
                touched.add(fid)
                existing = db.file_id_by_drive_id(conn, fid)
                if existing is not None:
                    db.delete_file(conn, existing)
                    report.purged += 1
                continue
            raw_meta = ch.get("file")
            ch_meta: dict[str, Any] = dict(raw_meta) if isinstance(raw_meta, dict) else {}
            if ch_meta:
                status, replaced = apply(ch_meta)
                touched.add(str(ch_meta.get("id")))
                if status == "indexed":
                    if replaced:
                        report.reindexed += 1
                    else:
                        report.indexed += 1
        # files the change stream never mentioned stay untouched (no fetch, no re-embed)
        after_ids = {str(r[0]) for r in conn.execute(
            "SELECT drive_id FROM files WHERE source_id=? AND drive_id IS NOT NULL",
            (source_id,)).fetchall()}
        report.unchanged = len((before_ids & after_ids) - touched)
        if new_start:
            db.set_meta(conn, token_meta, new_start)
    conn.commit()
    indexed, listed, chunks = _counts(conn, source_id)
    _touch_source(conn, source_id, indexed, listed, chunks)
    return report


def _owner_of(meta: dict[str, Any], client: DriveClient) -> str | None:
    owners = meta.get("owners") or []
    for owner in owners:
        email = owner.get("emailAddress")
        if email:
            return str(email)
    if meta.get("shared"):
        try:
            for perm in client.list_permissions(str(meta["id"])):
                if perm.get("role") == "owner" and perm.get("emailAddress"):
                    return str(perm["emailAddress"])
        except DriveError:
            return None
    return None


def disconnect_source(conn: Any, source_id: int) -> None:
    """'Disconnect Drive' (D9/D13/A23): purge every chunk/embedding of the
    direct source AND its keyring token."""
    from folderchat import db

    row = conn.execute("SELECT path, kind FROM sources WHERE id=?", (source_id,)).fetchone()
    if row is None or row[1] != "drive_direct":
        return
    account = str(row[0]).removeprefix("drive://")
    TokenStore(account).delete()
    unregister_account(conn, account)
    db.delete_source(conn, str(row[0]))
    conn.commit()


def reset_everything(data_dir: Any = None, *, models: bool = False) -> None:
    """A23: `folderchat reset` / the UI 'Clear all data' — no index, no
    uploads, no temp files, no keyring tokens; model files are kept unless
    --models is given; the next start behaves like a fresh install."""
    import shutil

    from folderchat.config import data_dir as default_data_dir
    from folderchat.config import models_dir

    d = pathlib.Path(data_dir) if data_dir is not None else default_data_dir()
    purge_all_tokens(d)
    for name in ("index.db", "index.db-wal", "index.db-shm", "vector.hnsw"):
        (d / name).unlink(missing_ok=True)
    for sub in ("uploads", "tmp"):
        shutil.rmtree(d / sub, ignore_errors=True)
    if models:
        shutil.rmtree(models_dir(), ignore_errors=True)
