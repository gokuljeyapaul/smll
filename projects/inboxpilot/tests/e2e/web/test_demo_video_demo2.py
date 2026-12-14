"""Demo2 — the CURRENT app's demo video driver: ONE continuous real run, recorded.

The committed record `docs/demo/inboxpilot-demo.mp4` (<= 15 MB, 720p, built by
`scripts/make_demo_video_demo2.py`, structurally verified by
`scripts/verify_demo2_video.py`) is cut from THIS recording. The owner's
re-record instruction (Telegram 2026-12-14: "Please rerun demos on the
projects changed and update the demo video too please") retires the S8-era
record at the SAME path per the keep-the-latest rule (the postclip DV2
precedent): the S8 record (sha256 5b014e64..., 1,001,655 bytes, 51.4 s)
predates the review's changes — it showed the one-click approval, the web
font from the OS, and the rules-only triage default. THIS driver records the
CURRENT shipped app:

  * triage runs the CASCADE default (I184: the rules decide the confident
    threads, the pinned local model labels the residue — the repo's first
    general-model win; the terminal output shows exactly that and the
    driver asserts it, never staged);
  * approval is TWO steps (I149: the approve renders the confirmation with
    the exact effect and its digest; only the execute POST runs the
    APPEND — asserted mid-flow, with the mailbox-untouched control between
    the two clicks);
  * the UI renders the self-hosted Nunito Sans (I156, OFL) — captured as
    rendered, nothing to stage.

Stages (one chronological run, two stores, all real components):
  terminal (real pty capture, rendered with real timing by the builder):
    1. `inboxpilot import fixtures/mailboxes/demo.mbox`      — the mbox
       import path (UC02): every message threaded and stored
    2. `inboxpilot import fixtures/mailboxes/multilingual.mbox` — the
       multilingual mailbox joins the same store (D7 fixtures)
    3. `inboxpilot triage`   — the CASCADE default: the confident threads
       by rules, the residue by the local model (the summary line says
       `engine=cascade`; the residue lines carry the model's label-first
       reason); the below-bar languages flagged UNSUPPORTED_LANGUAGE
    4. `inboxpilot summary` + 5. `inboxpilot actions` — the measured default
       engines fill the store the thread screen reads
    6. `inboxpilot connect --no-keyring` — the S3 connect against the LOCAL
       fake IMAP test server (the synthetic contract pair, G3)
    7. the real sync flow, ONE FOLDER PER COMMAND (`sync --folders INBOX`,
       then `sync --folders Archive`): new/counts, arrivals triaged as they
       arrive — with the cascade default, so an unsure arrival asks the
       local model mid-pass. One folder per command is the recorded shape
       because the local fake test server closes an idle connection after
       30 s (a hung-test guard), and the cascade's mid-pass model asks on
       this host's contended 4-CPU cgroup idle the connection longer than
       that between folders; the product's logout tolerates a dead socket,
       so a single-folder pass always completes. Real IMAP servers tolerate
       minutes of idle, and `default_folders` itself ships INBOX-only —
       the multi-folder capability shows as two commands. Nothing is
       staged: every arrival still goes through the REAL cascade.
    8. a new message arrives on the server; `inboxpilot sync --folders
       INBOX` again — the incremental sync picks up EXACTLY the new
       arrival (A14), triaged on arrival
  browser (Playwright Chromium 1280x720, recordVideo — the personality UI):
    9.  /connect — the connect screen: one mailbox at a time, Gmail visibly
        off (D3), the password's home behind its closed disclosure
   10.  / — the inbox: needs-reply first, Sync now the one primary, *How
        this works* opened on camera (the model choice lives there) and
        closed again — the quiet default
   11.  /briefing — the three sections with thread links; Share copies the
        plain text (clipboard read back == the rendered text)
   12.  /thread/<needs-reply> — the summary (the extractive quotes), the
        actions with dates, *Why this bucket* opened on camera, the draft
        box with the exact APPEND preview; the draft EDITED on camera
   13.  the TWO-STEP approval: `Save to Drafts` (the approve) renders the
        confirmation — the exact effect (the APPEND preview) and the
        draft's fingerprint — with the mailbox still untouched (the fake
        server log is the control); the confirm click (the execute) runs
        EXACTLY ONE APPEND to the Drafts folder; the second approve click
        is REFUSED (exactly-once, A16/D4); no send affordance (A09)
   14.  /thread/<below-bar> — the human language notice ("Telugu isn't
        enabled for replies yet…"), the UNSUPPORTED_LANGUAGE code behind
        the thread's disclosure (PERSONALITY §9)
   15.  the offline banner — the browser goes offline; the exact §6 copy
        shows; back online, it clears

Markers (wall-clock, one per stage boundary — `approval-confirmation`
splits the two-step approval so the builder can caption both steps), the
raw terminal sessions, the per-stage host loadavg, the terminal transcript
and the copy strings asserted in-run (personality-copy.json) are written to
INBOXPILOT_DEMO_VIDEO_DIR (default .cache/demo-video/demo2) for the video
builder. slow+bench markers: the recording is a building-host evidence
stage (CI re-runs the app suites; it does not re-record the demo).

The historical S8 driver (tests/e2e/web/test_demo_video_s8.py) stays as
written — it produced the retired record and its receipts
(docs/evidence/S8/); THIS suite is the current record's driver.
"""
from __future__ import annotations

