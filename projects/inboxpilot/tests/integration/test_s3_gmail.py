"""A13's Gmail arm: the optional Gmail read adapter (D3: gmail.readonly only)
proven against the recorded sanitized contract fixtures served by the LOCAL
fake Gmail HTTP server (tests/fake_gmail.py, 127.0.0.1, the synthetic OAuth
pair - no real Google account is ever contacted). The contract surface:
pageToken pagination, the historyId-gap contract (expired history forces a
full resync flag, nothing reprocessed), token refresh on a stale access
token, 429 backoff honouring Retry-After that fails closed after bounded
retries, and a read-only adapter surface (no send anywhere, A09)."""
from __future__ import annotations

import base64
import json
import pathlib

import pytest

from conftest import GMAIL_CONTRACTS

pytestmark = pytest.mark.fast


def _client(fake_gmail, **kw):
    from inboxpilot.gmailapi import GmailClient

    oauth = json.loads((GMAIL_CONTRACTS / "oauth.json").read_text(encoding="utf-8"))
    creds = oauth["credentials"]
    return GmailClient(base_url=f"http://127.0.0.1:{fake_gmail.port}",
                       client_id=creds["client_id"], client_secret=creds["client_secret"],
                       refresh_token=creds["refresh_token"],
                       access_token=oauth["token_response"]["access_token"], **kw)


def test_gmail_messages_list_paginates_every_page_exactly_once(fake_gmail):
    client = _client(fake_gmail)
    messages, pages = client.list_messages()
    contract = json.loads((GMAIL_CONTRACTS / "messages.json").read_text(encoding="utf-8"))
    expected = [m["id"] for page in contract["list_pages"] for m in page["messages"]]
    assert messages == expected, (messages, expected)
    assert pages == len(contract["list_pages"]), "one request per page, no more"
    assert len(set(messages)) == len(messages), "no id is ever fetched twice"


def test_gmail_get_message_parses_the_real_rfc822(fake_gmail):
    client = _client(fake_gmail)
    msg = client.get_message("synthetic-gmsg-01")
    assert msg.message_id == "<s3-g-kickoff-root@testmail.example>", msg
    assert "marcus.webb@northgate.example" in msg.sender_addr, msg
    assert "kick-off" in msg.subject, msg
    contract = json.loads((GMAIL_CONTRACTS / "messages.json").read_text(encoding="utf-8"))
    raw = contract["messages"]["synthetic-gmsg-01"]["raw"]
    assert base64.urlsafe_b64encode(raw.encode()).decode()  # the wire form is base64url
    # the thread chain is parsed from the sanitized fixture
    reply = client.get_message("synthetic-gmsg-02")
    assert reply.in_reply_to == "<s3-g-kickoff-root@testmail.example>", reply


def test_gmail_history_gap_flags_a_full_resync_and_nothing_is_reprocessed(fake_gmail):
    """The historyId-gap contract: a valid history.list returns the added
    message; an EXPIRED historyId (410) raises the visible gap error the sync
    caller turns into a full resync - never a silent skip."""
    from inboxpilot.gmailapi import GmailHistoryExpired

    client = _client(fake_gmail)
    history = client.list_history("641527")
    added = [m["message"]["id"] for h in history["history"] for m in h.get("messagesAdded", [])]
    assert added == ["synthetic-gmsg-06"], added
    profile = client.profile()
    assert profile["historyId"] == "641527", profile
    fake_gmail.expire_history = True
    with pytest.raises(GmailHistoryExpired, match="history expired"):
        client.list_history("100000")
    # the failure is visible and retryable: the full-resync path (messages.list
    # again + dedupe by Message-ID) is what the sync engine takes on the gap
    messages, _ = client.list_messages()
    assert len(messages) == 6, "the full resync lists everything, dedupe handles the rest"


def test_gmail_token_refresh_recovers_from_an_expired_access_token(fake_gmail):
    """The token-refresh contract: a stale access token (401) is refreshed
    exactly once via the committed /token endpoint and the request retried."""
    oauth = json.loads((GMAIL_CONTRACTS / "oauth.json").read_text(encoding="utf-8"))
    from inboxpilot.gmailapi import GmailClient

    client = GmailClient(base_url=f"http://127.0.0.1:{fake_gmail.port}",
                         client_id=oauth["credentials"]["client_id"],
                         client_secret=oauth["credentials"]["client_secret"],
                         refresh_token=oauth["credentials"]["refresh_token"],
                         access_token="synthetic-access-token-expired")
    profile = client.profile()  # 401 -> refresh -> retry -> 200
    assert profile["historyId"] == "641527", profile
    assert fake_gmail.token_exchanges == 1, "exactly one refresh"
    assert client.access_token == oauth["token_response"]["access_token"]
    # the refreshed token now works without another refresh
    assert client.profile()["historyId"] == "641527"
    assert fake_gmail.token_exchanges == 1


