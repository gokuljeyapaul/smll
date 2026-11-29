"""S1 e2e: `folderchat serve` — localhost-only bind by default, --lan token gate (A21)."""
import socket

from tests.helpers import http_get


def _non_loopback_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # no packet is sent (UDP connect trick)
        ip = s.getsockname()[0]
        s.close()
        return None if ip.startswith("127.") else ip
    except OSError:
        return None


def test_serve_healthz_and_ask_page(server_factory):
    srv = server_factory()  # default: localhost only; no corpus needed for the page itself
    status, body, _ = http_get(srv.url("/healthz"))
    assert status == 200, f"healthz returned {status}"
    status, body, _ = http_get(srv.url("/"))
    assert status == 200, f"/ returned {status}: {body[:300]}"
    assert 'id="ask-form"' in body, f"the ask form is missing from /:\n{body[:500]}"
    assert 'maxlength="1000"' in body, "the question box must enforce the 1000-char limit (D12)"
    assert 'id="question"' in body and 'id="mode"' in body
    assert "sources" in body.lower(), "the UI must link the sources page"


def test_serve_binds_localhost_only(server_factory):
    srv = server_factory()
    status, _, _ = http_get(srv.url("/healthz"))
    assert status == 200, "the loopback bind must serve requests"
    ip = _non_loopback_ip()
    if ip is None:  # pragma: no cover - every CI/host runner we use has one
        print("no non-loopback interface on this host; bind check limited to loopback")
        return
    s = socket.socket()
    s.settimeout(3)
    try:
        s.connect((ip, srv.port))
        raise AssertionError(
            f"serve (default) must bind 127.0.0.1 only, but {ip}:{srv.port} accepted a connection")
    except (TimeoutError, ConnectionRefusedError, ConnectionResetError):
        pass  # refused/timeout = correctly localhost-only
    finally:
        s.close()


def test_lan_mode_refuses_requests_without_token(server_factory):
    srv = server_factory(lan=True)
    for path in ("/", "/sources", "/view/1", "/healthz"):
        status, body, _ = http_get(srv.url(path))
        assert status == 403, f"{path} without the QR token returned {status}, expected 403"
        assert "token" in body.lower(), f"the 403 page must say a token is required:\n{body[:300]}"
    status, body, _ = http_get(srv.url("/?token=wrong-token-xyz"))
    assert status == 403, "a wrong token must be refused"


def test_lan_mode_token_grants_access_and_sets_cookie(server_factory):
    srv = server_factory(lan=True)
    assert srv.token, "serve --lan must print a token (the QR code carries it)"
    status, body, hdrs = http_get(srv.url("/?token=" + srv.token))
    assert status == 200, f"the QR token URL returned {status}"
    set_cookie = hdrs.get("Set-Cookie", "")
    assert "fc_lan" in set_cookie, f"the entry URL must set the lan cookie:\n{set_cookie}"
    cookie = [p for p in set_cookie.split(";") if p.startswith("fc_lan=")][0]
    status, body, _ = http_get(srv.url("/"), headers={"Cookie": cookie})
    assert status == 200, f"cookie-authenticated request returned {status}"


def test_lan_mode_prints_qr_and_url(server_factory):
    srv = server_factory(lan=True)
    joined = "".join(srv.stdout_lines)
    assert "LAN URL:" in joined, f"serve --lan must print the tokenized URL:\n{joined}"
    assert srv.token in joined
    assert "\u2588" in joined or "█" in joined, "serve --lan must print a QR code in the terminal"


def test_serve_shows_default_answer_mode(server_factory):
    """The UI states the shipped (measured) default mode — honesty in the product surface."""
    srv = server_factory()
    status, body, _ = http_get(srv.url("/"))
    assert status == 200
    assert "passage" in body.lower(), "the shipped default answer mode must be visible in the UI"