import json
import os
import pathlib
import pty
import re
import select
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[3]
MAILBOX_DIR = PROJECT_ROOT / "fixtures" / "mailboxes"
DEMO_MBOX = MAILBOX_DIR / "demo.mbox"
MULTILINGUAL_MBOX = MAILBOX_DIR / "multilingual.mbox"
OUT = pathlib.Path(os.environ.get("INBOXPILOT_DEMO_VIDEO_DIR",
                                  PROJECT_ROOT / ".cache" / "demo-video" / "demo2"))
IMAP_CONTRACTS = PROJECT_ROOT / "fixtures" / "imap_contracts"
SYNC_CORPUS = IMAP_CONTRACTS / "sync_mailbox_corpus.json"
# the S6 trap: the ambient PLAYWRIGHT_BROWSERS_PATH can point at a tools dir
# with NO browsers - the canonical project cache wins unconditionally
if pathlib.Path("/opt/data/home/.cache/ms-playwright").is_dir():
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = "/opt/data/home/.cache/ms-playwright"
COPY = json.loads((PROJECT_ROOT / "src" / "inboxpilot" / "static" / "copy.json")
                  .read_text(encoding="utf-8"))
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

pytestmark = [pytest.mark.slow, pytest.mark.bench]


def _loadavg() -> str:
    """The host's 1/5/15-min loadavg at this instant (per-stage host record)."""
    try:
        return pathlib.Path("/proc/loadavg").read_text(encoding="utf-8").strip()
    except OSError:  # pragma: no cover - non-Linux host
        return "unavailable"


def _run_pty(argv: list[str], env: dict, cwd: str, cap_s: int = 600) -> dict:
    """Run a command under a real pty, capturing (t, text) chunks."""
    master, slave = pty.openpty()
    t0 = time.monotonic()
    proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave,
                            env=env, cwd=cwd, close_fds=True)
    os.close(slave)
    chunks: list[dict] = []
    deadline = t0 + cap_s
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            proc.kill()
            raise AssertionError(f"pty command timed out after {cap_s}s: {argv}")
        r, _, _ = select.select([master], [], [], min(0.5, max(remaining, 0.05)))
        if r:
            try:
                data = os.read(master, 65536)
            except OSError:
                break  # EIO: child exited and the pty is drained
            if not data:
                break
            chunks.append({"t": round(time.monotonic() - t0, 3),
                           "text": data.decode("utf-8", "replace")})
        elif proc.poll() is not None:
            # drain what is left, then stop
            try:
                while True:
                    data = os.read(master, 65536)
                    if not data:
                        break
                    chunks.append({"t": round(time.monotonic() - t0, 3),
                                   "text": data.decode("utf-8", "replace")})
            except OSError:
                pass
            break
    rc = proc.wait()
    os.close(master)
    return {"argv": argv[1:], "command": " ".join(argv[2:]), "exit": rc,
            "duration_s": round(time.monotonic() - t0, 2), "chunks": chunks}


