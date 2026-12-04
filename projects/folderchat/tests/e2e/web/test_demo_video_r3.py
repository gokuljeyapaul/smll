"""A38/O09 — the round-3 demo video driver: ONE continuous real run, recorded.

The R3-demo deliverable `docs/demo/folderchat-demo-r3.mp4` (≤ 15 MB, 720p,
built by `scripts/make_demo_video_r3.py`) is cut from THIS recording, so the
driver runs the round-3 product end to end — the calm-librarian personality
UI (S9: the ui-build kit rebuild, copy.json as every visible string's source,
the answer + one highlighted quote first, internals behind the closed
disclosures) — with in-run assertions at every stage: the video is a
recording of a PASSING run, never a re-enactment.

Stages (one chronological run against ONE fresh data dir):
  terminal (real pty capture, rendered with real timing by the builder):
    1. `folderchat add fixtures/corpus`       — add the local folder (UC01)
    2. `folderchat drive add <mirror copy>`   — add the synced Drive folder,
       zero setup (UC02); the fixture mirror is copied to scratch first (the
       committed fixture is never touched).
  browser (Playwright Chromium 1280x720, recordVideo — the personality UI):
    3. /sources — both sources as calm cards with their counts, full paths
       behind the 'Where this file lives' disclosures, the Drive file list
       behind its disclosure (the Google-native notice, the untrusted email
       never shown)
    4. the ask page's designed empty state ('Ask anything about your files')
       with the Answer settings + internals disclosures CLOSED
    5. turn 1: 'What is the travel reimbursement limit?' — the answer and its
       ONE highlighted quote first, 'How this answer was found' opened on
       camera to show the internals' one approved home, then closed again
    6. turn 2: 'and what about the 2024 one?' — resolved in thread context
       BEFORE retrieval, the visible 'Interpreted as' rewrite (with 'using
       the conversation so far'), the 2024 policy cited (UC15)
    7. the theme toggle — the same conversation in the deep dark theme
    8. open turn 2's citation — the server's viewer at the cited page, its
       location behind the where-disclosure (opened on camera) (UC07)
    9. back to the thread (restored from the transient spool), then turn 3:
       the Drive question — the synced Drive file cited with its readable
       Drive location
   10. copy turn 3's answer — plain text with quoted citations + links on
       the clipboard, the button's own 'Copied' confirmation (UC06)
   11. open the Drive citation — the viewer's where-disclosure opens on
       'In your Google Drive folder on this machine.' + the readable
       location, with the Drive permission note

Markers (wall-clock, one per stage boundary), the raw terminal sessions and
the personality copy asserted in-run (personality-copy.json — the builder
records it in the manifest; the A38 gate cross-checks every string against
static/copy.json) are written to FOLDERCHAT_DEMO_VIDEO_DIR (default
.cache/demo-video/r3) for the video builder. slow+bench markers: the
recording is a building-host evidence stage (CI re-runs the app suites; it
does not re-record the demo).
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
import time

import pytest

from tests.helpers import start_server, stop_server

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[3]
CORPUS = PROJECT_ROOT / "fixtures" / "corpus"
MIRROR_SRC = PROJECT_ROOT / "fixtures" / "drive_synced" / "mirror" / "GoogleDrive-fixture@example.com"
OUT = pathlib.Path(os.environ.get("FOLDERCHAT_DEMO_VIDEO_DIR",
                                  PROJECT_ROOT / ".cache" / "demo-video" / "r3"))
Q1 = "What is the travel reimbursement limit?"
FOLLOWUP = "and what about the 2024 one?"
Q_RESOLVED = "What is the travel reimbursement limit for the 2024 one?"
Q_DRIVE = "What is the per-diem meal reimbursement limit?"
DRIVE_LOCATION = "Google Drive › My Drive › Policies › expense_policy.md"
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

# the personality's own strings (static/copy.json is the single source) —
# asserted in-run so the record shows the calm librarian's voice, and written
# to personality-copy.json for the builder + the A38 gate
COPY_TAGLINE = "Ask your files. Get the quote."
COPY_FOOTER = "folderchat runs entirely on this machine. Your files stay on it."
COPY_EMPTY_TITLE = "Ask anything about your files"
COPY_EMPTY_BODY = "Every answer quotes the exact passage it came from."
COPY_TRANSIENCE = "This chat lives only on this machine. End it to wipe every trace."
COPY_SETTINGS = "Answer settings"
COPY_FOUND = "How this answer was found"
COPY_INTERPRETED = "Interpreted as"
COPY_INTERPRETED_SRC = "using the conversation so far"
COPY_WHERE = "Where this file lives"
COPY_FILES_SUMMARY = "Files in this folder"
COPY_LISTED_ONLY = "Listed, not indexed:"
COPY_LOCAL_WHERE = "A file on this machine."
COPY_SYNCED_WHERE = "In your Google Drive folder on this machine."
COPY_COPIED = "Copied"

pytestmark = [pytest.mark.slow, pytest.mark.bench]


def _run_pty(argv: list[str], env: dict, cwd: str, cap_s: int = 900) -> dict:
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
    return {"argv": argv[1:], "command": " ".join(argv[1:]), "exit": rc,
            "duration_s": round(time.monotonic() - t0, 2), "chunks": chunks}


def test_a38_r3_real_end_to_end_demo_recorded(tmp_path):
    OUT.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "folderchat-demo-r3-data"
    data_dir.mkdir()
    mirror = tmp_path / "GoogleDrive-fixture@example.com"
    shutil.copytree(MIRROR_SRC, mirror)

    env = dict(os.environ)
    env["FOLDERCHAT_DATA_DIR"] = str(data_dir)
    venv_python = str(PROJECT_ROOT / ".venv" / "bin" / "python")

    # ---- terminal stage: add folder + add Drive (real pty capture) ----
    session_add = _run_pty([venv_python, "-m", "folderchat", "add", "fixtures/corpus"],
                           env, str(PROJECT_ROOT))
    assert session_add["exit"] == 0, \
        f"folderchat add exited {session_add['exit']}:\n" + "".join(c["text"] for c in session_add["chunks"])[-2000:]
    text_add = ANSI_RE.sub("", "".join(c["text"] for c in session_add["chunks"]))
    assert "fixtures/corpus" in text_add or "corpus" in text_add, text_add[-500:]
    assert "Skipped" in text_add, "the add report lists unsupported files with reasons (UC09)"

    session_drive = _run_pty([venv_python, "-m", "folderchat", "drive", "add", str(mirror)],
                             env, str(PROJECT_ROOT))
    assert session_drive["exit"] == 0, \
        f"folderchat drive add exited {session_drive['exit']}:\n" \
        + "".join(c["text"] for c in session_drive["chunks"])[-2000:]
    text_drive = ANSI_RE.sub("", "".join(c["text"] for c in session_drive["chunks"]))
    assert "Google Drive (synced folder)" in text_drive, text_drive[-600:]
    assert "Google-native file" in text_drive, "shortcuts must be listed with the notice (A25)"

    (OUT / "terminal-sessions.json").write_text(json.dumps(
        [session_add, session_drive], indent=1), encoding="utf-8")
    (OUT / "terminal-transcript.txt").write_text(
        "$ folderchat add fixtures/corpus\n" + text_add.replace("\r", "\n") + "\n\n"
        "$ folderchat drive add <the synthetic Drive for desktop mirror>\n"
        + text_drive.replace("\r", "\n") + "\n", encoding="utf-8")

    # ---- browser stage: the round-3 personality UI — the closed disclosures,
    # the answer + one quote first, the where-disclosures, share — recorded ----
    asserted_copy: set[str] = set()

    def copy_on_screen(text: str, where: str) -> None:
        """Assert one of the personality's own strings is on screen."""
        assert text in where, f"the personality's copy must render: {text!r}"
        asserted_copy.add(text)

    srv = start_server(data_dir)
    markers: list[dict] = []
    t0 = time.monotonic()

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
        page.set_default_timeout(180_000)

        def pace(ms: int) -> None:
            page.wait_for_timeout(ms)

        def turn(i: int):
            """The i-th (0-based) turn article in the thread."""
            return page.locator("#answer-area > .turn").nth(i)

        def ask(question: str) -> None:
            page.locator("#question").scroll_into_view_if_needed()
            page.click("#question")
            # the app leaves the previous turn's text in the box (app.js never
            # clears it); a real user starting the next turn selects it first
            # — keyboard.type APPENDS if the textarea is not cleared
            page.keyboard.press("ControlOrMeta+a")
            page.keyboard.type(question, delay=45)
            pace(350)
            page.click("#ask-btn")

        # 3. sources: both sources as calm cards, paths behind the where
        # disclosures, the Drive list behind its own disclosure
        page.goto(f"{srv.base}/sources")
        pace(700)
        body = page.locator("#sources-area").inner_text()
        assert "Google Drive (synced folder)" in body, body[:400]
        assert "corpus" in body, "the local folder shows its friendly name"
        full = page.locator("body").inner_text()
        copy_on_screen(COPY_TAGLINE, full)
        copy_on_screen(COPY_FOOTER, full)
        copy_on_screen(COPY_WHERE, body)
        copy_on_screen(COPY_FILES_SUMMARY, body)
        copy_on_screen(COPY_LISTED_ONLY, body)
        # the disclosures ship CLOSED (PERSONALITY §8/§9 — never the default view)
        assert page.locator("#sources-area details.disclosure[open]").count() == 0, \
            "every disclosure on the sources page must ship closed"
        # the Drive card: its full path behind the where-disclosure…
        drive_card = page.locator("div.source-card", has_text="Google Drive (synced folder)")
        drive_card.locator("details.source-files:not(.drive-files) summary").click()
        page.wait_for_timeout(500)
        assert "GoogleDrive-fixture@example.com" in drive_card.inner_text(), \
            "opening the where-disclosure must show the full synced-folder path"
        # …and its file list behind the files disclosure (the S2 receipt):
        # the Google-native notice visible, the untrusted email never shown
        page.locator("details.drive-files summary").click()
        page.wait_for_timeout(600)
        body = page.locator("#sources-area").inner_text()
        assert "Google-native file: connect Drive directly" in body, \
            "the Google-native notice must be visible in the listing"
        assert "Open in Drive" in body, "the shortcut's Drive link must be offered"
        assert "contractor@example.com" not in body, "the untrusted email must never be shown"
        pace(900)
        mark("sources-both-listed")

        # 4. the ask page's designed empty state; settings + internals behind
        # their closed disclosures
        page.goto(f"{srv.base}/")
        pace(500)
        assert page.locator("#thread-empty").count() == 1, \
            "the designed empty state must show while the thread is empty"
        assert page.locator("#answer-area > .turn").count() == 0
        empty_text = page.locator("#thread-empty").inner_text()
        copy_on_screen(COPY_EMPTY_TITLE, empty_text)
        copy_on_screen(COPY_EMPTY_BODY, empty_text)
        full = page.locator("body").inner_text()
        copy_on_screen(COPY_TRANSIENCE, full)
        settings = page.locator("#answer-settings")
        assert settings.count() == 1 and not settings.get_attribute("open"), \
            "the Answer settings disclosure must ship closed"
        copy_on_screen(COPY_SETTINGS, full)
        pace(1000)
        mark("ask-empty")

        # 5. turn 1: the answer and its ONE highlighted quote first; the
        # found disclosure opened on camera (the internals' one home), closed
        ask(Q1)
        page.wait_for_selector("#answer-area > .turn:nth-child(1) .result-block")
        pace(700)
        t1 = turn(0)
        assert "$500" in t1.inner_text(), \
            "the gold value must surface in the streamed result"
        assert t1.locator(".passage").count() >= 1, "the one highlighted quote must render"
        assert t1.locator(".result-block > .answer").count() == 1, \
            "the answer sentence must lead the result block"
        share_1 = t1.locator(".share-text").text_content() or ""
        assert "file://" in share_1, "a local answer must link the machine-local file (D4)"
        found = t1.locator(".result-block > details.disclosure")
        assert found.count() == 1 and not found.get_attribute("open"), \
            "'How this answer was found' must ship closed (the R3 default view)"
        found.locator("summary").click()
        page.wait_for_timeout(700)
        copy_on_screen(COPY_FOUND, found.inner_text())
        assert "Quotes first" in found.inner_text(), \
            "the opened found disclosure explains the quotes-first design"
        found.locator("summary").click()  # closed again — the quiet default
        pace(1200)
        mark("turn1-answered")

        # 6. turn 2: the context-dependent follow-up — resolved BEFORE
        # retrieval, the calm librarian's own rewrite sentence visible
        ask(FOLLOWUP)
        page.wait_for_selector("#answer-area > .turn:nth-child(2) .result-block")
        pace(700)
        t2 = turn(1)
        blob2 = t2.inner_text()
        assert FOLLOWUP in blob2, "the user's own follow-up wording must render"
        copy_on_screen(COPY_INTERPRETED, blob2)
        copy_on_screen(COPY_INTERPRETED_SRC, blob2)
        assert Q_RESOLVED in blob2, f"the exact resolved question must show:\n{blob2[:400]}"
        assert "travel_policy_2024_archived.md" in blob2, \
            f"turn 2 must cite the 2024 policy (resolved retrieval):\n{blob2[:500]}"
        assert "$400" in blob2, "the 2024 archived cap must surface in the answer"
        pace(1400)
        mark("turn2-followup-answered")

        # 7. the theme toggle — the same conversation in the deep dark theme
        page.click("#theme-toggle")
        page.wait_for_timeout(400)
        assert page.evaluate(
            "document.documentElement.getAttribute('data-theme')") == "dark", \
            "the toggle must switch the theme (the persisted choice)"
        assert page.evaluate(
            "document.getElementById('theme-toggle').getAttribute('aria-pressed')") == "true"
        assert page.locator("#answer-area > .turn").count() == 2, \
            "the whole conversation must still be there in the dark theme"
        pace(2000)
        mark("theme-dark-shown")

        # 8. open turn 2's citation — the viewer at the cited page, its
        # location behind the where-disclosure (opened on camera)
        t2.locator(".cite-link").first.click()
        page.wait_for_selector("#cited")
        assert "/view/" in page.url, f"the citation must open the server viewer: {page.url}"
        assert "travel_policy_2024_archived.md" in page.inner_text(".viewer-meta"), \
            "the viewer must show the cited 2024 policy file"
        assert len(page.inner_text("#cited")) > 20, "the viewer must show the cited passage"
        where = page.locator("main details.disclosure") if page.locator(
            "main details.disclosure").count() else page.locator("details.disclosure")
        assert where.count() == 1 and not where.get_attribute("open"), \
            "the viewer's where-disclosure must ship closed"
        where.locator("summary").click()
        page.wait_for_timeout(500)
        full = page.locator("body").inner_text()
        copy_on_screen(COPY_WHERE, full)
        copy_on_screen(COPY_LOCAL_WHERE, full)
        assert "corpus" in full, "the opened where-disclosure shows the machine-local path"
        pace(1600)
        mark("citation-viewer-local")

        # 9. back to the thread (the nav click; the conversation restores
        # from the transient spool), then turn 3: the Drive question
        page.click("nav a[href='/']")
        page.wait_for_selector("#answer-area > .turn", timeout=30_000)
        assert page.locator("#answer-area > .turn").count() == 2, \
            "the thread must restore from the spool after the viewer round trip"
        assert page.locator("#thread-empty").count() == 0, \
            "the restored thread must not show the empty state"
        pace(500)
        ask(Q_DRIVE)
        page.wait_for_selector("#answer-area > .turn:nth-child(3) .result-block")
        pace(700)
        t3 = turn(2)
        share_3 = t3.locator(".share-text").text_content() or ""
        assert DRIVE_LOCATION in share_3, \
            f"the synced Drive file must be cited by its readable location:\n{share_3[:400]}"
        assert "45" in t3.inner_text(), "the per-diem gold value must surface"
        pace(1200)
        mark("ask-drive-answered")

        # 10. copy turn 3's answer — quoted citations + links on the
        # clipboard, the button's own 'Copied' confirmation
        share_btn = t3.locator("#share-btn")
        expected = t3.locator(".share-text").text_content() or ""
        assert "[1]" in expected and '"' in expected, expected[:300]
        assert "recipients need Drive permission to open it" in expected, \
            "the synced-Drive share text must flag the permission requirement (A10)"
        share_btn.scroll_into_view_if_needed()
        pace(300)
        share_btn.click()
        page.wait_for_timeout(700)
        clip = page.evaluate("navigator.clipboard.readText()")
        assert clip == expected, "clipboard != rendered share text (A09)"
        assert share_btn.inner_text() == COPY_COPIED, \
            "the copy must be confirmed in the button's own words"
        copy_on_screen(COPY_COPIED, share_btn.inner_text())
        pace(1300)
        mark("share-copied")

        # 11. open the Drive citation — the where-disclosure opens on the
        # readable Drive location + the permission note
        drive_link = t3.locator(".passage .cite-link", has_text="expense_policy.md")
        if drive_link.count() == 0:
            drive_link = t3.locator(".passage .cite-link").first
        else:
            drive_link = drive_link.first
        drive_link.click()
        page.wait_for_selector("#cited")
        assert "/view/" in page.url, f"the Drive citation must open the viewer: {page.url}"
        where = page.locator("main details.disclosure") if page.locator(
            "main details.disclosure").count() else page.locator("details.disclosure")
        where.locator("summary").click()
        page.wait_for_timeout(500)
        full = page.locator("body").inner_text()
        copy_on_screen(COPY_WHERE, full)
        copy_on_screen(COPY_SYNCED_WHERE, full)
        assert DRIVE_LOCATION in full, \
            "the opened where-disclosure must show the readable Drive location"
        pace(1600)
        mark("citation-viewer-drive")

        context.close()  # finalises the video file
        video = page.video
        video_path = video.path()
        browser.close()
    stop_server(srv)

    webm = pathlib.Path(video_path)
    assert webm.is_file() and webm.stat().st_size > 100_000, \
        f"the recorded video looks empty: {webm}"
    shutil.copy2(webm, OUT / "browser.webm")
    (OUT / "markers.json").write_text(
        json.dumps({"browser_stage_duration_s": round(time.monotonic() - t0, 2),
                    "events": markers}, indent=1), encoding="utf-8")
    (OUT / "personality-copy.json").write_text(
        json.dumps(sorted(asserted_copy), indent=1), encoding="utf-8")
    print(f"demo-r3 driver OK: video={OUT / 'browser.webm'} "
          f"({(OUT / 'browser.webm').stat().st_size} bytes), "
          f"terminal stages: add={session_add['duration_s']}s drive={session_drive['duration_s']}s, "
          f"personality copy asserted in-run: {len(asserted_copy)} strings, "
          f"browser markers: {[m['label'] for m in markers]}")
