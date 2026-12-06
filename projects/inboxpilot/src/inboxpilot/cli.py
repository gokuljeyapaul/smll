"""The inboxpilot CLI (S0 surface): import, triage, doctor.

The slice's observable result: `inboxpilot import fixtures/mailboxes/demo.mbox &&
inboxpilot triage` prints each thread's bucket and reason from the
measured-and-chosen local engine. Exit codes: 0 ok, 1 refusal/error, 2 usage.
Everything runs offline (tests pin this with a socket guard).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from inboxpilot import __version__
from inboxpilot.config import DEFAULT_TIMEOUT_PER_THREAD_S, default_db
from inboxpilot.triage.engine import TriageReport, triage_db

BUCKET_ORDER = ("needs_reply", "action", "waiting", "fyi", "newsletter", "promotion")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="inboxpilot",
        description="Local email triage with a small on-CPU model - never sends, "
                    "every mailbox effect waits for approval.")
    parser.add_argument("--version", action="version", version=f"inboxpilot {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="command")

    p_import = sub.add_parser("import", help="import, thread and store an .mbox export")
    p_import.add_argument("mbox", help="path to a unix .mbox file")
    p_import.add_argument("--db", default=None, help="store path (default: the data dir's db)")

    p_triage = sub.add_parser("triage", help="print each thread's bucket and reason")
    p_triage.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_triage.add_argument("--engine", choices=["default", "slm", "rules"], default="default",
                          help="triage engine (default: the manifest's measured decision)")
    p_triage.add_argument("--limit", type=int, default=None, help="only triage the first N threads")
    p_triage.add_argument("--json", action="store_true", help="emit the report as JSON only")
    p_triage.add_argument("--timeout-per-thread", type=float, default=DEFAULT_TIMEOUT_PER_THREAD_S,
                          help="wall-clock budget per SLM ask in seconds (fallback on timeout)")

    p_doctor = sub.add_parser("doctor", help="offline integrity check (store, manifest, models)")
    p_doctor.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_doctor.add_argument("--model-dir", default=None,
                          help="model cache dir (default: <project>/.cache/models)")
    return parser


def _report_dict(report: TriageReport) -> dict[str, Any]:
    return {
        "engine": report.engine,
        "n_threads": report.n_threads,
        "global_flag": report.global_flag,
        "threads": [
            {
                "thread_id": t.thread_id,
                "root_message_id": t.root_message_id,
                "subject": t.subject,
                "bucket": t.bucket,
                "reason": t.reason,
                "engine": t.engine,
                "flag": t.flag,
                "latency_s": t.latency_s,
            }
            for t in report.threads
        ],
    }


def _print_report(report: TriageReport) -> None:
    for i, t in enumerate(report.threads, start=1):
        flag = f"; {t.flag}" if t.flag else ""
        print(f"[{i:>3}] {t.subject} — {t.bucket} — {t.reason} ({t.engine}{flag})")
    counts: dict[str, int] = {}
    for t in report.threads:
        counts[t.bucket] = counts.get(t.bucket, 0) + 1
    summary = ", ".join(f"{b} {counts[b]}" for b in BUCKET_ORDER if b in counts)
    print(f"{report.n_threads} threads triaged ({summary}); engine={report.engine}")
    if report.global_flag:
        print(f"WARNING: {report.global_flag} - fell back to rules for every thread (visible, nothing dropped)",
              file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:  # --help/--version: argparse exits 0 on them
        return int(e.code or 0)
    if not args.command:
        parser.print_help()
        return 0

    if args.command == "import":
        from inboxpilot.mailparse import parse_mbox
        from inboxpilot.store import Store

        db = Path(args.db) if args.db else default_db()
        try:
            msgs = parse_mbox(args.mbox)
        except FileNotFoundError as err:
            print(f"error: {err}", file=sys.stderr)
            return 1
        store = Store(db)
        n_new, n_dup, n_threads = store.import_messages(msgs)
        n_total, _ = store.counts()
        print(f"Imported {n_total} messages ({n_new} new, {n_dup} duplicates) into {n_threads} threads.")
        return 0

    if args.command == "triage":
        db = Path(args.db) if args.db else default_db()
        if not Path(db).is_file():
            print(f"error: no messages to triage (no store at {db}) - run `inboxpilot import <mbox>` first",
                  file=sys.stderr)
            return 1
        from inboxpilot.store import Store

        n, _ = Store(db).counts()
        if n == 0:
            print("error: no messages to triage - run `inboxpilot import <mbox>` first", file=sys.stderr)
            return 1
        try:
            report = triage_db(db, engine=args.engine, limit=args.limit,
                               timeout_per_thread=args.timeout_per_thread)
        except Exception as err:  # noqa: BLE001 - report the exact refusal
            print(f"error: {err}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(_report_dict(report), indent=2))
        else:
            _print_report(report)
        return 0

    if args.command == "doctor":
        from inboxpilot.doctor import run_doctor

        rc, lines = run_doctor(db_path=args.db, model_dir=args.model_dir)
        for line in lines:
            print(line)
        return rc
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
