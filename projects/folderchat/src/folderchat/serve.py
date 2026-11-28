"""`folderchat serve` — the local web UI server (D10).

Default: binds 127.0.0.1 only (localhost). `--lan`: binds all interfaces for
same-Wi-Fi phone access; a fresh random token is generated per serve session
and required by EVERY request; the terminal shows a QR code carrying the
tokenized URL.
"""
from __future__ import annotations

import secrets
import socket
import sys

DEFAULT_PORT = 8321


def lan_ip() -> str:
    """The primary local-network IP (UDP connect trick — no packet leaves)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return str(ip)
    except OSError:
        return "127.0.0.1"


def print_qr(url: str) -> None:
    import qrcode  # type: ignore[import-untyped]

    qr = qrcode.QRCode(border=2)
    qr.add_data(url)
    qr.print_ascii(invert=True, out=sys.stdout)


def run_serve(host: str | None, port: int, lan: bool) -> None:
    from folderchat.config import data_dir
    from folderchat.webapp import WebSettings, create_app

    token = secrets.token_urlsafe(24) if lan else None
    settings = WebSettings(data_dir=data_dir(), lan=lan, token=token)
    app = create_app(settings)
    bind_host = host or ("0.0.0.0" if lan else "127.0.0.1")
    if lan:
        url = f"http://{lan_ip()}:{port}/?token={token}"
        print(f"folderchat serving on http://{bind_host}:{port} (--lan: every request needs the token)")
        print(f"LAN URL: {url}")
        print("On your phone (same Wi-Fi): scan the QR code or type the URL above once.")
        print_qr(url)
    else:
        print(f"folderchat serving on http://127.0.0.1:{port} (localhost only; --lan for phone access)")
    print("Open the URL in a browser. Ctrl-C stops the server.")
    sys.stdout.flush()
    import uvicorn

    uvicorn.run(app, host=bind_host, port=port, log_level="warning")
