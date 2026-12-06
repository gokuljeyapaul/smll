"""The OPTIONAL Gmail API read adapter (D3: gmail.readonly only, IMAP app-password
is the default path - this stays DISABLED in config/gmail.yaml until the owner
enables it). A thin read-only client over stdlib urllib: token refresh (the
committed OAuth contract), pageToken pagination, history.list for incremental
sync with the historyId-gap contract (an expired history raises the visible
GmailHistoryExpired the caller turns into a FULL RESYNC), and 429 backoff that
honours Retry-After and fails CLOSED after BOUNDED retries (GmailApiError) -
never an infinite loop, never a silent drop.

There is NO send, NO drafts.create and NO write call anywhere in this file: the
A09 audit scans it. Tests drive it against tests/fake_gmail.py on 127.0.0.1
(the recorded sanitized contract fixtures; no real Google account is EVER
contacted - G3)."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from inboxpilot.mailparse import ParsedMessage, parse_rfc822

GMAIL_BASE = "https://gmail.googleapis.com"
SCOPES_NOTE = "the requested OAuth scopes are exactly D3's: gmail.readonly (this adapter) + gmail.compose (config only)"


class GmailApiError(RuntimeError):
    """The visible fail-closed Gmail error (429 after bounded retries, HTTP
    errors, malformed payloads) - callers degrade visibly, never silently."""


class GmailHistoryExpired(GmailApiError):
    """The historyId-gap contract (A13): the startHistoryId is too old; the
    caller must do a FULL RESYNC (messages.list + dedupe by Message-ID)."""


class GmailClient:
    """Read-only Gmail API access. `base_url` points at the fake contract
    server in tests; the product default is the real endpoint (only ever
    contacted on the owner's machine with the owner's credentials)."""

    def __init__(self, base_url: str = GMAIL_BASE, client_id: str = "",
                 client_secret: str = "", refresh_token: str = "",
                 access_token: str = "", max_attempts: int = 4,
                 retry_base_delay: float = 1.0, sleeper: Any = time.sleep) -> None:
        self.base_url = base_url.rstrip("/")
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self.access_token = access_token
        self.max_attempts = max_attempts
        self.retry_base_delay = retry_base_delay
        self._sleep = sleeper
        self.token_exchanges = 0

    # ------------------------------------------------------------- transport
    def _request(self, method: str, path: str, params: dict[str, str] | None = None,
                 body: bytes | None = None, headers: dict[str, str] | None = None
                 ) -> tuple[int, dict[str, str], bytes]:
        """One logical request: 401 (a stale token) refreshes ONCE and retries;
        429 honours Retry-After with BOUNDED retries (max_attempts total) and
        then fails CLOSED (GmailApiError) - never an infinite loop; the
        historyId-gap contract raises GmailHistoryExpired for a 410 on
        history.list. `base_url` pins the fake contract server in tests."""
        refreshed = False
        attempt = 0
        while True:
            attempt += 1
            url = self.base_url + path
            if params:
                url += "?" + urllib.parse.urlencode(params)
            req = urllib.request.Request(url, data=body, method=method)
            if self.access_token:
                req.add_header("Authorization", f"Bearer {self.access_token}")
            for key, value in (headers or {}).items():
                req.add_header(key, value)
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return resp.status, dict(resp.headers), resp.read()
            except urllib.error.HTTPError as err:
                status = err.code
                payload = err.read()
                if status == 401 and not refreshed and self.refresh_token:
                    refreshed = True
                    self.refresh_access_token()
                    continue
                if status == 410 and "history" in path:
                    raise GmailHistoryExpired(
                        "history expired: the startHistoryId is too old - a full resync "
                        "is required (messages.list + dedupe by Message-ID)") from err
                if status == 429:
                    if attempt < self.max_attempts:
                        self._sleep(_retry_after_seconds(err.headers, self.retry_base_delay))
                        continue
                    raise GmailApiError(
                        f"gmail api 429 after {attempt} attempts (Retry-After honoured) "
                        "- failing closed; the sync flag will show this") from err
                raise GmailApiError(f"gmail api error {status}: {payload[:200]!r}") from err
            except urllib.error.URLError as err:
                raise GmailApiError(f"gmail api unreachable: {err}") from err

    # ----------------------------------------------------------------- token
    def refresh_access_token(self) -> dict[str, Any]:
        """The token-refresh contract: POST /token with the refresh-token grant
        (the committed OAuth pair - never committed to git, G3)."""
        form = urllib.parse.urlencode({
            "grant_type": "refresh_token", "refresh_token": self.refresh_token,
            "client_id": self.client_id, "client_secret": self.client_secret}).encode()
        status, _, payload = self._request("POST", "/token", body=form, headers={
            "Content-Type": "application/x-www-form-urlencoded"})
        data = _json_payload(payload)
        if status != 200 or "access_token" not in data:
            raise GmailApiError(f"token refresh failed ({status}): {payload[:200]!r}")
        self.access_token = str(data["access_token"])
        self.token_exchanges += 1
        return data

    # ------------------------------------------------------------------ reads
    def profile(self) -> dict[str, Any]:
        status, _, payload = self._request("GET", "/gmail/v1/users/me/profile")
        if status != 200:
            raise GmailApiError(f"profile failed ({status})")
        return _json_payload(payload)

    def list_messages(self, max_results: int = 100) -> tuple[list[str], int]:
        """The pagination contract: follow nextPageToken to the end; every id
        is returned exactly once (deduped), and the page count is reported so
        tests can prove one request per page."""
        ids: list[str] = []
        pages = 0
        token: str | None = None
        while True:
            params = {"maxResults": str(max_results)}
            if token:
                params["pageToken"] = token
            status, _, payload = self._request("GET", "/gmail/v1/users/me/messages",
                                               params=params)
            if status != 200:
                raise GmailApiError(f"messages.list failed ({status})")
            data = _json_payload(payload)
            pages += 1
            for m in data.get("messages", []):
                mid = str(m.get("id", ""))
                if mid and mid not in ids:
                    ids.append(mid)
            token = data.get("nextPageToken") or None
            if not token or not data.get("messages"):
                return ids, pages

    def get_message(self, message_id: str) -> ParsedMessage:
        status, _, payload = self._request("GET",
                                          f"/gmail/v1/users/me/messages/{message_id}")
        if status != 200:
            raise GmailApiError(f"messages.get {message_id} failed ({status})")
        data = _json_payload(payload)
        import base64

        raw = base64.urlsafe_b64decode(str(data.get("raw", "")) + "===")
        if not raw:
            raise GmailApiError(f"message {message_id} has no raw payload")
        return parse_rfc822(raw)

    def list_history(self, start_history_id: str) -> dict[str, Any]:
        """The incremental history read; GmailHistoryExpired (410) when the
        historyId is too old - the caller's full-resync trigger."""
        status, _, payload = self._request(
            "GET", "/gmail/v1/users/me/history",
            params={"startHistoryId": start_history_id})
        if status != 200:
            raise GmailApiError(f"history.list failed ({status})")
        return _json_payload(payload)


def _retry_after_seconds(headers: Any, default: float) -> float:
    """The server's Retry-After header (seconds; HTTP-date forms fall back to
    the default) - honoured by the 429 backoff."""
    raw: str | None = None
    for key, value in (headers or {}).items():
        if str(key).lower() == "retry-after" and value is not None:
            raw = str(value)
            break
    if raw is None:
        return max(float(default), 0.0)
    try:
        return max(float(raw), 0.0)
    except ValueError:
        return max(float(default), 0.0)


def _json_payload(payload: bytes) -> dict[str, Any]:
    try:
        data = json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as err:
        raise GmailApiError(f"malformed gmail payload: {err}") from err
    if not isinstance(data, dict):
        raise GmailApiError("gmail payload is not an object")
    return data
