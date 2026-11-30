"""The folderchat command line: add / ask / doctor (S0 surface)."""
from __future__ import annotations

import argparse
import hashlib
import sys
from typing import Any

VERSION = "0.1.0"


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="folderchat",
        description="Ask a local folder, get cited answers (or an honest 'not found').")
    p.add_argument("--version", action="version", version=f"folderchat {VERSION}")
    sub = p.add_subparsers(dest="cmd")

    add = sub.add_parser("add", help="index a folder (supported: PDF, DOCX, Markdown, TXT, HTML)")
    add.add_argument("folder", help="path to the folder to index")

    ask = sub.add_parser("ask", help="ask a question of everything indexed so far")
    ask.add_argument("question")
    ask.add_argument("--mode", choices=["auto", "slm", "passages"], default="auto",
                     help="answer mode: auto (the measured default), slm, or passages (BM25)")

    serve = sub.add_parser(
        "serve", help="serve the local web UI (localhost by default; --lan for phone access)")
    serve.add_argument("--host", default=None,
                       help="bind address (default: 127.0.0.1; 0.0.0.0 with --lan)")
    serve.add_argument("--port", type=int, default=None,
                       help="port (default: 8321)")
    serve.add_argument("--lan", action="store_true",
                       help="phone access on the same Wi-Fi: prints a QR code carrying a "
                            "one-time token; requests without the token are refused")

    drive = sub.add_parser(
        "drive", help="Google Drive sources: the synced Drive for desktop folder by default "
                      "(zero setup), or an optional read-only direct connection")
    dsub = drive.add_subparsers(dest="drive_cmd")
    d_add = dsub.add_parser("add", help="add the synced Drive for desktop folder (auto-detected "
                                         "at its default location when no path is given)")
    d_add.add_argument("folder", nargs="?", default=None,
                       help="path to the mirrored Google Drive folder (e.g. "
                            "~/Library/CloudStorage/GoogleDrive-<account>)")
    d_detect = dsub.add_parser("detect", help="show the default synced Drive folder locations")
    d_detect.add_argument("--home", default=None, help="look under this home directory")
    dsub.add_parser("sync", help="incremental sync of every Drive source "
                                 "(edits, moves, new and vanished files)")
    dsub.add_parser("status", help="every Drive source with its sync status")
    dsub.add_parser("connect", help="sign in to Google Drive directly (read-only, optional; "
                                     "needs the owner's OAuth client config)")

    reset = sub.add_parser("reset", help="clear everything the app has stored: the index, "
                                         "phone uploads, temp files and every Drive token")
    reset.add_argument("--yes", action="store_true",
                       help="do not ask for confirmation (non-interactive use)")
    reset.add_argument("--models", action="store_true",
                       help="also delete the downloaded model files")

    sub.add_parser("languages", help="list the configured languages, their measured eval "
                                     "verdicts and which are enabled (config/languages.yaml)")
    sub.add_parser("doctor", help="verify the installation: models, data dir, index")
    return p