def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Server:
    def __init__(self, proc, base):
        self.proc, self.base = proc, base

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            self.proc.kill()


def _start_ui(db_path, imap_env: dict):
    port = _free_port()
    env = dict(os.environ)
    env.update(imap_env)
    env.pop("INBOXPILOT_UI_STATES", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "inboxpilot", "serve", "--port", str(port), "--db", str(db_path)],
        cwd=str(PROJECT_ROOT), env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(base + "/healthz", timeout=2) as r:
                if r.status == 200:
                    return _Server(proc, base)
        except (urllib.error.URLError, OSError):
            pass
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise AssertionError(f"serve exited rc={proc.returncode} before /healthz:\n{out}")
        time.sleep(0.3)
    proc.terminate()
    raise AssertionError("serve did not become healthy in 90s")


def _plain(text: str) -> str:
    return ANSI_RE.sub("", text).replace("\r\n", "\n").replace("\r", "\n")


def _needs_reply_thread_id(db) -> int:
    """An English needs-reply thread (the demo drafts on camera in English)."""
    from inboxpilot.langs import sender_language
    from inboxpilot.store import Store

    store = Store(db)
    fallback = None
    for t in store.threads():
        if t.bucket == "needs_reply":
            if fallback is None:
                fallback = t.id
            if sender_language(store.thread_messages(t.id)) == "en":
                return t.id
    if fallback is not None:
        return fallback
    raise AssertionError("no needs-reply thread in the demo store")


def _below_bar_thread_id(db) -> tuple[int, str]:
    """A below-bar language thread (te/bn/mr/kn/ml/gu) with its display name."""
    from inboxpilot.langs import language_name, sender_language
    from inboxpilot.store import Store

    for t in Store(db).threads():
        lang = sender_language(Store(db).thread_messages(t.id))
        if lang in ("te", "bn", "mr", "kn", "ml", "gu"):
            return t.id, language_name(lang)
    raise AssertionError("no below-bar language thread in the multilingual store")


