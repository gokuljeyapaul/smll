"""A local, pure-Python fake Gmail API HTTP test server (the plan's D6/fixtures
line: started by the tests, no containers or system packages), driven by the
recorded sanitized contract fixtures in fixtures/gmail_contracts/ and exercised
by the REAL product adapter (src/inboxpilot/gmailapi.py over stdlib urllib) -
deterministic, offline, no real Google account, no real credentials (G3: the
synthetic OAuth pair from the committed contract is exchanged against this
server on 127.0.0.1 only; the product never contacts googleapis.com in tests).

Serves the A13 contract surface, READ-ONLY by construction:
  POST /token                      - the refresh-token grant (token refresh)
  GET  /gmail/v1/users/me/profile  - emailAddress + historyId
  GET  /gmail/v1/users/me/messages - pageToken pagination (list)
  GET  /gmail/v1/users/me/messages/{id} - the raw (base64url) payload
  GET  /gmail/v1/users/me/history  - the incremental history; the sanitized
                                     410 'history expired' gap contract

Fault injection for the contract tests:
  fail_next_429 = n          - the next n requests answer 429 + Retry-After
  fail_next_401 = n          - the next n requests answer 401 (stale token)
  expire_history = True      - history.list answers 410 (the gap contract)
Every request line is recorded so tests can prove backoff honoured Retry-After
and the client failed closed after bounded retries. There is NO send endpoint
and NO drafts.create endpoint anywhere in this server."""
from __future__ import annotations

import base64
import json
import pathlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = pathlib.Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
GMAIL_CONTRACTS = PROJECT_ROOT / "fixtures" / "gmail_contracts"


class FakeGmailServer:
    def __init__(self, contracts_dir: pathlib.Path = GMAIL_CONTRACTS) -> None:
        self.contracts = pathlib.Path(contracts_dir)
        oauth = json.loads((self.contracts / "oauth.json").read_text(encoding="utf-8"))
        self.oauth = oauth
        data = json.loads((self.contracts / "messages.json").read_text(encoding="utf-8"))
        self.data = data
        self.requests: list[str] = []      # "GET /gmail/v1/... path?query"
        self.statuses: list[int] = []      # the status served for each request
        self.retry_after_served: list[str | None] = []
        self.fail_next_429 = 0
        self.fail_next_401 = 0
        self.expire_history = False
        self.valid_tokens = {self.oauth["token_response"]["access_token"],
                             self.oauth["token_response_after_refresh"]["access_token"]}
        self.token_exchanges = 0
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    # -- lifecycle ----------------------------------------------------------
    def start(self) -> FakeGmailServer:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # silence the default logger
                pass

            def do_GET(self) -> None:  # noqa: N802 (http.server naming)
                outer._handle(self, "GET")

            def do_POST(self) -> None:  # noqa: N802
                outer._handle(self, "POST")

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        self._thread = None

    # -- the served surface ---------------------------------------------------
    def _handle(self, handler: BaseHTTPRequestHandler, method: str) -> None:
        parsed = urlparse(handler.path)
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        self.requests.append(f"{method} {parsed.path}" + (f"?{parsed.query}" if parsed.query else ""))

        if self.fail_next_429 > 0:
            self.fail_next_429 -= 1
            retry_after = "0"  # tests keep the backoff fast; the header is honoured
            self.retry_after_served.append(retry_after)
            self.statuses.append(429)
            handler.send_response(429)
            handler.send_header("Retry-After", retry_after)
            body = json.dumps({"error": {"code": 429, "message": "Rate limit exceeded (sanitized contract)"}}).encode()
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)
            return

        auth = handler.headers.get("Authorization", "")
        if parsed.path == "/token" and method == "POST":
            length = int(handler.headers.get("Content-Length", "0"))
            form = parse_qs(handler.rfile.read(length).decode("utf-8"))
            if form.get("grant_type", [""])[0] != "refresh_token" or \
                    form.get("refresh_token", [""])[0] != self.oauth["credentials"]["refresh_token"]:
                body = json.dumps({"error": "invalid_grant"}).encode()
                self.statuses.append(400)
                handler.send_response(400)
                handler.send_header("Content-Type", "application/json")
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                handler.wfile.write(body)
                return
            self.token_exchanges += 1
            payload = (self.oauth["token_response_after_refresh"]
                       if self.token_exchanges > 1 else self.oauth["token_response"])
            self._json(handler, 200, payload)
            return

        if not auth.startswith("Bearer ") or auth.removeprefix("Bearer ").strip() not in self.valid_tokens:
            self.statuses.append(401)
            self.retry_after_served.append(None)
            body = json.dumps({"error": {"code": 401, "message": "Invalid Credentials (sanitized contract)"}}).encode()
            handler.send_response(401)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)
            return

        if parsed.path == "/gmail/v1/users/me/profile":
            self._json(handler, 200, self.data["profile"])
            return
        if parsed.path == "/gmail/v1/users/me/messages":
            token = query.get("pageToken")
            pages = self.data["list_pages"]
            page = (pages[1] if token == pages[0]["nextPageToken"] and len(pages) > 1
                    else pages[0] if token in (None, "") else {})
            self._json(handler, 200, page)
            return
        m = parsed.path.startswith("/gmail/v1/users/me/messages/")
        if m:
            msg_id = parsed.path.rsplit("/", 1)[-1]
            msg = self.data["messages"].get(msg_id)
            if msg is None:
                self._json(handler, 404, {"error": {"code": 404, "message": "Not found"}})
                return
            payload = dict(msg)
            payload["raw"] = base64.urlsafe_b64encode(msg["raw"].encode()).decode()
            self._json(handler, 200, payload)
            return
        if parsed.path == "/gmail/v1/users/me/history":
            if self.expire_history:
                exp = self.data["history_expired"]
                self._json(handler, exp["status"], exp["body"])
                return
            self._json(handler, 200, self.data["history_incremental"])
            return
        self._json(handler, 404, {"error": {"code": 404, "message": "Not found"}})

    def _json(self, handler: BaseHTTPRequestHandler, status: int, payload: dict) -> None:
        self.statuses.append(status)
        self.retry_after_served.append(None)
        body = json.dumps(payload).encode()
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)