def _doctor() -> int:
    """Offline self-check. Never touches the network: verifies the pinned model files
    byte-for-byte (sha256) and the data dir's writability."""
    from folderchat.config import data_dir, load_manifest, models_dir

    problems: list[str] = []
    manifest = load_manifest()
    mdir = models_dir()
    print("folderchat doctor")
    print(f"  python: {sys.version.split()[0]}")
    verified_count = 0
    for role, entry in manifest.get("roles", {}).items():
        if entry.get("url") is None and entry.get("files") is None:
            print(f"  [{role}] no download needed (mode/baseline)")
            continue
        if "files" in entry:
            base = mdir / entry["repo"].split("/")[-1]
            role_ok = True
            for f in entry["files"]:
                p = base / f["path"]
                if not p.is_file():
                    problems.append(f"{role}: missing {f['path']}")
                    role_ok = False
                    continue
                if p.stat().st_size != int(f["size_bytes"]) or _sha(p) != f["sha256"]:
                    problems.append(f"{role}: {f['path']} failed sha256/size verification")
                    role_ok = False
            if role_ok:
                verified_count += 1
                print(f"  [{role}] {entry['repo']} @ {entry.get('revision', '?')[:12]} — verified "
                      f"({len(entry['files'])} files, sha256+size)")
        elif entry.get("url"):
            p = mdir / entry["file"]
            if not p.is_file():
                problems.append(f"{role}: missing model file {entry['file']}")
            elif p.stat().st_size != int(entry["size_bytes"]) or _sha(p) != entry["sha256"]:
                problems.append(f"{role}: {entry['file']} failed sha256/size verification")
            else:
                verified_count += 1
                print(f"  [{role}] {entry['repo']} @ {entry.get('revision', '?')[:12]} — verified "
                      f"({entry['license']}, {int(entry['size_bytes']) / 1e6:.0f} MB)")
        patch = entry.get("patch")
        if patch:
            pp = mdir / patch["output_file"]
            if not pp.is_file():
                problems.append(f"{role}: missing patched artifact {patch['output_file']}")
            elif _sha(pp) != patch["sha256"] or pp.stat().st_size != int(patch["size_bytes"]):
                problems.append(f"{role}: patched artifact {patch['output_file']} failed verification")
            else:
                print(f"  [{role}] patched artifact {patch['output_file']} — verified "
                      f"({patch['op']}; see scripts/model_manifest.json)")
    print(f"  pinned models: {verified_count} role(s) verified")
    try:
        d = data_dir()
        probe = d / ".doctor-probe"
        probe.write_text("ok")
        probe.unlink()
        print(f"  data dir: {d} — writable")
    except Exception as e:  # noqa: BLE001
        problems.append(f"data dir not writable: {e}")
    default_mode = manifest.get("default_mode", "slm")
    suffix = "" if default_mode == "slm" else \
        " (the SLM lost the measured fight to the BM25 baseline; numbers in docs/evidence/)"
    print(f"  default answer mode: {default_mode}{suffix}")
    try:
        from folderchat.config import load_languages

        langs = load_languages()
        enabled = ", ".join(f"{c} ({e['name']})" for c, e in sorted(langs.languages.items())
                            if e["enabled"])
        refused = ", ".join(f"{c}" for c, e in sorted(langs.languages.items()) if not e["enabled"])
        line = f"  languages enabled: {enabled}"
        if refused:
            line += f"; configured but UNSUPPORTED_LANGUAGE (keyword results only): {refused}"
        print(line)
    except Exception as e:  # noqa: BLE001 — doctor reports, never crashes
        problems.append(f"languages config refused: {e}")
    if problems:
        for p_ in problems:
            print(f"  PROBLEM: {p_}")
        print("doctor: FAIL")
        return 1
    print("doctor: OK")
    return 0


