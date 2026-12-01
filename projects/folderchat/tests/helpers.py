"""S1 test helpers: subprocess `folderchat serve`, stdlib HTTP, SSE, multipart, pages.

Deliberately no folderchat import at module level (the RED rule) and no deps
beyond the stdlib + Playwright (make_page).
"""
from __future__ import annotations

import contextlib
import http.client
import os
import pathlib
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class ServerHandle:
    """A running `folderchat serve` subprocess."""

    def __init__(self, proc, port, token, data_dir, stdout_lines):
        self.proc = proc
        self.port = port
        self.token = token
        self.data_dir = pathlib.Path(data_dir)
        self.base = f"http://127.0.0.1:{port}"
        self.stdout_lines = stdout_lines

    def url(self, path: str = "/", token: bool = False) -> str:
        url = self.base + path
        if token and self.token:
            url += ("&" if "?" in url else "?") + "token=" + self.token
        return url


def stop_server(handle: ServerHandle) -> None:
    if handle.proc.poll() is None:
        handle.proc.terminate()
        try:
            handle.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            handle.proc.kill()
            handle.proc.wait(timeout=10)


def cli_run(data_dir, args, timeout: int = 900) -> subprocess.CompletedProcess:
    """Run the folderchat CLI as a subprocess against a given data dir."""
    env = dict(os.environ)
    env["FOLDERCHAT_DATA_DIR"] = str(data_dir)
    return subprocess.run(
        [sys.executable, "-m", "folderchat", *args],
        cwd=str(PROJECT_ROOT), env=env, capture_output=True, text=True, timeout=timeout)


def start_server(data_dir, *, lan: bool = False, port: int | None = None,
                 limits_file=None, timeout: float = 90.0) -> ServerHandle:
    """Start `folderchat serve` as a subprocess and wait for /healthz.

    Raises AssertionError inside the CALLING test when the server cannot start
    (at RED time `serve` does not exist: argparse exits 2 and its message is
    surfaced verbatim — a behavioural, not an import, failure)."""
    port = port or free_port()
    env = dict(os.environ)
    env["FOLDERCHAT_DATA_DIR"] = str(data_dir)
    if limits_file is not None:
        env["FOLDERCHAT_LIMITS"] = str(limits_file)
    args = [sys.executable, "-m", "folderchat", "serve", "--port", str(port)]
    if lan:
        args.append("--lan")
    proc = subprocess.Popen(args, cwd=str(PROJECT_ROOT), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines: list[str] = []
    token = None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if line == "":
            rest = proc.stdout.read()
            proc.stdout.close()
            out = "".join(lines) + rest
            raise AssertionError(
                f"folderchat serve exited with rc={proc.returncode} before becoming healthy:\n{out}")
        lines.append(line)
        m = re.search(r"LAN URL: http://[\d.]+:\d+/\?token=([A-Za-z0-9_\-]+)", line)
        if m:
            token = m.group(1)
        # the banner ends with "Ctrl-C stops the server." (after the QR block in
        # --lan mode) — read through it so the token AND the QR are captured
        if "Ctrl-C stops the server" in line:
            break
    handle = ServerHandle(proc, port, token, data_dir, lines)
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(handle.url("/healthz", token=bool(token)), timeout=2) as r:
                if r.status == 200:
                    return handle
        except (urllib.error.URLError, ConnectionError, OSError):
            pass
        if proc.poll() is not None:
            out = "".join(lines) + (proc.stdout.read() if proc.stdout else "")
            raise AssertionError(
                f"folderchat serve exited with rc={proc.returncode} while waiting for health:\n{out}")
        time.sleep(0.3)
    stop_server(handle)
    raise AssertionError(
        f"folderchat serve did not become healthy within {timeout}s:\n" + "".join(lines))


class CIDict(dict):
    """Case-insensitive get() over received headers (uvicorn lowercases names)."""

    def get(self, key, default=None):  # type: ignore[override]
        for k, v in self.items():
            if k.lower() == str(key).lower():
                return v
        return default


def http_get(url: str, headers: dict | None = None, timeout: float = 10.0):
    """GET with stdlib; returns (status, body_text, headers)."""
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace"), CIDict(r.headers.items())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), CIDict(e.headers.items())


def http_post(url: str, body: bytes, content_type: str, headers: dict | None = None,
              timeout: float = 30.0):
    """POST with stdlib; returns (status, body_text, headers)."""
    h = {"Content-Type": content_type}
    h.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace"), CIDict(r.headers.items())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), CIDict(e.headers.items())


def sse_events(url: str, timeout: float = 240.0):
    """Open an SSE endpoint and yield (event, data) as they arrive on the wire
    (genuine incremental arrival, not one final blob)."""
    m = re.match(r"http://([^/:]+):(\d+)(/.*)", url)
    conn = http.client.HTTPConnection(m.group(1), int(m.group(2)), timeout=timeout)
    conn.request("GET", m.group(3))
    resp = conn.getresponse()
    assert resp.status == 200, f"SSE endpoint returned {resp.status}: {resp.read().decode()[:400]}"
    event, data_lines = None, []
    buf = b""
    while True:
        chunk = resp.read1(65536)
        if not chunk:
            break
        buf += chunk
        while b"\n\n" in buf:
            raw, buf = buf.split(b"\n\n", 1)
            for line in raw.decode("utf-8", "replace").split("\n"):
                if line.startswith("event: "):
                    event = line[7:].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[5:])
            if event is not None:
                yield event, "\n".join(data_lines)
            event, data_lines = None, []
    conn.close()


def multipart_body(field: str, filename: str, content: bytes) -> tuple[bytes, str]:
    """A minimal multipart/form-data body for one file field (stdlib only)."""
    boundary = "folderchat-test-boundary"
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
            f"filename=\"{filename}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    return head + content + tail, f"multipart/form-data; boundary={boundary}"


@contextlib.contextmanager
def server_ctx(**kw):
    handle = start_server(**kw)
    try:
        yield handle
    finally:
        stop_server(handle)


def make_page(browser, base_url, viewport, *, token=None, grant_clipboard=False,
              color_scheme=None):
    """A fresh Playwright context at a viewport; lands on / (token-authed in --lan).
    color_scheme emulates the OS light/dark preference (the theme system's
    no-JS path)."""
    mobile = viewport[0] < 500
    opts = {"viewport": {"width": viewport[0], "height": viewport[1]},
            "is_mobile": mobile, "has_touch": mobile}
    if color_scheme is not None:
        opts["color_scheme"] = color_scheme
    context = browser.new_context(**opts)
    if grant_clipboard:
        context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base_url)
    page = context.new_page()
    url = f"{base_url}/?token={token}" if token else base_url + "/"
    page.goto(url)
    return context, page
