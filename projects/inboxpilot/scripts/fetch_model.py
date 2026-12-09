#!/usr/bin/env python3
"""Fetch and verify the pinned model artifacts (stdlib only - runs before/independent of deps).

Reads scripts/model_manifest.json (the single source of truth) and downloads into the
gitignored .cache/models/. Every artifact is verified: size AND sha256 must match the
manifest. Idempotent: an already-verified artifact is not re-downloaded.

Range-resume across attempts (the postclip fetch_model lessons): fresh multi-hundred-MB
downloads get cut mid-stream under host rate limiting, so each retry resumes from the
bytes already on disk instead of restarting, and the sha256 hash state resumes with
them. The artifact is never buffered whole in memory - it streams to disk in 1 MiB
chunks.

Usage:
  python3 scripts/fetch_model.py                     # every 'roles' entry (what the app ships)
  python3 scripts/fetch_model.py --candidate NAME   # also fetch candidates[NAME] (host bench)
  python3 scripts/fetch_model.py --all-candidates   # every model candidate (the full S0 bench set)
  python3 scripts/fetch_model.py --list
Exit 0 = all requested artifacts verified present; 1 = failure after retries.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MODELS_DIR = ROOT / ".cache" / "models"
MANIFEST_PATH = HERE / "model_manifest.json"

MAX_ATTEMPTS = 6
BACKOFF_S = [5, 15, 45, 90, 180]
CHUNK = 1 << 20


def load_manifest() -> dict:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def sha256_and_size(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as f:
        while True:
            block = f.read(CHUNK * 8)
            if not block:
                break
            h.update(block)
            size += len(block)
    return h.hexdigest(), size


def fetch_verified(url: str, target: Path, sha256: str, size_bytes: int) -> bool:
    """Download url -> target with range-resume retries; verify size+sha256. True on success."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        got_hash, got_size = sha256_and_size(target)
        if got_hash == sha256 and got_size == size_bytes:
            print(f"fetch_model: {target.name} already present and VERIFIED")
            return True
        print(f"fetch_model: {target.name} present but does NOT match the manifest - re-downloading")
        target.unlink()

    tmp = target.with_suffix(target.suffix + ".part")
    print(f"fetch_model: downloading {url}")
    print(f"fetch_model: expecting size={size_bytes} sha256={sha256}")
    hash_obj = hashlib.sha256()
    bytes_so_far = tmp.stat().st_size if tmp.exists() else 0
    if bytes_so_far:
        with tmp.open("rb") as f:
            while True:
                block = f.read(CHUNK * 8)
                if not block:
                    break
                hash_obj.update(block)
        print(f"fetch_model: resuming from existing .part ({bytes_so_far} bytes)")

    last_err: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            headers = {"User-Agent": "inboxpilot-setup/1.0"}
            if bytes_so_far > 0:
                headers["Range"] = f"bytes={bytes_so_far}-"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=90) as res:
                status = res.status
                if bytes_so_far > 0 and status == 200:
                    # Host ignored the range header: restart cleanly from byte 0.
                    tmp.unlink(missing_ok=True)
                    hash_obj = hashlib.sha256()
                    bytes_so_far = 0
                mode = "ab" if (bytes_so_far > 0 and status in (206, 200)) else "wb"
                if status == 200 and bytes_so_far == 0:
                    mode = "wb"
                with tmp.open(mode) as out:
                    while True:
                        block = res.read(CHUNK)
                        if not block:
                            break
                        out.write(block)
                        hash_obj.update(block)
                        bytes_so_far += len(block)
                        if bytes_so_far % (CHUNK * 256) < CHUNK:
                            print(f"fetch_model: {target.name} {bytes_so_far}/{size_bytes} bytes", flush=True)
            got_size = tmp.stat().st_size
            got_hash = hash_obj.hexdigest()
            if got_size != size_bytes or got_hash != sha256:
                raise ValueError(
                    f"artifact mismatch after download: size {got_size} (want {size_bytes}), "
                    f"sha256 {got_hash} (want {sha256})")
            tmp.replace(target)
            print(f"fetch_model: {target.name} VERIFIED (size + sha256)")
            return True
        except Exception as err:  # noqa: BLE001 - retry any transport/verification error
            last_err = err
            print(f"fetch_model: attempt {attempt}/{MAX_ATTEMPTS} failed: {err}", flush=True)
            if attempt < MAX_ATTEMPTS:
                pause = BACKOFF_S[min(attempt - 1, len(BACKOFF_S) - 1)]
                print(f"fetch_model: retrying in {pause}s (range-resume from {bytes_so_far} bytes)")
                time.sleep(pause)
    print(f"fetch_model: FAILED to fetch+verify {target.name}: {last_err}", file=sys.stderr)
    return False


def entries_to_fetch(manifest: dict, candidate: str | None, all_candidates: bool) -> list[tuple[str, dict]]:
    wanted: list[tuple[str, dict]] = []
    for role, entry in manifest.get("roles", {}).items():
        if entry.get("url"):
            wanted.append((role, entry))
    for name, entry in manifest.get("candidates", {}).items():
        if not entry.get("url"):
            continue
        is_role_file = any(r.get("file") == entry.get("file") for r in manifest.get("roles", {}).values())
        if all_candidates or (candidate == name) or is_role_file:
            if not any(w[1].get("file") == entry.get("file") for w in wanted):
                wanted.append((name, entry))
    return wanted


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", help="also fetch this candidates[] entry (host bench)")
    parser.add_argument("--all-candidates", action="store_true", help="fetch every model candidate")
    parser.add_argument("--list", action="store_true", help="list manifest artifacts and verification state")
    args = parser.parse_args()

    manifest = load_manifest()
    wanted = entries_to_fetch(manifest, args.candidate, args.all_candidates)

    if args.list:
        for name, entry in wanted:
            target = MODELS_DIR / entry["file"]
            state = "MISSING"
            if target.is_file():
                got_hash, got_size = sha256_and_size(target)
                state = "VERIFIED" if (got_hash == entry["sha256"] and got_size == entry["size_bytes"]) else "MISMATCH"
            print(f"{name:24s} {entry['file']}  {state}")
        return 0

    ok = True
    for _, entry in wanted:
        target = MODELS_DIR / entry["file"]
        if not fetch_verified(entry["url"], target, entry["sha256"], entry["size_bytes"]):
            ok = False
        # I158: multi-file roles (the NLI cross-encoder ships model + tokenizer +
        # config; every aux file is verified exactly like the main artifact)
        for fname, sub in (entry.get("files") or {}).items():
            if not fetch_verified(sub["url"], MODELS_DIR / fname,
                                 sub["sha256"], sub["size_bytes"]):
                ok = False
    if not ok:
        return 1
    print("fetch_model: all requested artifacts verified present")
    return 0


if __name__ == "__main__":
    sys.exit(main())