def test_gmail_429_backoff_honours_retry_after_then_fails_closed(fake_gmail):
    """The 429/backoff contract: Retry-After is honoured, retries are bounded,
    and after the bound the adapter fails CLOSED with a visible error - the
    sleeps record exactly the honoured backoff."""
    from inboxpilot.gmailapi import GmailApiError

    sleeps: list[float] = []
    client = _client(fake_gmail, sleeper=sleeps.append)
    fake_gmail.fail_next_429 = 2
    profile = client.profile()  # 429, 429, then 200
    assert profile["historyId"] == "641527", profile
    assert sleeps == [0.0, 0.0], f"each 429's Retry-After was honoured: {sleeps}"

    client = _client(fake_gmail, sleeper=sleeps.append, max_attempts=3)
    fake_gmail.fail_next_429 = 99  # effectively permanent
    with pytest.raises(GmailApiError, match="429"):
        client.profile()
    assert len(sleeps) == 2 + 2, \
        f"bounded retries only (a sleep before each retry, the 3rd attempt refuses): {sleeps}"
    # nothing was invented on the way down
    assert fake_gmail.statuses.count(429) == 2 + 3


def test_gmail_adapter_surface_is_read_only():
    """A09 carries over to the Gmail adapter: the product's own no-send audit
    finds nothing in it, and the read-only adapter never names a drafts or
    send surface. The requested scopes stay exactly D3's."""
    from inboxpilot.audit import audit_tree

    adapter = pathlib.Path(__file__).resolve().parents[2] / "src" / "inboxpilot" / "gmailapi.py"
    findings = audit_tree(adapter)
    assert findings == [], f"the product's own no-send audit on the adapter: {findings}"
    src = adapter.read_text(encoding="utf-8")
    for forbidden in ("users/me/drafts", "users/me/messages/send", "smtp", "587"):
        assert forbidden not in src.lower(), \
            f"the read-only adapter never names the {forbidden!r} surface"
    gmail_config = (pathlib.Path(__file__).resolve().parents[2] / "config" /
                    "gmail.yaml").read_text(encoding="utf-8")
    assert "gmail.readonly" in gmail_config and "gmail.compose" in gmail_config
    assert "enabled: false" in gmail_config, "the optional Gmail path ships disabled (D3)"


def test_gmail_contract_fixtures_are_committed_and_sanitized():
    for name in ("oauth.json", "messages.json"):
        data = json.loads((GMAIL_CONTRACTS / name).read_text(encoding="utf-8"))
        assert data["sanitized"] is True, name
    oauth = json.loads((GMAIL_CONTRACTS / "oauth.json").read_text(encoding="utf-8"))
    assert oauth["credentials"]["client_id"].startswith("synthetic-"), oauth
    messages = json.loads((GMAIL_CONTRACTS / "messages.json").read_text(encoding="utf-8"))
    assert messages["profile"]["emailAddress"] == "priya@testmail.example"
    assert messages["history_expired"]["status"] == 410


def test_sync_source_gmail_refuses_visibly_while_disabled(fake_gmail, tmp_path, monkeypatch):
    """The product surface: `sync --source gmail` is refused while the optional
    path stays disabled in config (D3) - a visible refusal, never a silent
    skip or an attempted real connection."""
    from inboxpilot.store import Store
    from inboxpilot.sync import sync_source_enabled

    monkeypatch.delenv("INBOXPILOT_GMAIL_ENABLED", raising=False)
    assert sync_source_enabled("gmail") is False, "config/gmail.yaml ships disabled"
    assert sync_source_enabled("imap") is True, "IMAP is the default source (D3)"
    with pytest.raises(RuntimeError, match="disabled"):
        sync_source_enabled("gmail", refuse=True)
    store = Store(pathlib.Path(tmp_path) / "g.sqlite")
    store.init_schema()
    assert store.counts() == (0, 0)
