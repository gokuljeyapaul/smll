"""A19/O04 — the demo video driver: ONE continuous real run, recorded.

The S5 deliverable `docs/demo/folderchat-demo.mp4` (≤ 15 MB, 720p, built by
`scripts/make_demo_video.py`) is cut from THIS recording, so the driver runs
the real product end to end with in-run assertions — the video is a recording
of a PASSING run, never a re-enactment.

Stages (one chronological run against ONE fresh data dir):
  terminal (real pty capture, rendered with real timing by the builder):
    1. `folderchat add fixtures/corpus`          — add the local folder (UC01)
    2. `folderchat drive add <mirror copy>`      — add the synced Drive folder,
        zero setup (UC02); the fixture mirror is copied to scratch first (the
        committed fixture is never touched).
  browser (Playwright Chromium 1280x720, recordVideo):
    3. /sources — both sources listed with their counts
    4. ask a local-folder question — streamed cited passages (UC04)
    5. click the citation — the server's viewer opens the source at the page (UC07)
    6. ask a Drive question — the Drive file is cited with its readable location
    7. click the Drive citation — the viewer shows the Drive source
    8. Share answer — the share text (plain text, quoted citations, links) is
       copied to the clipboard (UC06)

Markers (wall-clock, one per stage boundary) and the raw terminal session are
written to FOLDERCHAT_DEMO_VIDEO_DIR (default .cache/demo-video/s5) for the
video builder. slow+bench markers: the recording is a building-host evidence
stage (CI re-runs the app suites; it does not re-record the demo).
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
                                  PROJECT_ROOT / ".cache" / "demo-video" / "s5"))
QUESTION_LOCAL = "What is the travel reimbursement limit?"
QUESTION_DRIVE = "What is the per-diem meal reimbursement limit?"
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


def test_a19_real_end_to_end_demo_recorded(tmp_path):
    OUT.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "folderchat-demo-data"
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

    # ---- browser stage: ask, cite, view, share — recorded ----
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

        # 3. sources: both sources listed
        page.goto(f"{srv.base}/sources")
        pace(600)
        body = page.locator("#sources-area").inner_text()
        assert "Google Drive (synced folder)" in body, body[:400]
        # <details> excludes collapsed content from inner_text — expand it first
        # (the S2 receipt), which also shows the listed files in the video
        page.locator("details.drive-files summary").click()
        page.wait_for_timeout(500)
        body = page.locator("#sources-area").inner_text()
        assert "Google-native file: connect Drive directly" in body, \
            "the Google-native notice must be visible in the listing"
        assert "contractor@example.com" not in body, "the untrusted email must never be shown"
        mark("sources-both-listed")

        # 4. ask a local-folder question — streamed cited passages
        page.goto(f"{srv.base}/")
        pace(500)
        page.click("#question")
        page.keyboard.type(QUESTION_LOCAL, delay=35)
        pace(300)
        page.click("#ask-btn")
        page.wait_for_selector("#final .share-text", state="attached")
        share_local = page.text_content("#share-text") or ""
        assert "$500" in page.locator("#answer-area").inner_text(), \
            "the gold value must surface in the streamed result"
        assert "file://" in share_local, "a local answer must link the machine-local file (D4)"
        pace(1200)
        mark("ask-local-answered")

        # 5. open the local citation in the server's viewer
        page.locator(".cite-link").first.click()
        page.wait_for_selector("#cited")
        assert "/view/" in page.url, f"the citation must open the server viewer: {page.url}"
        assert len(page.inner_text("#cited")) > 20, "the viewer must show the cited passage"
        pace(1500)
        mark("citation-viewer-local")

        # 6. ask a Drive question — the synced Drive file is cited
        page.goto(f"{srv.base}/")
        pace(500)
        page.click("#question")
        page.keyboard.type(QUESTION_DRIVE, delay=35)
        pace(300)
        page.click("#ask-btn")
        page.wait_for_selector("#final .share-text", state="attached")
        share_drive = page.text_content("#share-text") or ""
        assert "Google Drive › My Drive › Policies › expense_policy.md" in share_drive, \
            share_drive[:400]
        pace(1200)
        mark("ask-drive-answered")

        # 7. open the Drive citation in the viewer
        page.locator(".passage .cite-link").first.click()
        page.wait_for_selector("#cited")
        # R3 (S9): where the file lives sits behind the viewer's disclosure
        # (PERSONALITY §8/§9) — open it for the readable Drive location
        page.locator("main details.disclosure summary").last.click()
        assert "Google Drive › My Drive › Policies › expense_policy.md" in page.inner_text("body")
        pace(1500)
        mark("citation-viewer-drive")

        # 8. share: the plain-text answer with quoted citations + links is copied
        page.goto(f"{srv.base}/")
        pace(400)
        page.click("#question")
        page.keyboard.type(QUESTION_LOCAL, delay=35)
        pace(200)
        page.click("#ask-btn")
        page.wait_for_selector("#final .share-text", state="attached")
        expected = page.text_content("#share-text") or ""
        assert "[1]" in expected and '"' in expected, expected[:300]
        page.click("#share-btn")
        page.wait_for_timeout(600)
        clip = page.evaluate("navigator.clipboard.readText()")
        assert clip == expected, "clipboard != rendered share text (A09)"
        assert "opens only on the machine running folderchat" in clip, \
            "share text must flag local links (A10)"
        pace(1500)
        mark("share-copied")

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
    print(f"demo driver OK: video={OUT / 'browser.webm'} "
          f"({(OUT / 'browser.webm').stat().st_size} bytes), "
          f"terminal stages: add={session_add['duration_s']}s drive={session_drive['duration_s']}s, "
          f"browser markers: {[m['label'] for m in markers]}")
