#!/usr/bin/env python3
"""S2 negative controls (expected == observed).

Every probe drives the REAL product surface (CLI subprocess + a real serve
instance) against the Drive fixtures and asserts the refusal/refusal-reason
the plan demands. A control PASSES when the refusal worked exactly as
expected. Used by scripts/run_s2_final_evidence.sh (negative.log).
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
DRIVE_MIRROR = ROOT / "fixtures" / "drive_synced" / "mirror" / "GoogleDrive-fixture@example.com"

failures = 0


def control(name: str, expected: str, observed: str) -> None:
    global failures
    ok = expected == observed
    if not ok:
        failures += 1
    print(f"-- {name}: EXPECTED {expected} | OBSERVED {observed} | {'PASS' if ok else 'FAIL'}")


def cli(data: pathlib.Path, args: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["FOLDERCHAT_DATA_DIR"] = str(data)
    return subprocess.run([sys.executable, "-m", "folderchat", *args],
                          cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=timeout)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="fc-neg-s2-") as tmp:
        tmp = pathlib.Path(tmp)

        # 1. drive add of a missing folder is refused with the specific reason
        data = tmp / "d1"
        r = cli(data, ["drive", "add", str(tmp / "nope")])
        control("drive add of a missing folder: exit code", "1", str(r.returncode))
        control("drive add of a missing folder: reason names the path",
                "True", str("not found" in (r.stdout + r.stderr).lower()))

        # 2. drive connect without the owner's OAuth client config is refused
        #    (A25) and points to the synced-folder option
        env_secrets = os.environ.pop("FOLDERCHAT_GOOGLE_CLIENT_SECRETS", None)
        try:
            r = cli(data, ["drive", "connect"])
            control("drive connect without client config: exit code", "2", str(r.returncode))
            control("drive connect refusal names the env var", "True",
                    str("FOLDERCHAT_GOOGLE_CLIENT_SECRETS" in r.stderr))
            control("drive connect refusal points to the synced folder", "True",
                    str("synced" in r.stderr.lower()))
        finally:
            if env_secrets is not None:
                os.environ["FOLDERCHAT_GOOGLE_CLIENT_SECRETS"] = env_secrets

        # 3. a bad FOLDERCHAT_GOOGLE_CLIENT_SECRETS path is refused, never ignored
        data = tmp / "d1b"
        env = dict(os.environ)
        env["FOLDERCHAT_DATA_DIR"] = str(data)
        env["FOLDERCHAT_GOOGLE_CLIENT_SECRETS"] = str(tmp / "not-there.json")
        r = subprocess.run([sys.executable, "-m", "folderchat", "drive", "connect"],
                           cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=120)
        control("drive connect with a bad config path: non-zero", "True",
                str(r.returncode != 0))
        control("drive connect with a bad config path: reason", "True",
                str("missing file" in (r.stderr + r.stdout)))

        # 4. sync with no drive sources says so and does nothing (exit 0)
        data = tmp / "d2"
        r = cli(data, ["drive", "sync"])
        control("drive sync with no sources: exit code", "0", str(r.returncode))
        control("drive sync with no sources: honest message", "True",
                str("no drive sources" in r.stdout.lower()))

        # 5. drive detect with nothing found offers NOTHING (A25), exit 0
        r = cli(data, ["drive", "detect", "--home", str(tmp / "nohome")])
        control("drive detect with nothing found: exit code", "0", str(r.returncode))
        control("drive detect with nothing found: offers nothing", "True",
                str("no synced Google Drive folder" in r.stdout))

        # 6. the malformed + zero-byte shortcuts are listed with specific
        #    reasons and never crash the add; the email never leaks
        data = tmp / "d3"
        r = cli(data, ["drive", "add", str(DRIVE_MIRROR)])
        control("drive add of the fixture mirror: exit code", "0", str(r.returncode))
        out = r.stdout
        control("malformed shortcut listed with its reason", "True",
                str("malformed Google-native shortcut file" in out))
        control("zero-byte shortcut listed with its reason", "True",
                str("empty Google-native shortcut file (zero bytes)" in out))
        control("the shortcut's untrusted email is never shown", "True",
                str("contractor@example.com" not in out))

        # 7. reset leaves nothing behind (A23) and the app behaves fresh
        r = cli(data, ["reset", "--yes"])
        control("reset: exit code", "0", str(r.returncode))
        control("reset: the index file is gone", "True",
                str(not (data / "index.db").exists()))
        r = cli(data, ["drive", "status"])
        control("reset: no Drive sources remain", "True",
                str("no drive sources" in r.stdout.lower()))

        # 8. an unreadable mirrored file (streaming fetch failed) is listed, no crash
        import shutil

        data = tmp / "d4"
        mirror = data.parent / "mirror-unreadable"
        shutil.copytree(DRIVE_MIRROR, mirror)
        (mirror / "My Drive" / "Policies" / "travel_policy.md").chmod(0)
        r = cli(data, ["drive", "add", str(mirror)])
        control("drive add with an unreadable file: exit code", "0", str(r.returncode))
        control("the unreadable file is listed with a read reason", "True",
                str("could not read locally" in r.stdout))
        (mirror / "My Drive" / "Policies" / "travel_policy.md").chmod(0o644)

        # 9. HTTP: /drive/connect without the client config is refused with 403
        sys.path.insert(0, str(ROOT / "tests"))
        from helpers import http_get, http_post, start_server, stop_server  # noqa: E402

        web_data = tmp / "web"
        srv = start_server(web_data)
        try:
            form = b""
            st, body, _ = http_post(srv.url("/drive/connect"), form,
                                    "application/x-www-form-urlencoded",
                                    headers={"X-Folderchat": "1"})
            control("POST /drive/connect without client config: status", "403", str(st))
            control("POST /drive/connect refusal names the config", "True",
                    str("setup by the owner" in body.lower()))
            control("POST /drive/connect refusal points to the synced folder", "True",
                    str("synced" in body.lower()))
            st, body, _ = http_get(srv.url("/sources"))
            control("the direct-connection option is hidden in the UI", "False",
                    str("Connect directly" in body))
            control("the synced-folder offer is present (A25)", "True",
                    str("folderchat reads the folder your Drive for desktop app "
                        "keeps on this machine" in body))
        finally:
            stop_server(srv)

        # 10. the persistent-403 adapter failure fails closed (bounded retries, visible error)
        sys.path.insert(0, str(ROOT / "tests"))
        from fake_drive import FakeDriveServer, MemoryKeyring  # noqa: E402

        MemoryKeyring().install()
        srv2 = FakeDriveServer().start()
        try:
            srv2.fail_mode = "403_forever"
            from folderchat import drive

            store = drive.TokenStore("neg@example.com")
            store.store("ya29.stale-access-token", "1//fixture-refresh-token")
            sleeps: list[float] = []
            client = drive.DriveClient(store, "neg@example.com", base_url=srv2.url,
                                       token_uri=f"{srv2.url}/o/oauth2/token",
                                       sleeper=sleeps.append, max_retries=4)
            try:
                client.list_files()
                control("persistent 403: raises DriveError", "True", "False")
            except drive.DriveError:
                control("persistent 403: raises DriveError", "True", "True")
                control("persistent 403: bounded retries (4 backoffs)", "4", str(len(sleeps)))
        finally:
            srv2.stop()

    print(f"-- negative controls: {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