def test_a21_demo2_real_end_to_end_demo_recorded(tmp_path):
    OUT.mkdir(parents=True, exist_ok=True)
    data = tmp_path / "inboxpilot-demo-data"
    data.mkdir()
    demo_db = data / "demo.sqlite"
    synced_db = data / "synced.sqlite"
    venv_python = str(PROJECT_ROOT / ".venv" / "bin" / "python")

    from fake_imap import CONTRACT_CREDENTIALS, FakeImapServer

    fake_imap = FakeImapServer(IMAP_CONTRACTS)
    fake_imap.load_corpus(SYNC_CORPUS)
    fake_imap.start()
    imap_env = {"INBOXPILOT_IMAP_HOST": "127.0.0.1",
                "INBOXPILOT_IMAP_PORT": str(fake_imap.port),
                "INBOXPILOT_IMAP_USER": CONTRACT_CREDENTIALS["user"],
                "INBOXPILOT_IMAP_PASSWORD": CONTRACT_CREDENTIALS["password"],
                "INBOXPILOT_IMAP_SSL": "0"}
    env = dict(os.environ)
    env.update(imap_env)
    base_env = dict(env)

    # ---- terminal stage: the real CLI flows under a real pty ----
    sessions: list[dict] = []
    transcript: list[str] = []
    loadavg: list[dict] = []

    def run_cli(args: list[str], env_: dict, cap_s: int = 600) -> dict:
        load_before = _loadavg()
        session = _run_pty([venv_python, "-m", "inboxpilot", *args], env_,
                           str(PROJECT_ROOT), cap_s=cap_s)
        sessions.append(session)
        text = _plain("".join(c["text"] for c in session["chunks"]))
        transcript.append(f"$ inboxpilot {' '.join(args[1:])}\n{text}\n")
        loadavg.append({"stage": args[0],
                        "command": " ".join(args),
                        "loadavg_before": load_before,
                        "loadavg_after": _loadavg(),
                        "duration_s": session["duration_s"]})
        assert session["exit"] == 0, \
            f"{' '.join(args)} exited {session['exit']}:\n{text[-2000:]}"
        return session

    s = run_cli(["import", str(DEMO_MBOX), "--db", str(demo_db)], base_env)
    assert "imported" in _plain("".join(c["text"] for c in s["chunks"])).lower(), \
        "the import reports its counts"
    run_cli(["import", str(MULTILINGUAL_MBOX), "--db", str(demo_db)], base_env)
    # the CASCADE default: the confident threads by rules, the residue by the
    # local model. This is the real command against the real pinned model —
    # whatever it prints is what the record shows (G1: nothing staged).
    s = run_cli(["triage", "--db", str(demo_db)], base_env, cap_s=900)
    triage_text = _plain("".join(c["text"] for c in s["chunks"]))
    assert "engine=cascade" in triage_text, \
        f"the triage summary must name the shipped default (engine=cascade): {triage_text[-400:]}"
    assert "(rules)" in triage_text, "the cascade's rules arm must be visible per thread"
    assert "(slm)" in triage_text and "Sorted by the local model" in triage_text, \
        "the cascade's model arm must be visible: the residue lines carry the " \
        f"label-first reason (engine=slm): {triage_text[:400]}"
    assert "needs_reply" in triage_text or "Needs your reply" in triage_text, \
        "the triage lists its buckets"
    run_cli(["summary", "--db", str(demo_db)], base_env)
    run_cli(["actions", "--db", str(demo_db)], base_env)
    # the S3 connect/sync flow against the local fake IMAP server (G3: the
    # synthetic contract pair; a new arrival is picked up incrementally,
    # triaged as it arrives — with the cascade default)
    run_cli(["connect", "--db", str(synced_db), "--no-keyring"], base_env)
    # the sync flow, one folder per command (see the docstring: the fake test
    # server's 30s idle timeout vs the cascade's mid-pass model asks on this
    # host; the product tolerates the dead socket on logout, so a
    # single-folder pass always completes — nothing staged, the arrivals
    # still go through the REAL cascade)
    s = run_cli(["sync", "--db", str(synced_db), "--folders", "INBOX"], base_env, cap_s=900)
    sync_text = _plain("".join(c["text"] for c in s["chunks"]))
    assert "new" in sync_text.lower(), "the sync reports its counts"
    s = run_cli(["sync", "--db", str(synced_db), "--folders", "Archive"], base_env, cap_s=900)
    archive_text = _plain("".join(c["text"] for c in s["chunks"]))
    assert "Archive" in archive_text, "the Archive pass reports its folder"
    fake_imap.add_message(
        "INBOX",
        b"From: Nadia Haq <nadia.haq@northgate.example>\r\n"
        b"To: Priya Nair <priya@alderfinch.example>\r\n"
        b"Subject: Need the workshop quote by Thursday\r\n"
        b"Date: Mon, 07 Dec 2026 11:20:00 +0000\r\n"
        b"Message-ID: <demo2-arrival@testmail.example>\r\n\r\n"
        b"Could you send the workshop quote for the two oak benches by\r\n"
        b"Thursday? The client wants to confirm the order this week.\r\n\r\nNadia\r\n")
    s = run_cli(["sync", "--db", str(synced_db), "--folders", "INBOX"], base_env, cap_s=900)
    inc_text = _plain("".join(c["text"] for c in s["chunks"]))
    assert "new: 1" in inc_text or "new 1" in inc_text.lower() or "1 new" in inc_text.lower(), \
        f"the incremental sync picks up exactly the arrival: {inc_text[-300:]}"
    (OUT / "terminal-sessions.json").write_text(json.dumps(sessions, indent=1), encoding="utf-8")
    (OUT / "terminal-transcript.txt").write_text("\n".join(transcript), encoding="utf-8")
    (OUT / "loadavg.json").write_text(
        json.dumps({"recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "stages": loadavg}, indent=1), encoding="utf-8")

    # ---- browser stage: the finished personality UI, recorded ----
    asserted_copy: list[str] = []

    def copy_on_screen(text: str, where: str) -> None:
        assert text in where, f"the personality's copy must render: {text!r}"
        if text not in asserted_copy:
            asserted_copy.append(text)

    server = _start_ui(demo_db, imap_env)
    markers: list[dict] = []
    t0 = time.monotonic()
    browser_load_before = _loadavg()

    def mark(label: str) -> None:
        markers.append({"t": round((time.monotonic() - t0) * 1000), "label": label})

    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(
            viewport={"width": 1280, "height": 720},
            record_video_dir=str(OUT / "video"),
            record_video_size={"width": 1280, "height": 720},
            permissions=["clipboard-read", "clipboard-write"])
        page = context.new_page()
        page.set_default_timeout(60_000)

        def pace(ms: int) -> None:
            page.wait_for_timeout(ms)

        # 9. the connect screen: one mailbox at a time, Gmail visibly off,
        # the password's home behind its closed disclosure
        page.goto(f"{server.base}/connect")
        pace(800)
        body = page.locator("main").inner_text()
        copy_on_screen(COPY["connect"]["choice"], body)
        copy_on_screen(COPY["chrome"]["footer"], page.locator("body").inner_text())
        assert page.locator("#password-home").count() == 1 \
            and not page.locator("#password-home").get_attribute("open"), \
            "the password-home disclosure must ship closed"
        page.click("#password-home summary")
        pace(700)
        assert "INBOXPILOT_IMAP_PASSWORD" in page.locator("#password-home").inner_text(), \
            "the password's home names the env variable inside its disclosure"
        page.click("#password-home summary")  # closed again — the quiet default
        pace(900)
        mark("connect-shown")

        # 10. the inbox: needs-reply first; Sync now the one primary; the
        # model choice behind the *How this works* disclosure
        page.goto(f"{server.base}/")
        page.wait_for_selector("#needs-reply-list")
        pace(800)
        body = page.locator("main").inner_text()
        copy_on_screen(COPY["inbox"]["needs_reply"], body)
        assert page.locator("#sync-now").count() == 1, "Sync now is the one primary"
        copy_on_screen(COPY["inbox"]["sync"], page.inner_text("#sync-now"))
        how = page.locator("#how-this-works")
        assert not how.get_attribute("open"), "the internals disclosure ships closed"
        page.click("#how-this-works summary")
        pace(700)
        copy_on_screen(COPY["inbox"]["how_body"], how.inner_text())
        page.click("#how-this-works summary")
        pace(1000)
        copy_on_screen(COPY["chrome"]["footer"], page.locator("body").inner_text())
        mark("inbox-shown")

        # 11. the briefing: the three sections, thread links; Share copies
        # the plain text (read back from the real clipboard)
        page.goto(f"{server.base}/briefing")
        page.wait_for_selector("#briefing")
        pace(800)
        body = page.locator("#briefing").inner_text()
        for key in ("needs_reply_title", "deadlines_title", "waiting_title"):
            copy_on_screen(COPY["briefing"][key], body)
        links = page.eval_on_selector_all("#briefing a.thread-link",
                                          "els => els.map(e => e.getAttribute('href'))")
        assert links and all(h.startswith("/thread/") for h in links), \
            f"the briefing entries are real thread links: {links}"
        copy_on_screen(COPY["briefing"]["no_open_drafts"], page.locator("main").inner_text())
        share_btn = page.locator("#share")
        share_btn.scroll_into_view_if_needed()
        pace(400)
        share_btn.click()
        page.wait_for_selector("#share-done:not([hidden])")
        expected = page.inner_text("#briefing-plain")
        copied = page.evaluate("navigator.clipboard.readText()")
        assert copied.strip() and copied.strip() == expected.strip(), \
            "Share copied the plain text (clipboard read back == the rendered text)"
        copy_on_screen(COPY["briefing"]["shared"], page.inner_text("#share-done"))
        pace(1300)
        mark("briefing-shared")

        # 12. a needs-reply thread: the summary quotes, the actions with
        # dates, the bucket behind its disclosure, the exact APPEND preview
        # (the browser stage's mailbox control: the sync traffic above is the
        # terminal stage's own; NOTHING the browser did may add to it)
        cmds_before = len(fake_imap.commands)
        tid = _needs_reply_thread_id(demo_db)
        page.goto(f"{server.base}/thread/{tid}")
        # the view proposes nothing; the explicit POST drafts the reply
        page.click("#propose-draft")
        page.wait_for_selector("#draft-text")
        pace(900)
        body = page.locator("main").inner_text()
        copy_on_screen(COPY["thread"]["summary_title"], body)
        copy_on_screen(COPY["thread"]["actions_title"], body)
        copy_on_screen(COPY["thread"]["draft_notice"], body)
        copy_on_screen(COPY["thread"]["preview_title"], body)
        preview = page.locator("#imap-preview").inner_text()
        assert preview.startswith('APPEND "Drafts"'), \
            f"the exact IMAP operation is previewed before any approval: {preview!r}"
        assert fake_imap.appends == [] and len(fake_imap.commands) == cmds_before, \
            "nothing the browser did has touched the mailbox yet (the fake server log is the control)"
        why = page.locator("#why-bucketed")
        assert not why.get_attribute("open"), "the bucket reason ships behind its disclosure"
        page.click("#why-bucketed summary")
        pace(600)
        page.click("#why-bucketed summary")
        # edit the proposed draft on camera (a real user, natural pace)
        edit = ("Hi Meera,\n\nThe palette works — the deep teal with the cream type\n"
                "reads well at shelf size. I'll send notes on the header\n"
                "treatment tomorrow.\n\nPriya")
        page.click("#draft-text")
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.type(edit, delay=55)
        pace(350)
        page.click("#save-draft-edit")
        page.wait_for_selector("#imap-preview:has-text('shelf')")
        pace(700)
        mark("thread-draft-preview")

        # 13. the TWO-STEP approval (I149): the approve renders the
        # confirmation — the exact effect and its digest — touching
        # nothing; the execute click runs EXACTLY ONE APPEND; the second
        # approve click is refused (exactly-once, A16/D4)
        assert not [b for b in page.locator("button").all_inner_texts() if "send" in b.lower()], \
            "no send affordance anywhere (A09)"
        page.click("#approve-draft")
        page.wait_for_selector("#confirm-execute")
        pace(700)
        body = page.locator("main").inner_text()
        copy_on_screen(COPY["thread"]["confirm_note"], body)
        copy_on_screen(COPY["thread"]["confirm_digest_label"], body)
        copy_on_screen(COPY["thread"]["confirm_cancel"], body)
        digest = page.locator("#confirm-digest").inner_text().strip()
        assert digest, "the confirmation must show the draft's fingerprint"
        confirm_preview = page.locator("#imap-preview").inner_text()
        assert confirm_preview.startswith('APPEND "Drafts"') and "shelf" in confirm_preview, \
            "the confirmation previews the exact effect of THIS edited draft"
        assert fake_imap.appends == [] and len(fake_imap.commands) == cmds_before, \
            "the approve step alone must touch nothing — only the execute runs the APPEND"
        pace(1400)
        mark("approval-confirmation")
        page.click("#confirm-execute")
        page.wait_for_selector("#draft-status-approved")
        assert len(fake_imap.appends) == 1, "exactly one APPEND after the execute"
        copy_on_screen(COPY["thread"]["status_approved"],
                       page.inner_text("#draft-status-approved"))
        pace(1100)
        mark("draft-approved")
        page.click("#approve-draft")
        page.wait_for_selector("#draft-status-refused")
        assert len(fake_imap.appends) == 1, "no second APPEND ever (exactly-once)"
        copy_on_screen(COPY["thread"]["status_refused"],
                       page.inner_text("#draft-status-refused"))
        pace(1100)
        mark("draft-refused-exactly-once")

        # 14. the language notice: the human phrase on screen, the machine
        # code behind the thread's disclosure (PERSONALITY §9)
        lang_tid, lang_name = _below_bar_thread_id(demo_db)
        page.goto(f"{server.base}/thread/{lang_tid}")
        page.wait_for_selector("#language-notice")
        pace(800)
        notice = page.inner_text("#language-notice")
        assert "isn't enabled for replies yet" in notice, \
            f"the human language notice names the limit: {notice!r}"
        assert lang_name in notice, f"the notice names {lang_name}: {notice!r}"
        assert "UNSUPPORTED_LANGUAGE" not in notice, \
            "no internal code in the default view (PERSONALITY §9)"
        page.click("#language-detail summary")
        pace(700)
        assert "UNSUPPORTED_LANGUAGE" in page.locator("#language-detail").inner_text(), \
            "the code stays assertable - behind the disclosure"
        page.click("#language-detail summary")
        pace(900)
        mark("language-notice")

        # 15. the offline banner: the browser goes offline, the exact §6
        # copy shows; back online, it clears
        page.goto(f"{server.base}/")
        page.wait_for_selector("#needs-reply-list")
        pace(700)
        context.set_offline(True)
        page.wait_for_selector("#offline-banner:not([hidden])")
        banner = page.inner_text("#offline-banner")
        copy_on_screen(COPY["states"]["offline"]["title"], banner)
        copy_on_screen(COPY["states"]["offline"]["body"], banner)
        pace(2000)
        mark("offline-banner")
        context.set_offline(False)
        page.wait_for_selector("#offline-banner[hidden]", state="attached")
        pace(900)
        mark("back-online")

        context.close()  # finalises the video file
        video = page.video
        video_path = video.path()
        browser.close()
    server.stop()
    fake_imap.stop()

    webm = pathlib.Path(video_path)
    assert webm.is_file() and webm.stat().st_size > 100_000, \
        f"the recorded video looks empty: {webm}"
    shutil.copy2(webm, OUT / "browser.webm")
    (OUT / "markers.json").write_text(
        json.dumps({"browser_stage_duration_s": round(time.monotonic() - t0, 2),
                    "browser_stage_loadavg": {"before": browser_load_before,
                                              "after": _loadavg()},
                    "events": markers}, indent=1), encoding="utf-8")
    (OUT / "personality-copy.json").write_text(
        json.dumps(asserted_copy, indent=1), encoding="utf-8")
    print(f"demo-demo2 driver OK: video={OUT / 'browser.webm'} "
          f"({(OUT / 'browser.webm').stat().st_size} bytes), "
          f"terminal stages: {[(s['command'][:28], s['duration_s']) for s in sessions]}, "
          f"personality copy asserted in-run: {len(asserted_copy)} strings, "
          f"browser markers: {[m['label'] for m in markers]}")