def _sha(path: Any) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(1 << 20)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def _ask(question: str, mode: str) -> int:
    from folderchat.baseline import passages_answer
    from folderchat.config import data_dir, load_languages, load_limits, load_manifest
    from folderchat.langs import language_gate
    from folderchat.retrieve import retrieve

    limits = load_limits()
    if len(question) > limits.max_question_chars:
        print(f"Question too long: {len(question)} > {limits.max_question_chars} characters.", file=sys.stderr)
        return 2
    # A17: the language gate runs before any answer is attempted. An enabled
    # language answers normally; anything else gets the clear
    # UNSUPPORTED_LANGUAGE notice and keyword results — the pinned model is
    # never silently attempted for a language it has not been measured in.
    gate = language_gate(question, load_languages())
    if not gate.supported:
        print(gate.notice)
        print("(unsupported language: the answer mode was forced to keyword results — "
              "no generated answer was attempted)")
        mode = "passages"
    manifest = load_manifest()
    effective = mode
    if mode == "auto":
        effective = manifest.get("default_mode", "slm")
    hits = retrieve(question, k=limits.retrieve_top_k, mode="hybrid", data_dir=data_dir())
    if not hits:
        print("No sources have been indexed yet. Run: folderchat add <folder>")
        return 1

    if effective == "slm":
        entry = manifest["roles"].get("answer")
        if entry is None or entry.get("url") is None:
            effective = "passages"
        else:
            from folderchat.answer import AnswerEngine
            from folderchat.config import resolve_model_path

            engine = AnswerEngine(manifest, resolve_model_path(entry),
                                  timeout_s=limits.answer_timeout_s, max_tokens=limits.answer_max_tokens,
                                  reserved_answer_tokens=limits.reserved_answer_tokens)
            try:
                result = engine.ask(question, hits[: limits.prompt_source_count])
            finally:
                engine.close()
            return _print_result(result, limits)

    pa = passages_answer(question, hits)
    print("Key passages:")
    for s in pa["key_sentences"]:
        print(f"  - {s}")
    print("Closest passages:")
    for i, p in enumerate(pa["passages"], 1):
        loc = _loc(p)
        print(f"  [{i}] {loc}")
        print(f"      {p['text'][:240]}")
    print("(passage mode: keyword search + best passages; no generated answer)")
    return 0


def _languages() -> int:
    """`folderchat languages` (A17): every configured language, its measured eval
    verdict and whether the app answers in it — the user-visible surface of
    'adding a language to config/languages.yaml'."""
    from folderchat.config import load_languages

    langs = load_languages()
    print(f"default language: {langs.default} ({langs.languages[langs.default]['name']}) — "
          "questions with no detectable language are answered in it")
    print("configured languages (eval verdicts are measured — see each language's evidence):")
    for code in sorted(langs.languages):
        entry = langs.languages[code]
        ev = entry["eval"]
        if entry["enabled"]:
            state = "enabled — questions in it are answered"
        else:
            state = "UNSUPPORTED_LANGUAGE — keyword results only"
        print(f"  {code}  {entry['name']}: eval {ev['verdict']} "
              f"({ev['evidence']}), {state}")
    return 0


def _loc(p: dict[str, Any]) -> str:
    where = p.get("file") or "?"
    if p.get("page") is not None:
        where += f", p. {p['page']}"
    elif p.get("heading"):
        where += f" — {p['heading']}"
    return where


def _print_result(result: Any, limits: Any) -> int:
    if result.not_found:
        print("Not found in your documents.")
        if result.fallback_notice:
            print(result.fallback_notice)
        print("Closest passages:")
        for i, p in enumerate(result.closest_passages, 1):
            print(f"  [{i}] {_loc(p)}")
            print(f"      {p['text'][:240]}")
        return 0
    print(result.answer_text)
    if result.notice:
        print(f"Note: {result.notice}")
    if result.unsupported_claims:
        for c in result.unsupported_claims:
            print(f"Unsupported claim removed: {c}")
    print("Sources:")
    for c in result.citations:
        print(f"  [{c['n']}] {_loc(c)} — \"{c['quote']}\"")
    return 0


# --------------------------------------------------------------------------- S2: Drive

