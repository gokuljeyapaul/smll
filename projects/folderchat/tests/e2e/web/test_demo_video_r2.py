"""A35/O07 — the round-2 demo video driver: ONE continuous real run, recorded.

The R2-demo deliverable `docs/demo/folderchat-demo-r2.mp4` (≤ 15 MB, 720p,
built by `scripts/make_demo_video_r2.py`) is cut from THIS recording, so the
driver runs the finished app end to end — the conversational, polished UI
(#110 thread + #111 design pass) — with in-run assertions at every stage:
the video is a recording of a PASSING run, never a re-enactment.

Stages (one chronological run against ONE fresh data dir):
  terminal (real pty capture, rendered with real timing by the builder):
    1. `folderchat add fixtures/corpus`       — add the local folder (UC01)
    2. `folderchat drive add <mirror copy>`   — add the synced Drive folder,
       zero setup (UC02); the fixture mirror is copied to scratch first (the
       committed fixture is never touched).
  browser (Playwright Chromium 1280x720, recordVideo — the chat thread UI):
    3. /sources — both sources listed with their counts, the Google-native
       notice visible, the untrusted email never shown
    4. the ask page's designed empty state (the #111 pass)
    5. turn 1: "What is the travel reimbursement limit?" — streamed passages
       with numbered citations
    6. turn 2: "and what about the 2024 one?" — resolved in thread context
       BEFORE retrieval, the "Interpreted as" rewrite visible, the 2024
       policy cited (UC15)
    7. the #111 theme toggle — the same conversation in the deep dark theme
    8. open turn 2's citation — the server's viewer at the cited page (UC07)
    9. back to the thread (restored from the transient spool), then turn 3:
       the Drive question — the synced Drive file cited with its readable
       Drive location
   10. share turn 3's answer — plain text with quoted citations + links
       copied to the clipboard (UC06)
   11. open the Drive citation — the viewer shows the Drive source

Markers (wall-clock, one per stage boundary) and the raw terminal sessions
are written to FOLDERCHAT_DEMO_VIDEO_DIR (default .cache/demo-video/r2) for
the video builder. slow+bench markers: the recording is a building-host
evidence stage (CI re-runs the app suites; it does not re-record the demo).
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
                                  PROJECT_ROOT / ".cache" / "demo-video" / "r2"))
Q1 = "What is the travel reimbursement limit?"
FOLLOWUP = "and what about the 2024 one?"
Q_RESOLVED = "What is the travel reimbursement limit for the 2024 one?"
Q_DRIVE = "What is the per-diem meal reimbursement limit?"
DRIVE_LOCATION = "Google Drive › My Drive › Policies › expense_policy.md"
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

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


def test_a35_r2_real_end_to_end_demo_recorded(tmp_path):
    OUT.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "folderchat-demo-r2-data"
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

    # ---- browser stage: the chat thread — ask, follow up, both themes,
    # cite, view, share — recorded ----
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
            page.keyboard.press("ControlOrMeta+a")
            page.keyboard.type(question, delay=45)
            pace(350)
            page.click("#ask-btn")

        # 3. sources: both sources listed
        page.goto(f"{srv.base}/sources")
        pace(700)
        body = page.locator("#sources-area").inner_text()
        assert "Google Drive (synced folder)" in body, body[:400]
        # <details> excludes collapsed content from inner_text — expand it first
        # (the S2 receipt), which also shows the listed files in the video
        page.locator("details.drive-files summary").click()
        page.wait_for_timeout(600)
        body = page.locator("#sources-area").inner_text()
        assert "Google-native file: connect Drive directly" in body, \
            "the Google-native notice must be visible in the listing"
        assert "contractor@example.com" not in body, "the untrusted email must never be shown"
        mark("sources-both-listed")

        # 4. the ask page's designed empty state (the #111 pass)
        page.goto(f"{srv.base}/")
        pace(500)
        assert page.locator("#thread-empty").count() == 1, \
            "the designed empty state must show while the thread is empty"
        assert page.locator("#answer-area > .turn").count() == 0
        pace(1000)
        mark("ask-empty")

        # 5. turn 1: the first question — streamed passages with citations
        ask(Q1)
        page.wait_for_selector("#answer-area > .turn:nth-child(1) .result-block")
        pace(700)
        t1 = turn(0)
        assert "$500" in t1.inner_text(), \
            "the gold value must surface in the streamed result"
        assert t1.locator(".passage").count() >= 1, "passage cards must render in the turn"
        share_1 = t1.locator(".share-text").text_content() or ""
        assert "file://" in share_1, "a local answer must link the machine-local file (D4)"
        pace(1200)
        mark("turn1-answered")

        # 6. turn 2: the context-dependent follow-up — resolved BEFORE retrieval
        ask(FOLLOWUP)
        page.wait_for_selector("#answer-area > .turn:nth-child(2) .result-block")
        pace(700)
        t2 = turn(1)
        blob2 = t2.inner_text()
        assert FOLLOWUP in blob2, "the user's own follow-up wording must render"
        assert "Interpreted as" in blob2, \
            "the resolved standalone question must be visible (A28)"
        assert Q_RESOLVED in blob2, f"the exact resolved question must show:\n{blob2[:400]}"
        assert "travel_policy_2024_archived.md" in blob2, \
            f"turn 2 must cite the 2024 policy (resolved retrieval):\n{blob2[:500]}"
        assert "$400" in blob2, "the 2024 archived cap must surface in the answer"
        pace(1400)
        mark("turn2-followup-answered")

        # 7. the #111 theme toggle — the same conversation in the deep dark theme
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

        # 8. open turn 2's citation — the server's viewer at the cited page
        t2.locator(".cite-link").first.click()
        page.wait_for_selector("#cited")
        assert "/view/" in page.url, f"the citation must open the server viewer: {page.url}"
        assert "travel_policy_2024_archived.md" in page.inner_text(".viewer-meta"), \
            "the viewer must show the cited 2024 policy file"
        assert len(page.inner_text("#cited")) > 20, "the viewer must show the cited passage"
        pace(1600)
        mark("citation-viewer-local")

        # 9. back to the thread (the nav click; the conversation restores from
        # the transient spool), then turn 3: the Drive question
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

        # 10. share turn 3's answer — copied to the clipboard
        share_btn = t3.locator("#share-btn")
        expected = t3.locator(".share-text").text_content() or ""
        assert "[1]" in expected and '"' in expected, expected[:300]
        assert "recipients need Drive permission" in expected, \
            "the synced-Drive share text must flag the permission requirement (A10)"
        share_btn.scroll_into_view_if_needed()
        pace(300)
        share_btn.click()
        page.wait_for_timeout(700)
        clip = page.evaluate("navigator.clipboard.readText()")
        assert clip == expected, "clipboard != rendered share text (A09)"
        assert "Copied" in share_btn.inner_text(), \
            "the copy must be confirmed in the UI"
        pace(1300)
        mark("share-copied")

        # 11. open the Drive citation in the viewer
        drive_link = t3.locator(".passage .cite-link", has_text="expense_policy.md")
        if drive_link.count() == 0:
            drive_link = t3.locator(".passage .cite-link").first
        else:
            drive_link = drive_link.first
        drive_link.click()
        page.wait_for_selector("#cited")
        assert "/view/" in page.url, f"the Drive citation must open the viewer: {page.url}"
        # R3 (S9): where the file lives sits behind the viewer's disclosure
        # (PERSONALITY §8/§9) — open it, then the readable location is visible
        page.locator("#cited ~ details.disclosure summary, "
                     "details.disclosure:has(#cited) summary, "
                     "main details.disclosure summary").last.click()
        assert DRIVE_LOCATION in page.inner_text("body"), \
            "the viewer must show the Drive source by its readable location"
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
    print(f"demo-r2 driver OK: video={OUT / 'browser.webm'} "
          f"({(OUT / 'browser.webm').stat().st_size} bytes), "
          f"terminal stages: add={session_add['duration_s']}s drive={session_drive['duration_s']}s, "
          f"browser markers: {[m['label'] for m in markers]}")
