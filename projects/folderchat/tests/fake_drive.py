"""A local fake Google Drive API server for the S2 contract tests (A12).

Serves the recorded, sanitized responses in fixtures/drive_contracts/ over real
HTTP so the real adapter transport (stdlib urllib) is exercised against them —
deterministic, offline, no real Google account, no credentials ever.

Failure modes (token refresh, 429 backoff, persistent 403) are switched on by
the test, never baked into the recorded bodies.
"""
from __future__ import annotations

import http.server
import pathlib
import threading
import urllib.parse

FIXTURES = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "drive_contracts"


class FakeDriveServer:
    """A threaded HTTP server speaking enough Drive API v3 for the adapter."""

    def __init__(self, fixtures_dir: pathlib.Path = FIXTURES) -> None:
        self.fixtures = pathlib.Path(fixtures_dir)
        self.requests: list[tuple[str, str, dict]] = []  # (method, path+query, headers-ish dict)
        self._fail_mode: str | None = None  # None | "401_once" | "429_twice" | "403_forever"
        self._fail_used = 0
        self._changes_requested = False  # export revisions advance after the change stream
        self.port: int = 0
        self._server: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.tokens_seen: list[str] = []

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> FakeDriveServer:
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):  # noqa: ANN002, N802 — silence the default stderr log
                pass

            def do_GET(self):  # noqa: N802
                outer._handle(self, "GET")

            def do_POST(self):  # noqa: N802
                outer._handle(self, "POST")

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._thread = None if self._thread is None else self._thread
        self._server = None

    @property
    def fail_mode(self) -> str | None:
        return self._fail_mode

    @fail_mode.setter
    def fail_mode(self, mode: str | None) -> None:
        self._fail_mode = mode
        self._fail_used = 0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    # -- request handling --------------------------------------------------
    def _respond(self, h, status: int, body: bytes, content_type: str = "application/json") -> None:
        h.send_response(status)
        h.send_header("Content-Type", content_type)
        h.send_header("Content-Length", str(len(body)))
        if status in (429, 403):
            h.send_header("Retry-After", "1")
        h.end_headers()
        h.wfile.write(body)

    def _body(self, h) -> bytes:
        n = int(h.headers.get("Content-Length") or 0)
        return h.rfile.read(n) if n else b""

    def _handle(self, h, method: str) -> None:  # noqa: ANN001
        parsed = urllib.parse.urlsplit(h.path)
        path = parsed.path
        auth = h.headers.get("Authorization") or ""
        token = auth.removeprefix("Bearer ").strip()
        self.requests.append((method, h.path, {"auth": auth}))
        if token and token != "public":
            self.tokens_seen.append(token)

        # the OAuth2 token endpoint (refresh + code exchange) — POST only
        if method == "POST" and path == "/o/oauth2/token":
            form = urllib.parse.parse_qs(self._body(h).decode())
            grant = form.get("grant_type", [""])[0]
            if grant == "refresh_token":
                assert form.get("refresh_token") == ["1//fixture-refresh-token"], form
                self._respond(h, 200, (self.fixtures / "token_refresh.json").read_bytes())
                return
            if grant == "authorization_code":
                self._respond(h, 200, (self.fixtures / "token_exchange.json").read_bytes())
                return
            self._respond(h, 400, b'{"error": "unsupported_grant_type"}')
            return

        # injected failure modes apply only to Drive data endpoints
        if self.fail_mode == "401_once" and self._fail_used == 0:
            self._fail_used += 1
            self._respond(h, 401, b'{"error": {"code": 401, "message": "Invalid Credentials"}}')
            return
        if self.fail_mode == "429_twice" and self._fail_used < 2:
            self._fail_used += 1
            self._respond(h, 429, b'{"error": {"code": 429, "message": "rateLimitExceeded"}}')
            return
        if self.fail_mode == "403_forever":
            self._respond(h, 403, b'{"error": {"code": 403, "message": "dailyLimitExceeded"}}')
            return

        q = urllib.parse.parse_qs(parsed.query)

        if method == "GET" and path == "/drive/v3/files":
            page = q.get("pageToken", [""])[0]
            if page == "page-2-token":
                self._respond(h, 200, (self.fixtures / "files_page2.json").read_bytes())
            else:
                self._respond(h, 200, (self.fixtures / "files_page1.json").read_bytes())
            return

        if method == "GET" and path == "/drive/v3/changes/startPageToken":
            self._respond(h, 200, (self.fixtures / "start_page_token.json").read_bytes())
            return

        if method == "GET" and path == "/drive/v3/changes":
            self._changes_requested = True
            page = q.get("pageToken", [""])[0]
            if page in ("start-token-100", ""):
                self._respond(h, 200, (self.fixtures / "changes_page1.json").read_bytes())
            else:  # changes-page-2
                self._respond(h, 200, (self.fixtures / "changes_page2.json").read_bytes())
            return

        if method == "GET" and path.startswith("/drive/v3/files/"):
            rest = path.removeprefix("/drive/v3/files/")
            if rest.endswith("/permissions"):
                assert rest.startswith("4y7vV2sBFxEeT7iIhRdBfRT5Z"), rest
                self._respond(h, 200, (self.fixtures / "permissions_shared_brief.json").read_bytes())
            elif q.get("alt", [""])[0] == "media":
                self._respond(h, 200, (self.fixtures / "download_shared_brief.md").read_bytes(),
                             content_type="text/markdown")
            elif rest.endswith("/export"):
                fid = rest.removesuffix("/export")
                name = {
                    "1v4rS9pYCuBbq4fEeOaYcOQ2WlIhjKxLmNpQrStUvW": "export_aurora_notes.txt",
                    "9b2zZ6wEFyDdS0kKgVFaHT3ZqNmOPbPcQrTtVvWx": "export_q1_plan.txt",
                }.get(fid)
                if fid == "2w5sT0qZDvCcR5gFfPbZdPR3XmJiKLyMnOrQsTtVw":
                    # the changes fixture reports an edit: the exported revision
                    # advances once the change stream has been read
                    name = ("export_launch_tracker_v2.csv" if self._changes_requested
                            else "export_launch_tracker.csv")
                if fid == "3x6uU1rAEwDdS6hGgQcAeQS4YnKjLMzNoPsRuUuW":
                    name = "export_strategy_deck.txt"
                if name is None:
                    self._respond(h, 404, b'{"error": {"code": 404}}')
                    return
                self._respond(h, 200, (self.fixtures / name).read_bytes(), content_type="text/plain")
            else:
                self._respond(h, 404, b'{"error": {"code": 404}}')
            return

        self._respond(h, 404, b'{"error": {"code": 404, "message": "not found"}}')

    # -- assertions helpers -------------------------------------------------
    def paths(self) -> list[str]:
        return [p for _, p, _ in self.requests]

    def reset_requests(self) -> None:
        self.requests.clear()
        self.tokens_seen.clear()


class MemoryKeyring:
    """A keyring.backend.KeyringBackend-compatible in-memory backend for tests.

    The product code only ever touches keyring through TokenStore; tests install
    this so token storage/delete semantics (A23) are real behaviour, not mocks
    of the product.
    """

    def __init__(self) -> None:
        import keyring.backend

        class _Backend(keyring.backend.KeyringBackend):
            priority = 99
            store: dict[tuple[str, str, str], str] = {}

            def set_password(self, service: str, username: str, password: str) -> None:
                self.store[(service, username, "pw")] = password

            def get_password(self, service: str, username: str) -> str | None:
                return self.store.get((service, username, "pw"))

            def delete_password(self, service: str, username: str) -> None:
                self.store.pop((service, username, "pw"), None)

        self.backend = _Backend()

    def install(self) -> None:
        import keyring
        keyring.set_keyring(self.backend)  # type: ignore[attr-defined]