def _drive(args: Any) -> int:
    """The `folderchat drive …` surface (S2): synced folder by default, direct
    connection optional, respect sharing."""
    import pathlib

    from folderchat import drive

    if args.drive_cmd == "detect":
        home = pathlib.Path(args.home) if args.home else None
        found = drive.detect_synced_drive_folders(home)
        if not found:
            print("no synced Google Drive folder found at the default locations "
                  "(macOS: ~/Library/CloudStorage/GoogleDrive-*; Windows: the Drive for "
                  "desktop drive letter). Add it by hand: folderchat drive add <folder>")
            return 0
        for p in found:
            print(p)
        return 0

    if args.drive_cmd == "add":
        from folderchat.config import data_dir, load_limits

        folder = args.folder
        if folder is None:
            found = drive.detect_synced_drive_folders()
            if not found:
                print("no synced Google Drive folder found at the default locations "
                      "(macOS: ~/Library/CloudStorage/GoogleDrive-*; Windows: the Drive "
                      "for desktop drive letter). Pass the folder path explicitly: "
                      "folderchat drive add <folder> (Drive for desktop mirrors My "
                      "Drive into a normal folder).")
                print("add failed: no synced Google Drive folder found", file=sys.stderr)
                return 1
            folder = str(found[0])
            if len(found) > 1:
                print(f"multiple synced folders detected; using {folder} "
                      "(pass a path to choose another)")
        limits = load_limits()
        conn = None
        try:
            from folderchat import db
            from folderchat.embedder import load_embedder

            embedder = load_embedder()
            conn = db.open_db(data_dir(), dim=embedder.dim)
            report = drive.add_synced_source(conn, embedder, pathlib.Path(folder), limits)
        except drive.AddError as e:
            print(f"add failed: {e}", file=sys.stderr)
            return 1
        finally:
            if conn is not None:
                conn.close()
        print(f"Added {drive.SYNCED_DISPLAY}: {report.source_path}")
        indexed, listed, chunks = _drive_counts(report.source_path)
        print(f"Indexed {indexed} files ({chunks} chunks).")
        if report.skipped:
            print(f"Listed, not indexed ({len(report.skipped)}):")
            for rel, reason in report.skipped:
                print(f"  {rel} — {reason}")
        print("Next: folderchat ask — or folderchat drive sync after Drive syncs changes.")
        return 0

    if args.drive_cmd == "sync":
        return _drive_sync_all()

    if args.drive_cmd == "status":
        return _drive_status()

    if args.drive_cmd == "connect":
        try:
            account = drive.run_connect_flow(None)
        except drive.DriveUnavailable as e:
            print(str(e), file=sys.stderr)
            return 2
        print(f"Google Drive connected directly as {account} (read-only). "
              "Run folderchat drive sync to index.")
        return 0

    _build_parser().error("drive: a subcommand is required (add, detect, sync, status, connect)")
    return 2


def _drive_counts(source_path: str) -> tuple[int, int, int]:
    import sqlite3

    from folderchat.config import data_dir

    db_file = data_dir() / "index.db"
    if not db_file.is_file():
        return 0, 0, 0
    conn = sqlite3.connect(db_file)
    try:
        row = conn.execute(
            "SELECT (SELECT COUNT(*) FROM files f JOIN sources s ON f.source_id=s.id "
            "WHERE s.path=? AND f.status='indexed'), "
            "(SELECT COUNT(*) FROM files f JOIN sources s ON f.source_id=s.id "
            "WHERE s.path=? AND f.status='listed'), "
            "(SELECT COUNT(*) FROM chunks c JOIN files f ON c.file_id=f.id "
            "JOIN sources s ON f.source_id=s.id WHERE s.path=?)",
            (source_path, source_path, source_path)).fetchone()
        return int(row[0]), int(row[1]), int(row[2])
    finally:
        conn.close()


def _drive_rows() -> list[tuple[int, str, str, int, int, int, str | None]]:
    import sqlite3

    from folderchat.config import data_dir

    db_file = data_dir() / "index.db"
    if not db_file.is_file():
        return []
    conn = sqlite3.connect(db_file)
    try:
        return [(int(r[0]), str(r[1]), str(r[2]), int(r[3]), int(r[4]), int(r[5]),
                 str(r[6]) if r[6] else None)
                for r in conn.execute(
                    "SELECT id, kind, path, file_count, skipped_count, chunk_count, synced_at "
                    "FROM sources WHERE kind IN ('drive_synced','drive_direct') "
                    "ORDER BY id").fetchall()]
    finally:
        conn.close()


