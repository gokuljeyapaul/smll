#!/usr/bin/env python3
"""S1 negative controls at the HTTP level (expected == observed controls).

Spawns real `folderchat serve` instances (default + --lan) and probes the
refusals the plan demands; prints EXPECTED/OBSERVED lines and exits non-zero on
any mismatch. Used by scripts/run_s1_final_evidence.sh (negative.log).
"""
from __future__ import annotations

import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from helpers import http_get, http_post, multipart_body, start_server, stop_server  # noqa: E402

failures = 0


def control(name: str, expected: str, observed: str) -> None:
    global failures
    ok = expected == observed
    if not ok:
        failures += 1
    print(f"-- {name}: EXPECTED {expected} | OBSERVED {observed} | {'PASS' if ok else 'FAIL'}")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="fc-neg-") as tmp:
        data = pathlib.Path(tmp) / "data"
        # localhost server
        srv = start_server(data)
        try:
            st, body, _ = http_get(srv.url("/view/99999999"))
            control("viewer for a non-indexed chunk (localhost)", "404", str(st))
            # R3 (S9): the refusal page is the personality's designed copy
            assert "viewer only shows files still in your folders" in body.lower()
            st, body, _ = http_post(srv.url("/upload"), b"", "application/octet-stream")
            control("mutating POST without the app header", "403", str(st))
            body, ctype = multipart_body("file", "junk.xyz", b"nope")
            st, body, _ = http_post(srv.url("/upload"), body, ctype,
                                    headers={"X-Folderchat": "1"})
            control("upload of an unsupported type refused", "True",
                    str("not .xyz" in body))
            big = pathlib.Path(tmp) / "big51.txt"
            with open(big, "wb") as f:
                f.truncate(51 * 1024 * 1024)
            body, ctype = multipart_body("file", "big51.txt", big.read_bytes())
            st, body, _ = http_post(srv.url("/upload"), body, ctype,
                                    headers={"X-Folderchat": "1"}, timeout=120)
            control("upload over the 50 MB limit refused with the specific numbers",
                    "True", str("50 MB" in body))
        finally:
            stop_server(srv)
        # --lan server
        lan = start_server(pathlib.Path(tmp) / "lan-data", lan=True)
        try:
            st, body, _ = http_get(lan.url("/"))
            control("--lan request without the token refused", "403", str(st))
            st, _, _ = http_get(lan.url("/?token=definitely-wrong"))
            control("--lan request with a wrong token refused", "403", str(st))
            body, ctype = multipart_body("file", "x.txt", b"hi")
            st, _, _ = http_post(lan.url("/upload"), body, ctype,
                                 headers={"X-Folderchat": "1"})
            control("--lan tokenless upload refused", "403", str(st))
        finally:
            stop_server(lan)
    print(f"negative probes: {'ALL PASS' if failures == 0 else f'{failures} FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
