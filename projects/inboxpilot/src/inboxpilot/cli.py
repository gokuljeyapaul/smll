"""The inboxpilot CLI (S1 surface): import, triage, thread, summary, actions,
correct, draft, briefing, approvals, label, archive, approve, connect, sync,
serve, doctor.

The S1 slice's observable result: `inboxpilot thread <id>` shows a faithful
summary and extracted actions with dates; `inboxpilot correct <id> --bucket <b>`
changes later triage for that sender/topic. Exit codes: 0 ok, 1 refusal/error,
2 usage. Everything runs offline (tests pin this with a socket guard)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from inboxpilot import __version__
from inboxpilot.config import DEFAULT_TIMEOUT_PER_THREAD_S, OWNER_ADDR, default_db
from inboxpilot.triage.engine import TriageReport, triage_db
from inboxpilot.triage.schema import BUCKETS

BUCKET_ORDER = BUCKETS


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
    p_triage.add_argument("--engine", choices=["default", "slm", "rules", "cascade"],
                          default="default",
                          help="triage engine (default: the manifest's measured decision; "
                               "cascade: rules decide confident threads, the model sees the "
                               "low-confidence residue)")
    p_triage.add_argument("--limit", type=int, default=None, help="only triage the first N threads")
    p_triage.add_argument("--json", action="store_true", help="emit the report as JSON only")
    p_triage.add_argument("--timeout-per-thread", type=float, default=DEFAULT_TIMEOUT_PER_THREAD_S,
                          help="wall-clock budget per SLM ask in seconds (fallback on timeout)")

    p_thread = sub.add_parser("thread", help="show one thread: summary, actions and dates")
    p_thread.add_argument("thread_id", type=int, help="the store's thread id (1-based)")
    p_thread.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_thread.add_argument("--timeout-per-thread", type=float, default=DEFAULT_TIMEOUT_PER_THREAD_S,
                          help="wall-clock budget per SLM ask in seconds (fallback on timeout)")
    p_thread.add_argument("--json", action="store_true", help="emit the thread as JSON only")

    p_summary = sub.add_parser("summary", help="summarise threads (default engine: the measured one)")
    p_summary.add_argument("thread_id", type=int, nargs="?", default=None,
                           help="only this thread (default: every thread)")
    p_summary.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_summary.add_argument("--engine", choices=["default", "extractive", "slm", "rewrite"], default="default",
                           help="summary engine (default: the manifest's measured decision; "
                                "'rewrite' = #160 extract-then-rewrite)")
    p_summary.add_argument("--limit", type=int, default=None, help="only the first N threads")
    p_summary.add_argument("--timeout-per-thread", type=float, default=DEFAULT_TIMEOUT_PER_THREAD_S,
                           help="wall-clock budget per SLM ask in seconds (fallback on timeout)")
    p_summary.add_argument("--json", action="store_true", help="emit the report as JSON only")

    p_actions = sub.add_parser("actions", help="extract open actions/deadlines per thread")
    p_actions.add_argument("thread_id", type=int, nargs="?", default=None,
                           help="only this thread (default: every thread)")
    p_actions.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_actions.add_argument("--engine", choices=["default", "rules", "slm", "rewrite"], default="default",
                           help="actions engine (default: the manifest's measured S1 decision)")
    p_actions.add_argument("--limit", type=int, default=None, help="only the first N threads")
    p_actions.add_argument("--timeout-per-thread", type=float, default=DEFAULT_TIMEOUT_PER_THREAD_S,
                           help="wall-clock budget per SLM ask in seconds (fallback on timeout)")
    p_actions.add_argument("--json", action="store_true", help="emit the report as JSON only")

    p_correct = sub.add_parser("correct", help="correct a bucket; later triage for that sender/topic changes")
    p_correct.add_argument("thread_id", type=int, help="the store's thread id (1-based)")
    p_correct.add_argument("--bucket", required=True,
                           help=f"the corrected bucket, one of {', '.join(BUCKETS)}")
    p_correct.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_correct.add_argument("--key", choices=["sender", "topic"], default="sender",
                           help="what the correction applies to (default: the thread's sender)")
    p_correct.add_argument("--value", default=None,
                           help="the topic substring (required with --key topic)")

    p_draft = sub.add_parser(
        "draft", help="propose draft replies for needs-reply threads (approval-gated; never sends)")
    p_draft.add_argument("thread_id", type=int, nargs="?", default=None,
                         help="only this thread (it must be needs-reply)")
    p_draft.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_draft.add_argument("--engine", choices=["default", "templates", "slm", "rewrite"], default="default",
                         help="draft engine (default: the manifest's measured S2 decision)")
    p_draft.add_argument("--text-file", default=None,
                         help="replace the draft body for the thread (the user's edit)")
    p_draft.add_argument("--limit", type=int, default=None, help="only the first N threads")
    p_draft.add_argument("--timeout-per-thread", type=float, default=DEFAULT_TIMEOUT_PER_THREAD_S,
                         help="wall-clock budget per SLM ask in seconds (fallback on timeout)")
    p_draft.add_argument("--json", action="store_true", help="emit the report as JSON only")

    p_approvals = sub.add_parser("approvals", help="list proposed actions with their exact previews")
    p_approvals.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_approvals.add_argument("--json", action="store_true", help="emit the list as JSON only")

    p_label = sub.add_parser("label", help="propose labelling a thread (approval-gated; "
                                          "nothing executes here)")
    p_label.add_argument("thread_id", type=int)
    p_label.add_argument("--label", default="needs-a-reply",
                         help="the label to propose (default: needs-a-reply)")
    p_label.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_label.add_argument("--json", action="store_true", help="emit the proposal as JSON only")

    p_archive = sub.add_parser("archive", help="propose archiving a thread (approval-gated; "
                                              "nothing executes here)")
    p_archive.add_argument("thread_id", type=int)
    p_archive.add_argument("--folder", default="Archive", help="the archive folder")
    p_archive.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_archive.add_argument("--json", action="store_true", help="emit the proposal as JSON only")


    p_briefing = sub.add_parser(
        "briefing", help="the daily briefing: needs-reply, deadlines, waiting-on "
                         "(read-only; never sends)")
    p_briefing.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_briefing.add_argument("--json", action="store_true", help="emit the briefing as JSON only")


    p_approve = sub.add_parser("approve", help="approve proposed actions (individually or --all) and "
                                              "execute them - never sends")
    p_approve.add_argument("ids", type=int, nargs="*", default=[], help="proposal ids to approve")
    p_approve.add_argument("--all", action="store_true",
                           help="approve every OPEN proposal (the reviewed batch)")
    p_approve.add_argument("--dry-run", action="store_true",
                           help="show the exact IMAP operation for each item; touch nothing")
    p_approve.add_argument("--db", default=None, help="store path (default: the data dir's db)")

    p_serve = sub.add_parser("serve", help="run the approval UI (FastAPI + HTMX; never sends)")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--db", default=None, help="store path (default: the data dir's db)")

    p_connect = sub.add_parser("connect", help="verify and record a mailbox (IMAP app "
                                               "password via the OS keyring; never sends)")
    p_connect.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_connect.add_argument("--host", default=None, help="IMAP host (default: INBOXPILOT_IMAP_HOST)")
    p_connect.add_argument("--port", type=int, default=None, help="IMAP port (default: 993)")
    p_connect.add_argument("--user", default=None, help="mailbox user (default: INBOXPILOT_IMAP_USER)")
    p_connect.add_argument("--ssl", choices=["0", "1"], default=None, help="TLS (default: on)")
    p_connect.add_argument("--folders", default=None,
                           help="folders to sync, comma-separated (default: INBOX; UC01)")
    p_connect.add_argument("--no-keyring", action="store_true",
                           help="headless/testing path: keep the password in "
                                 "INBOXPILOT_IMAP_PASSWORD instead of the OS keyring")
    p_connect.add_argument("--retry-attempts", type=int, default=3,
                           help="bounded connect retries (default: 3, then fail closed)")
    p_connect.add_argument("--retry-delay", type=float, default=1.0, help="first retry delay")

    p_sync = sub.add_parser("sync", help="sync the connected mailbox incrementally and "
                                        "triage what arrives (reads never mark seen)")
    p_sync.add_argument("--db", default=None, help="store path (default: the data dir's db)")
    p_sync.add_argument("--folders", action="append", default=None,
                        help="folder to sync (repeatable; default: the connected choice)")
    p_sync.add_argument("--source", choices=["imap", "gmail"], default="imap",
                        help="mailbox source (default: imap; gmail is D3's optional path)")
    p_sync.add_argument("--page-size", type=int, default=10, help="UID FETCH batch size")
    p_sync.add_argument("--retry-attempts", type=int, default=3,
                        help="bounded connect retries (default: 3, then fail closed)")
    p_sync.add_argument("--retry-delay", type=float, default=1.0, help="first retry delay")
    p_sync.add_argument("--json", action="store_true", help="emit the sync report as JSON only")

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
                "language": t.language,
                "language_unsupported": t.language_unsupported,
                "language_notice": t.language_notice,
            }
            for t in report.threads
        ],
    }


def _summary_dict(report: Any) -> dict[str, Any]:
    return {
        "engine": report.engine,
        "n_threads": report.n_threads,
        "global_flag": report.global_flag,
        "threads": [
            {
                "thread_id": s.thread_id,
                "root_message_id": s.root_message_id,
                "subject": s.subject,
                "summary": s.summary,
                "engine": s.engine,
                "flag": s.flag,
                "latency_s": s.latency_s,
            }
            for s in report.threads
        ],
    }


def _actions_dict(report: Any) -> dict[str, Any]:
    return {
        "engine": report.engine,
        "n_threads": report.n_threads,
        "global_flag": report.global_flag,
        "threads": [
            {
                "thread_id": a.thread_id,
                "root_message_id": a.root_message_id,
                "subject": a.subject,
                "actions": a.actions,
                "engine": a.engine,
                "flag": a.flag,
                "latency_s": a.latency_s,
            }
            for a in report.threads
        ],
    }


def _print_report(report: TriageReport) -> None:
    for i, t in enumerate(report.threads, start=1):
        flag = f"; {t.flag}" if t.flag else ""
        lang_note = ""
        if t.language_unsupported:
            lang_note = f" [language {t.language}: UNSUPPORTED_LANGUAGE]"
        print(f"[{i:>3}] {t.subject} — {t.bucket} — {t.reason} ({t.engine}{flag}){lang_note}")
    counts: dict[str, int] = {}
    for t in report.threads:
        counts[t.bucket] = counts.get(t.bucket, 0) + 1
    summary = ", ".join(f"{b} {counts[b]}" for b in BUCKET_ORDER if b in counts)
    print(f"{report.n_threads} threads triaged ({summary}); engine={report.engine}")
    if report.global_flag:
        print(f"WARNING: {report.global_flag} - fell back to rules for every thread (visible, nothing dropped)",
              file=sys.stderr)


def _print_flagged(engine: str, flag: str) -> str:
    return f"({engine}{'; ' + flag if flag else ''})"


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

    if args.command in ("summary", "actions"):
        db = Path(args.db) if args.db else default_db()
        if not Path(db).is_file():
            print(f"error: no messages to {args.command} (no store at {db}) - "
                  f"run `inboxpilot import <mbox>` first", file=sys.stderr)
            return 1
        from inboxpilot.store import Store

        n, _ = Store(db).counts()
        if n == 0:
            print(f"error: no messages to {args.command} - run `inboxpilot import <mbox>` first",
                  file=sys.stderr)
            return 1
        if args.command == "summary":
            from inboxpilot.summarise.engine import summary_db

            try:
                srep = summary_db(db, engine=args.engine, thread_id=args.thread_id,
                                  limit=args.limit, timeout_per_thread=args.timeout_per_thread)
            except Exception as err:  # noqa: BLE001 - report the exact refusal
                print(f"error: {err}", file=sys.stderr)
                return 1
            if args.json:
                print(json.dumps(_summary_dict(srep), indent=2))
                return 0
            for i, s in enumerate(srep.threads, start=1):
                first_line = s.summary.splitlines()[0] if s.summary else ""
                print(f"[{i:>3}] {s.subject} — {first_line} {_print_flagged(s.engine, s.flag)}")
            print(f"{srep.n_threads} threads summarised; engine={srep.engine}")
            if srep.global_flag:
                print(f"WARNING: {srep.global_flag} - fell back to the baseline for every thread "
                      f"(visible, nothing dropped)", file=sys.stderr)
            return 0
        from inboxpilot.actions.engine import actions_db

        try:
            arep = actions_db(db, engine=args.engine, thread_id=args.thread_id,
                              limit=args.limit, timeout_per_thread=args.timeout_per_thread)
        except Exception as err:  # noqa: BLE001 - report the exact refusal
            print(f"error: {err}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(_actions_dict(arep), indent=2))
            return 0
        for i, r in enumerate(arep.threads, start=1):
            n_actions = len(r.actions)
            due = next((a["deadline"] for a in r.actions if a.get("deadline")), None)
            due_note = f", next due {due}" if due else ""
            print(f"[{i:>3}] {r.subject} — {n_actions} open action"
                  f"{'s' if n_actions != 1 else ''}{due_note} {_print_flagged(r.engine, r.flag)}")
        print(f"{arep.n_threads} threads extracted; engine={arep.engine}")
        if arep.global_flag:
            print(f"WARNING: {arep.global_flag} - fell back to the baseline for every thread "
                  f"(visible, nothing dropped)", file=sys.stderr)
        return 0

    if args.command == "thread":
        db = Path(args.db) if args.db else default_db()
        if not Path(db).is_file():
            print(f"error: no store at {db} - run `inboxpilot import <mbox>` first", file=sys.stderr)
            return 1
        from inboxpilot.store import Store

        store = Store(db)
        store.init_schema()
        matches = [t for t in store.threads() if t.id == args.thread_id]
        if not matches:
            print(f"error: no thread with id {args.thread_id} in the store at {db}", file=sys.stderr)
            return 1
        row = matches[0]
        try:
            from inboxpilot.actions.engine import actions_db
            from inboxpilot.summarise.engine import summary_db

            srep = summary_db(db, engine="default", thread_id=row.id,
                              timeout_per_thread=args.timeout_per_thread)
            arep = actions_db(db, engine="default", thread_id=row.id,
                              timeout_per_thread=args.timeout_per_thread)
        except Exception as err:  # noqa: BLE001 - report the exact refusal
            print(f"error: {err}", file=sys.stderr)
            return 1
        s, a = srep.threads[0], arep.threads[0]
        if args.json:
            print(json.dumps({
                "thread_id": row.id, "root_message_id": row.root_message_id, "subject": row.subject,
                "n_messages": row.n_messages, "bucket": row.bucket, "reason": row.reason,
                "triage_engine": row.engine, "triage_flag": row.flag,
                "summary": s.summary, "summary_engine": s.engine, "summary_flag": s.flag,
                "actions": a.actions, "actions_engine": a.engine, "actions_flag": a.flag,
                "summary_global_flag": srep.global_flag, "actions_global_flag": arep.global_flag,
            }, indent=2))
            return 0
        print(f"[{row.id}] {row.subject}")
        if row.bucket:
            print(f"Bucket: {row.bucket} — {row.reason} ({row.engine or 'rules'})")
        print(f"Summary: ({s.engine}{'; ' + s.flag if s.flag else ''})")
        for line in s.summary.splitlines():
            print(f"  {line}")
        print(f"Actions: ({a.engine}{'; ' + a.flag if a.flag else ''})")
        if not a.actions:
            print("  (no open actions)")
        for act in a.actions:
            due = f" — due {act['deadline']}" if act.get("deadline") else " (no deadline)"
            print(f"  - [{act['kind']}] {act['task']}{due}")
        for line in (srep.global_flag, arep.global_flag):
            if line:
                print(f"WARNING: {line} - fell back to the baseline (visible, nothing dropped)",
                      file=sys.stderr)
        return 0

    if args.command == "correct":
        db = Path(args.db) if args.db else default_db()
        if not Path(db).is_file():
            print(f"error: no store at {db} - run `inboxpilot import <mbox>` first", file=sys.stderr)
            return 1
        from inboxpilot.store import Store

        store = Store(db)
        store.init_schema()
        matches = [t for t in store.threads() if t.id == args.thread_id]
        if not matches:
            print(f"error: no thread with id {args.thread_id} in the store at {db}", file=sys.stderr)
            return 1
        if args.bucket not in BUCKETS:
            print(f"error: bucket {args.bucket!r} is not one of the plan's buckets {list(BUCKETS)}",
                  file=sys.stderr)
            return 1
        crow = matches[0]
        cmsgs = store.thread_messages(crow.id)
        if args.key == "sender":
            # the store keeps 'Name <addr>' in sender_addr (S0 parsing convention):
            # the owner check is a substring match, the key is the bare address
            from inboxpilot.textutil import bare_address

            ext = next((m for m in cmsgs if OWNER_ADDR.lower() not in (m.sender_addr or "").lower()),
                       None)
            if ext is None:
                print("error: this thread has no external sender to correct (use --key topic)",
                      file=sys.stderr)
                return 1
            key_value = bare_address(ext.sender_addr)
        else:
            if not args.value:
                print("error: --value <topic substring> is required with --key topic", file=sys.stderr)
                return 1
            key_value = args.value
        store.record_correction(args.key, key_value, args.bucket)
        from inboxpilot.triage.engine import triage_thread

        out = triage_thread(store, crow, cmsgs, engine="rules", owner_addr=OWNER_ADDR)
        print(f"Recorded your correction: {args.key} {key_value!r} -> {args.bucket}.")
        print(f"Thread {crow.id} re-triaged as {out['bucket']} — {out['reason']} ({out['engine']}).")
        print("Later triage of threads from this sender/topic follows the correction.")
        return 0

    if args.command == "draft":
        db = Path(args.db) if args.db else default_db()
        if not Path(db).is_file():
            print(f"error: no store at {db} - run `inboxpilot import <mbox>` first", file=sys.stderr)
            return 1
        from inboxpilot.store import Store

        n, _ = Store(db).counts()
        if n == 0:
            print("error: no messages in the store - run `inboxpilot import <mbox>` first",
                  file=sys.stderr)
            return 1
        if args.text_file and args.thread_id is None:
            print("error: --text-file needs a thread id: draft <id> --text-file <path>",
                  file=sys.stderr)
            return 1
        from inboxpilot.drafts.engine import draft_db

        if args.thread_id is not None:
            target = [t for t in Store(db).threads() if t.id == args.thread_id]
            if target and target[0].bucket != "needs_reply":
                print(f"error: thread {args.thread_id} is bucketed '{target[0].bucket}' - only "
                      f"needs-reply threads get draft proposals", file=sys.stderr)
                return 1
        edited: dict[int, str] = {}
        if args.text_file is not None:
            tid = args.thread_id
            if tid is None:  # unreachable: checked above (mypy narrowing)
                return 1
            edited[tid] = Path(args.text_file).read_text(encoding="utf-8")
        try:
            rep = draft_db(db, engine=args.engine, thread_id=args.thread_id,
                           limit=args.limit, timeout_per_thread=args.timeout_per_thread)
            if not rep.threads:
                if args.thread_id is not None:
                    print(f"error: no needs-reply thread {args.thread_id} in the store at {db}",
                          file=sys.stderr)
                else:
                    print("error: no threads need a reply - run `inboxpilot triage` first, "
                          "or nothing was triaged needs_reply", file=sys.stderr)
                return 1
            from inboxpilot.approve.proposer import propose_drafts, update_draft_text

            store = Store(db)
            propose_drafts(store)
            proposals = []
            for dr in rep.threads:
                prop = next((pr for pr in store.proposals()
                             if pr.kind == "save_draft" and pr.thread_id == dr.thread_id), None)
                if prop is None:
                    continue
                if dr.thread_id in edited:
                    update_draft_text(store, prop.id, edited[dr.thread_id])
                    prop = store.proposal(prop.id)
                    if prop is None:  # pragma: no cover - just re-read it
                        continue
                proposals.append({"id": prop.id, "thread_id": dr.thread_id,
                                  "kind": "save_draft", "status": prop.status,
                                  "preview": prop.preview})
        except Exception as err:  # noqa: BLE001 - report the exact refusal
            print(f"error: {err}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps({
                "engine": rep.engine, "n_threads": rep.n_threads,
                "n_skipped_not_needs_reply": rep.n_skipped_not_needs_reply,
                "global_flag": rep.global_flag,
                "threads": [{"thread_id": dr.thread_id, "root_message_id": dr.root_message_id,
                             "subject": dr.subject, "bucket": dr.bucket, "draft": dr.draft,
                             "engine": dr.engine, "flag": dr.flag, "valid": dr.valid,
                             "latency_s": dr.latency_s, "notice": dr.notice}
                            for dr in rep.threads],
                "proposals": proposals}, indent=2))
        else:
            for dr in rep.threads:
                flag = f"; {dr.flag}" if dr.flag else ""
                print(f"[{dr.thread_id:>3}] {dr.subject} — draft proposed ({dr.engine}{flag})")
            for p in proposals:
                print(f"proposal #{p['id']}: save_draft for thread {p['thread_id']} "
                      f"({p['status']})")
            print(f"{rep.n_threads} draft(s) proposed; engine={rep.engine}; nothing executes "
                  f"until `inboxpilot approve`")
        if rep.global_flag:
            print(f"WARNING: {rep.global_flag} - fell back to templates (visible, nothing dropped)",
                  file=sys.stderr)
        return 0

    if args.command == "approvals":
        db = Path(args.db) if args.db else default_db()
        if not Path(db).is_file():
            print(f"error: no store at {db} - run `inboxpilot import <mbox>` first", file=sys.stderr)
            return 1
        from inboxpilot.store import Store

        props = Store(db).proposals()
        if args.json:
            print(json.dumps({"proposals": [
                {"id": pw.id, "kind": pw.kind, "thread_id": pw.thread_id, "status": pw.status,
                 "preview": pw.preview} for pw in props]}, indent=2))
            return 0
        if not props:
            print("no proposals yet - run `inboxpilot draft` (never sends)")
            return 0
        for pw in props:
            print(f"#{pw.id} [{pw.kind}] thread {pw.thread_id} — {pw.status}")
            for line in pw.preview.splitlines()[:4]:
                print(f"    {line}")
        print(f"{len(props)} proposal(s); `inboxpilot approve <id>...` executes the approved "
              f"ones (preview only: --dry-run)")
        return 0

    if args.command in ("label", "archive"):
        # UC09's proposal path (S4/A16): the user proposes a label/archive for a
        # thread; the exact IMAP operation is previewed; NOTHING executes here -
        # only `approve` does, and only through the executor.
        db = Path(args.db) if args.db else default_db()
        if not Path(db).is_file():
            print(f"error: no store at {db} - run `inboxpilot import <mbox>` or "
                  f"`inboxpilot sync` first", file=sys.stderr)
            return 1
        from inboxpilot.approve.proposer import propose_archive, propose_label
        from inboxpilot.store import Store

        store = Store(db)
        matches = [t for t in store.threads() if t.id == args.thread_id]
        if not matches:
            print(f"error: no thread with id {args.thread_id} in the store at {db}",
                  file=sys.stderr)
            return 1
        if args.command == "label":
            pid = propose_label(store, matches[0], args.label)
        else:
            pid = propose_archive(store, matches[0], archive_folder=args.folder)
        proposal = store.proposal(pid)
        assert proposal is not None  # just created
        if args.json:
            print(json.dumps({"id": proposal.id, "kind": proposal.kind,
                              "thread_id": proposal.thread_id, "status": proposal.status,
                              "preview": proposal.preview}, indent=2))
        else:
            print(f"proposal #{proposal.id} ({proposal.kind}) for thread {args.thread_id}:")
            print("--- the exact operation ---")
            print(proposal.preview)
            print(f"nothing executes without your approval: `inboxpilot approve {proposal.id}` "
                  f"(or --dry-run to only look)")
        return 0

    if args.command == "briefing":
        # UC13/A18: the daily briefing over the stored, triaged mail - a
        # READ-ONLY surface (it proposes nothing, executes nothing, sends
        # nothing; D4 stands - open drafts only ever WAIT for approval).
        db = Path(args.db) if args.db else default_db()
        if not Path(db).is_file():
            print(f"error: no store at {db} - run `inboxpilot import <mbox>` or "
                  f"`inboxpilot sync` first", file=sys.stderr)
            return 1
        from inboxpilot.briefing import briefing_data, briefing_text

        try:
            if args.json:
                print(json.dumps(briefing_data(db), indent=2))
            else:
                print(briefing_text(db), end="")
        except Exception as err:  # noqa: BLE001 - report the exact refusal
            print(f"error: {err}", file=sys.stderr)
            return 1
        return 0

    if args.command == "approve":
        db = Path(args.db) if args.db else default_db()
        if not Path(db).is_file():
            print(f"error: no store at {db} - run `inboxpilot import <mbox>` first", file=sys.stderr)
            return 1
        from inboxpilot.store import Store

        store = Store(db)
        if not args.ids and not args.all:
            print("error: give proposal ids (inboxpilot approve 1 2) or --all for the "
                  "reviewed batch", file=sys.stderr)
            return 1
        if args.all:
            ids = [p.id for p in store.proposals(status="proposed")]
            if not ids:
                print("error: nothing open to approve - propose first (`inboxpilot draft`)",
                      file=sys.stderr)
                return 1
        else:
            ids = list(args.ids)
        unknown = [i for i in ids if store.proposal(i) is None]
        if unknown:
            print(f"error: no proposal with id {unknown[0]}", file=sys.stderr)
            return 1
        if args.dry_run:
            print("DRY-RUN: nothing is approved and nothing touches the mailbox.")
            for i in ids:
                prop_row = store.proposal(i)
                assert prop_row is not None, "the unknown check above guarantees it exists"
                print(f"#{i} [{prop_row.kind}] thread {prop_row.thread_id} "
                      f"({prop_row.status}) would run exactly:")
                print(prop_row.preview)
            return 0
        from inboxpilot.approve.executor import approve as record_approvals
        from inboxpilot.approve.executor import describe_execution, execute_many
        from inboxpilot.credentials import resolve_mailbox
        from inboxpilot.imapconn import ImapConn

        approvals = record_approvals(store, ids, note="cli batch" if args.all else "cli")
        refused_approval = [ap for ap in approvals if ap["status"] == "refused"]
        if refused_approval:
            print(f"error: proposal {refused_approval[0]['id']}: "
                  f"{refused_approval[0]['reason']}", file=sys.stderr)
            return 1
        try:
            # I154: the pre-flight connect resolves through the ONE settings
            # resolver (the recorded `connect` state + the keyring-first,
            # env-second password) - a keyring-stored password works here
            # exactly as it does in sync and the web approval flow
            ImapConn.from_settings(resolve_mailbox(store)).logout()
        except Exception as err:  # noqa: BLE001 - fail closed, visible (nothing touched)
            for ap in approvals:
                if ap["status"] == "approved":
                    print(f"#{ap['id']} approved (recorded) - not executed: {err}", file=sys.stderr)
            print(f"error: {err}", file=sys.stderr)
            return 1
        approve_results = execute_many(
            store, ids, imap_conn=lambda: ImapConn.from_settings(resolve_mailbox(store)))
        failures = [res for res in approve_results if res["status"] in ("refused", "error")]
        for res in approve_results:
            if res["status"] == "executed":
                done = store.proposal(res["id"])
                assert done is not None, "executed implies it exists"
                # I154: the per-kind success line from the executor's own
                # describe text - APPEND to <folder> / UID STORE ... +FLAGS
                # (...) / UID MOVE ... - so the CLI and the executor can
                # never drift apart (label/archive payloads have no 'folder'
                # key; the pre-fix print crashed after the effect)
                print(f"#{res['id']} approved and executed: "
                      f"{describe_execution(done.kind, done.payload)} "
                      f"completed (never sent)")
            else:
                print(f"#{res['id']} not executed: {res['reason']}", file=sys.stderr)
        if failures:
            return 1
        return 0

    if args.command == "connect":
        import os

        from inboxpilot.credentials import MailboxCredentialsError, connect_mailbox
        from inboxpilot.imapconn import MailboxUnreachable

        db = Path(args.db) if args.db else default_db()
        if args.host:
            os.environ["INBOXPILOT_IMAP_HOST"] = args.host
        if args.port is not None:
            os.environ["INBOXPILOT_IMAP_PORT"] = str(args.port)
        if args.user:
            os.environ["INBOXPILOT_IMAP_USER"] = args.user
        if args.ssl is not None:
            os.environ["INBOXPILOT_IMAP_SSL"] = args.ssl
        try:
            connect_report = connect_mailbox(
                db, store_password_in_keyring=not args.no_keyring,
                retry_attempts=args.retry_attempts, retry_delay=args.retry_delay,
                folders=args.folders)
        except (MailboxCredentialsError, MailboxUnreachable, RuntimeError) as err:
            print(f"error: {err}", file=sys.stderr)
            return 1
        s = connect_report["settings"]
        print(f"Connected {s['user']}@{s['host']}:{s['port']} - folders: "
              f"{', '.join(connect_report['folders'])}")
        print(f"Password home: {connect_report['password_home']}")
        print("Non-secret settings recorded in the store; nothing can ever be sent "
              "(no send code exists).")
        return 0

    if args.command == "sync":
        from inboxpilot.imapconn import MailboxUnreachable
        from inboxpilot.sync import sync_from_settings, sync_source_enabled

        db = Path(args.db) if args.db else default_db()
        try:
            sync_source_enabled(args.source, refuse=True)
        except RuntimeError as err:
            print(f"error: {err}", file=sys.stderr)
            return 1
        from inboxpilot.store import Store

        store = Store(db)
        store.init_schema()
        try:
            sync_report = sync_from_settings(store, folders=args.folders,
                                             batch_size=args.page_size,
                                             attempts=args.retry_attempts,
                                             delay=args.retry_delay)
        except (MailboxUnreachable, RuntimeError, LookupError) as err:
            print(f"error: {err}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(sync_report.as_dict(), indent=2))
            return 0
        for f in sync_report.folders:
            changed = " (UIDVALIDITY CHANGED - full resync, deduped)" if f.uidvalidity_changed else ""
            print(f"{f.folder}: uidvalidity {f.uidvalidity}{changed} | "
                  f"new: {f.new} | moved: {f.moved} | vanished: {f.vanished} | "
                  f"edited: {f.edited} | resynced: {f.resynced} | pages: {f.pages}")
        print(f"totals: new {sync_report.new}, moved {sync_report.moved}, "
              f"vanished {sync_report.vanished}, edited {sync_report.edited}; "
              f"triaged {sync_report.triaged} (arrivals triaged as they arrive)")
        if sync_report.flag:
            print(f"WARNING: {sync_report.flag}", file=sys.stderr)
        return 0

    if args.command == "serve":
        import os

        import uvicorn

        db = Path(args.db) if args.db else default_db()
        imap_ok = bool(os.environ.get("INBOXPILOT_IMAP_HOST", "").strip())
        from inboxpilot.webapp import create_app

        app = create_app(db, imap_configured=imap_ok)
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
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
