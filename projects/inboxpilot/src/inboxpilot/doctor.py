"""`inboxpilot doctor`: offline integrity checks (A01).

Verifies what the app depends on and fails closed with the exact numbers: the store
opens with FTS5, the manifest resolves, and every pinned role model matches its
size AND sha256 byte-for-byte (streamed, never buffered whole). All checks run with
no network (tests pin this with a socket guard).
"""
from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from typing import Any

from inboxpilot.config import default_db, load_manifest


def _sha256_file(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as f:
        while True:
            block = f.read(1 << 20)
            if not block:
                break
            h.update(block)
            size += len(block)
    return h.hexdigest(), size


def run_doctor(db_path: Path | str | None = None, model_dir: Path | str | None = None,
               manifest: dict[str, Any] | None = None) -> tuple[int, list[str]]:
    lines: list[str] = []
    ok = True

    # 1. FTS5 available in the runtime sqlite
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(a)")
        conn.close()
        lines.append("[ok] sqlite FTS5 available")
    except sqlite3.OperationalError as err:
        ok = False
        lines.append(f"[FAIL] sqlite FTS5 unavailable: {err}")

    # 2. the store (if the user has imported mail yet)
    db = Path(db_path) if db_path else default_db()
    if db.is_file():
        try:
            from inboxpilot.store import Store

            n, t = Store(db).counts()
            lines.append(f"[ok] store: {n} messages in {t} threads at {db}")
        except Exception as err:  # noqa: BLE001 - report, never crash
            ok = False
            lines.append(f"[FAIL] store unreadable at {db}: {err}")
    else:
        lines.append(f"[info] no store yet at {db} (import an mbox first)")

    # 3. the manifest and every pinned role model: size + sha256, byte-for-byte
    try:
        m = manifest or load_manifest()
    except Exception as err:  # noqa: BLE001
        return 1, lines + [f"[FAIL] manifest unreadable: {err}"]
    lines.append(f"[ok] manifest: default triage engine = {m.get('default_engine', 'rules')} "
                 f"(set by the S0 bench; see docs/evidence/S0/model_selection.md)")
    from inboxpilot.config import model_dir as default_model_dir

    mdir = Path(model_dir) if model_dir else default_model_dir()
    for role, entry in (m.get("roles") or {}).items():
        if not entry.get("file"):
            continue
        p = mdir / str(entry["file"])
        want_sha = str(entry["sha256"])
        want_size = int(entry["size_bytes"])
        if not p.is_file():
            ok = False
            lines.append(f"[FAIL] {role} model {entry.get('name', entry['file'])}: file missing at {p} "
                         f"(sha256 {want_sha}; run scripts/setup.sh)")
            continue
        got_size = p.stat().st_size
        if got_size != want_size:
            ok = False
            lines.append(f"[FAIL] {role} model {entry.get('name', entry['file'])}: size mismatch - "
                         f"want {want_size} bytes (sha256 {want_sha[:16]}...), got {got_size}")
            continue
        got_sha, _ = _sha256_file(p)
        if got_sha != want_sha:
            ok = False
            lines.append(f"[FAIL] {role} model {entry.get('name', entry['file'])}: sha256 mismatch - "
                         f"want {want_sha}, got {got_sha}")
        else:
            lines.append(f"[ok] {role} model {entry.get('name', entry['file'])}: size + sha256 VERIFIED "
                         f"({got_size} bytes, {got_sha[:16]}...)")
    return (0 if ok else 1), lines