def _drive_status() -> int:
    from folderchat import drive

    rows = _drive_rows()
    if not rows:
        print("No Drive sources. Add the synced Drive for desktop folder: "
              "folderchat drive add")
        return 0
    for _sid, kind, path, files, listed, chunks, synced_at in rows:
        display = drive.SYNCED_DISPLAY if kind == "drive_synced" else drive.DIRECT_DISPLAY
        when = f"last synced {synced_at}" if synced_at else "never synced"
        print(f"{display} — {path}: {files} files ({listed} listed), {chunks} chunks, {when}")
    return 0


def _drive_sync_all() -> int:
    import pathlib

    from folderchat import db, drive
    from folderchat.config import data_dir, load_limits

    rows = _drive_rows()
    if not rows:
        print("no Drive sources configured — nothing to sync "
              "(add the synced folder first: folderchat drive add)")
        return 0
    limits = load_limits()
    conn = db.open_db(data_dir())
    failed = 0
    try:
        embedder: Any = None
        for sid, kind, path, _f, _l, _c, _s in rows:
            display = drive.SYNCED_DISPLAY if kind == "drive_synced" else drive.DIRECT_DISPLAY
            try:
                if kind == "drive_synced":
                    report = drive.sync_synced_source(conn, embedder, sid,
                                                      pathlib.Path(path), limits)
                else:
                    account = path.removeprefix("drive://")
                    store = drive.TokenStore(account)
                    if store.get() is None:
                        print(f"{display}: token missing — run folderchat drive connect "
                              "(the synced folder needs no sign-in)")
                        failed += 1
                        continue
                    client = drive.DriveClient(store, account)
                    report = drive.sync_direct_source(conn, embedder, client, limits, data_dir())
                print(f"{display}: {report.counts_line()}")
                for rel, reason in report.skipped:
                    print(f"  listed {rel} — {reason}")
            except (drive.DriveError, drive.DriveUnavailable) as e:
                print(f"{display}: sync failed — {e}", file=sys.stderr)
                failed += 1
    finally:
        conn.close()
    return 1 if failed else 0


def _reset(args: Any) -> int:
    """A23: clear everything the app has stored (index, uploads, temp files,
    keyring tokens); keep model files unless --models."""
    from folderchat import drive

    will_delete = ["the whole index (every source, chunk and embedding)",
                   "all phone uploads",
                   "temp files",
                   "every stored Google Drive token (OS keyring included)"]
    keep = "Model files will be kept." if not args.models else \
        "Model files will be DELETED too (--models)."
    print("folderchat reset will delete:")
    for item in will_delete:
        print(f"  - {item}")
    print(f"  {keep}")
    if not args.yes:
        try:
            answer = input("Type 'yes' to confirm: ").strip().lower()
        except EOFError:
            answer = ""
        if answer != "yes":
            print("aborted — nothing was deleted.")
            return 0
    drive.reset_everything(models=bool(args.models))
    print("folderchat reset: cleared the index, all phone uploads, temp files and every "
          "stored Google Drive token.")
    print(keep)
    return 0


def main(argv: list[str] | None = None) -> int:
    from folderchat.config import ConfigError

    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.cmd is None:
        parser.print_help()
        return 0
    try:
        if args.cmd == "doctor":
            return _doctor()
        if args.cmd == "add":
            from folderchat.config import data_dir, load_limits
            from folderchat.indexer import AddError, add_source

            try:
                report = add_source(args.folder, load_limits(), data_dir=data_dir())
            except AddError as e:
                print(f"add failed: {e}", file=sys.stderr)
                return 1
            print(report.summary())
            return 0
        if args.cmd == "ask":
            return _ask(args.question, args.mode)
        if args.cmd == "serve":
            from folderchat.serve import run_serve

            run_serve(args.host, args.port, args.lan)
            return 0
        if args.cmd == "drive":
            return _drive(args)
        if args.cmd == "languages":
            return _languages()
        if args.cmd == "reset":
            return _reset(args)
    except ConfigError as e:
        print(f"configuration refused at startup: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 — the CLI fails closed with a visible reason
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
