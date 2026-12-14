#!/usr/bin/env python3
"""Build docs/demo/inboxpilot-demo.mp4 (the Demo2 re-record) from the Demo2
demo driver's raw capture (.cache/demo-video/demo2): the real pty terminal
sessions (rendered with their real timing) + the Playwright Chromium
1280x720 recording of the browser flow on the CURRENT UI, cut by the
driver's markers, captioned, time-compressed ONLY on inherently slow stages
with the factor computed from the REAL measured durations and printed on
screen, hard-encoded to the plan's budget (<= 15 MB, 720p) with a GIF
comparison and the video manifest.

The Demo2 re-record (the owner's Telegram instruction, 2026-12-14: "Please
rerun demos on the projects changed and update the demo video too please")
records the CURRENT shipped app — the CASCADE default triage (I184: the
rules decide the confident threads, the pinned local model labels the
residue — the repo's first general-model win), the TWO-STEP approval (I149:
the approve renders the confirmation with the exact effect and its digest;
only the execute runs the APPEND), and the self-hosted Nunito Sans OFL font
(I156). It OVERWRITES the S8-era record at the SAME path per the owner's
keep-the-latest rule (the postclip DV2 precedent); the retirement is
recorded in the manifest's supersedes entry.

Honesty rules (demo-video-capture skill + plan A21):
  - every frame comes from THIS run's real capture; nothing is re-enacted;
  - input-side -ss/-t only (output-side cuts after setpts drop every frame);
  - compression factors are computed from the REAL measured durations and
    disclosed on screen for every compressed segment; factor 1 (natural
    pace) is captioned as such, never silently; the cascade triage is an
    inherently slow stage (a real CPU model on the residue) — whatever it
    measured is what is shown and recorded;
  - the manifest records sha256/size/duration/segments/factors + the junit
    testcase of the driver whose run the video records;
  - the size budget is a hard gate: exit non-zero if blown.

This build runs ONLY inside scripts/run_demo2_final_evidence.sh's
demo-video-builder stage, after the driver passed — the committed recording
is the GREEN evidence run's, never a dev attempt.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
# resolve(): the concat demuxer resolves list entries relative to the LIST
# FILE's directory, so relative OUT paths must be made absolute up front.
OUT = pathlib.Path(os.environ.get("INBOXPILOT_DEMO_VIDEO_DIR",
                                   ROOT / ".cache" / "demo-video" / "demo2")).resolve()
DEMO = ROOT / "docs" / "demo"
EV = ROOT / "docs" / "evidence" / "Demo2"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SIZE_BUDGET = 15 * 1024 * 1024
ENC = ["-vcodec", "libx264", "-profile:v", "baseline", "-level", "3.0", "-pix_fmt", "yuv420p",
       "-r", "15", "-an", "-crf", "30", "-preset", "veryfast"]
# target shown seconds per terminal stage; a session slower than its target
# is time-compressed by the computed factor (disclosed); a faster one runs
# at natural pace (factor 1) — the record never speeds a stage up silently.
# Demo2: the triage stage's target is raised (8 s) — the cascade default is
# an inherently slow stage by measurement (the S8-era rules triage ran under
# a second; the cascade asks the local model on the rules-unsure residue),
# and its output (the two arms visible + the engine=cascade summary) earns
# the extra shown time; the factor is computed from the real duration and
# printed on screen either way. The sync stages carry the same reality: an
# unsure arrival asks the model mid-pass (the S8-era rules sync ran ~1 s).
TERMINAL_SHOWN = {"import-demo": 4.0, "import-multilingual": 3.0, "triage": 8.0,
                  "summary": 4.0, "actions": 4.0, "connect": 3.0,
                  "sync-inbox": 5.0, "sync-archive": 4.0, "sync-incremental": 4.0}
# the labels the driver's sessions arrive in, in order (terminal-sessions.json)
SESSION_LABELS = ["import-demo", "import-multilingual", "triage", "summary", "actions",
                  "connect", "sync-inbox", "sync-archive", "sync-incremental"]
# per-stage on-screen disclosure of what the CURRENT app does there (the
# record shows the shipped behavior, and says so)
STAGE_NOTES = {
    "triage": "the CASCADE default: rules decide the confident threads; "
              "the local model labels the rest",
    "sync-inbox": "arrivals are triaged as they arrive — the cascade default applies",
    "sync-archive": "one folder per command; arrivals triaged on arrival",
    "sync-incremental": "the new arrival is triaged on arrival — the cascade default applies",
}
# the S8-era record this re-record retires (the keep-the-latest rule; the
# values are the S8 manifest's committed record, retired by THIS re-record)
SUPERSEDES = {
    "file": "docs/demo/inboxpilot-demo.mp4",
    "sha256": "5b014e64e0af052b6e6f0554aabf694c25b59262829075552e5f6053980a2e15",
    "size_bytes": 1001655,
    "duration_s": 51.4,
    "recorded_on_commit": "7aebb3add3132d84cc20875ece8b978a18d446e5",
    "retired_by": "the owner's keep-the-latest rule (the postclip DV2 same-path "
                  "precedent) at the owner's demo re-record instruction "
                  "(Telegram, 2026-12-14: \"Please rerun demos on the projects "
                  "changed and update the demo video too please\") — the S8-era "
                  "record predates the review's changes (the one-click approval, "
                  "the OS web font, the rules-only triage default); the Demo2 "
                  "re-record replaces it at the same path",
}

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def ffprobe_json(path: pathlib.Path) -> dict:
    p = sh(["ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height:format=duration",
            "-of", "json", str(path)])
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def textfile(tmp: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = tmp / name
    p.write_text(text, encoding="utf-8")
    return p


def _color(c: int | str) -> str:
    """ffmpeg drawtext wants 0xRRGGBB; python hex literals interpolate as
    decimals in f-strings (0xEAEAEA -> 15395562 -> Invalid argument)."""
    return f"0x{c:06X}" if isinstance(c, int) else str(c)


def drawtext(tf: pathlib.Path, *, font: str, size: int, color: int | str, x: int, y: int,
             box: bool = False, boxcolor: str = "black@0.55") -> str:
    d = (f"drawtext=fontfile={font}:textfile={tf}:fontsize={size}:fontcolor={_color(color)}"
         f":x={x}:y={y}")
    if box:
        d += f":box=1:boxcolor={boxcolor}:boxborderw=12"
    return d


def card_segment(build: pathlib.Path, name: str, title: str, subtitle: str,
                 sub2: str, dur: float) -> pathlib.Path:
    """A title/end card: dark bg, centred text. Identical codec params."""
    tf1 = textfile(build, f"{name}-t.txt", title)
    tf2 = textfile(build, f"{name}-s.txt", subtitle)
    tf3 = textfile(build, f"{name}-s2.txt", sub2)
    filt = (
        f"color=c=0x101820:s=1280x720:d={dur},format=yuv420p,"
        f"{drawtext(tf1, font=BOLD, size=58, color=0xEAEAEA, x=-1, y=250)},"
        f"{drawtext(tf2, font=BOLD, size=27, color=0x9EC1E3, x=-1, y=340)},"
        f"{drawtext(tf3, font=BOLD, size=20, color=0x777777, x=-1, y=640)}"
    )
    filt = filt.replace("x=-1", "x=(w-text_w)/2")
    out = build / f"seg-{name}.mp4"
    p = sh(["ffmpeg", "-y", "-f", "lavfi", "-i", filt, *ENC, "-t", f"{dur}", str(out)])
    assert p.returncode == 0 and out.stat().st_size > 1000, f"card {name}: {p.stderr[-500:]}"
    return out


def visible_lines(text: str, keep: int = 14) -> list[str]:
    text = ANSI_RE.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.rstrip() for ln in text.split("\n") if ln.strip()]
    return lines[-keep:]


def terminal_segment(build: pathlib.Path, session: dict, label: str, command_display: str,
                     target_shown: float) -> tuple[pathlib.Path, dict]:
    """Render the real pty session: screens of its real captured output at its
    real chunk times, compressed by the computed factor ONLY when the real
    session exceeds its target shown time (disclosed on screen either way)."""
    real = float(session["duration_s"])
    factor = max(1, round(real / target_shown)) if target_shown > 0 else 1
    shown = round(real / factor, 2)
    chunks = session["chunks"]
    # screens at real fractions of the session: the command, then ~4 progress
    # screens at the real chunk boundaries nearest 20/40/60/80%, then the end
    marks = [0.15, 0.35, 0.55, 0.75]
    times = []
    for frac in marks:
        want = real * frac
        best = min((c["t"] for c in chunks), key=lambda t: abs(t - want), default=want)
        if best not in times:
            times.append(best)
    screens: list[tuple[float, str]] = []
    for t in times:
        acc = "".join(c["text"] for c in chunks if c["t"] <= t)
        screens.append((t, "\n".join(visible_lines(command_display + "\n" + acc))))
    acc = "".join(c["text"] for c in chunks)
    screens.append((real, "\n".join(visible_lines(command_display + "\n" + acc))))
    # dedupe identical consecutive screens
    dedup: list[tuple[float, str]] = []
    for t, s in screens:
        if not dedup or dedup[-1][1] != s:
            dedup.append((t, s))
    seg_dir = build / f"term-{label}"
    seg_dir.mkdir(exist_ok=True)
    note = STAGE_NOTES.get(label, "")
    parts: list[pathlib.Path] = []
    prev_t = 0.0
    shown_actual = 0.0
    for i, (t, screen_text) in enumerate(dedup):
        # the FINAL screen (the command's real summary output) always gets a
        # meaningful share of the shown time — it must be readable, not a flash
        if i == len(dedup) - 1:
            dur = max(1.6, (t - prev_t) / factor, shown * 0.45)
        else:
            dur = max(0.5, (t - prev_t) / factor)
        shown_actual += dur
        tf = textfile(seg_dir, f"screen{i}.txt", screen_text)
        if factor > 1:
            cap = (f"terminal — real session ×{factor} time-compression "
                   f"(real {real:.0f}s, shown {shown:.0f}s); full transcript committed")
        else:
            cap = (f"terminal — real session at natural pace "
                   f"(real {real:.0f}s); full transcript committed")
        if note:
            cap = cap + " | " + note
        capf = textfile(seg_dir, f"cap{i}.txt", cap)
        filt = (f"color=c=0x0B0E14:s=1280x720:d={dur},format=yuv420p,"
                f"{drawtext(tf, font=MONO, size=21, color=0xD8DEE9, x=56, y=44)},"
                f"{drawtext(capf, font=BOLD, size=20, color=0x9EC1E3, x=56, y=668, box=True)}")
        part = seg_dir / f"part{i}.mp4"
        p = sh(["ffmpeg", "-y", "-f", "lavfi", "-i", filt, *ENC, "-t", f"{dur}", str(part)])
        assert p.returncode == 0 and part.stat().st_size > 1000, \
            f"terminal screen {label}/{i}: {p.stderr[-500:]}"
        parts.append(part)
        prev_t = t
    lst = textfile(seg_dir, "list.txt", "".join(f"file '{p}'\n" for p in parts))
    out = build / f"seg-terminal-{label}.mp4"
    p = sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])
    assert p.returncode == 0, p.stderr[-400:]
    meta = {"label": f"terminal-{label}", "source": "terminal (real pty session, rendered)",
            "real_duration_s": real, "shown_duration_s": round(shown_actual, 2),
            "compression_factor": factor,
            "caption": (f"$ {command_display} — ×{factor} time-compression"
                        if factor > 1 else f"$ {command_display} — natural pace")}
    return out, meta


def browser_segment(build: pathlib.Path, webm: pathlib.Path, start_s: float, end_s: float,
                    label: str, caption: str) -> tuple[pathlib.Path, dict]:
    # input-side cut only: -ss/-t BEFORE -i (output-side cuts after setpts
    # drop every frame — the empty-mp4 trap)
    start = max(0.0, start_s - 0.3)
    dur = max(0.5, end_s - start)
    tf = textfile(build, f"cap-{label}.txt", caption)
    vf = (f"scale=1280:720:force_original_aspect_ratio=decrease,"
          f"pad=1280:720:(ow-iw)/2:(oh-ih)/2,fps=15,"
          f"drawtext=fontfile={BOLD}:textfile={tf}:fontsize=22:fontcolor=0xEAEAEA:x=48:y=652"
          f":box=1:boxcolor=black@0.55:boxborderw=12")
    out = build / f"seg-{label}.mp4"
    p = sh(["ffmpeg", "-y", "-ss", f"{start:.2f}", "-t", f"{dur:.2f}", "-i", str(webm),
            "-vf", vf, *ENC, str(out)])
    assert p.returncode == 0 and out.stat().st_size > 2000, \
        f"browser segment {label} [{start:.1f}+{dur:.1f}]: {p.stderr[-600:]}"
    meta = {"label": label, "source": "browser (Playwright Chromium 1280x720 recordVideo)",
            "real_duration_s": round(dur, 2), "shown_duration_s": round(dur, 2),
            "compression_factor": 1, "caption": caption}
    return out, meta


def main() -> int:
    assert OUT.is_dir(), f"raw capture missing at {OUT} — run the demo driver first"
    sessions = json.loads((OUT / "terminal-sessions.json").read_text(encoding="utf-8"))
    markers = json.loads((OUT / "markers.json").read_text(encoding="utf-8"))
    personality_copy = json.loads((OUT / "personality-copy.json").read_text(encoding="utf-8"))
    webm = OUT / "browser.webm"
    assert webm.is_file(), "browser.webm missing"
    assert len(sessions) == len(SESSION_LABELS), \
        f"expected {len(SESSION_LABELS)} terminal sessions, got {len(sessions)}"
    ms = {m["label"]: m["t"] / 1000.0 for m in markers["events"]}
    browser_dur = float(ffprobe_json(webm)["format"]["duration"])
    loadavg = {}
    if (OUT / "loadavg.json").is_file():
        raw = json.loads((OUT / "loadavg.json").read_text(encoding="utf-8"))
        loadavg = {"recorded_at": raw.get("recorded_at"),
                   "terminal_stages": [{"stage": s["stage"], "real_duration_s": s["duration_s"],
                                        "loadavg_before": s["loadavg_before"],
                                        "loadavg_after": s["loadavg_after"]}
                                       for s in raw.get("stages", [])],
                   "browser_stage": markers.get("browser_stage_loadavg"),
                   "note": "the host is a 4-CPU cgroup with variable co-tenant load; "
                           "per-stage loadavg recorded raw (the driver wrote loadavg.json)"}

    build = OUT / "build"
    if build.exists():
        subprocess.run(["rm", "-rf", str(build)], check=True)
    build.mkdir(parents=True)
    segs: list[pathlib.Path] = []
    manifest_segments: list[dict] = []

    segs.append(card_segment(build, "title", "inboxpilot",
                             "Reply when you're ready. Nothing sends without you.",
                             "a real recorded run of the CURRENT app — the cascade triage, "
                             "the two-step approval, the bundled font; every "
                             "time-compressed stage is labelled, everything else "
                             "natural pace", 3.4))

    # the command display per terminal label (what a user typed)
    CMDS = {"import-demo": "inboxpilot import fixtures/mailboxes/demo.mbox",
            "import-multilingual": "inboxpilot import fixtures/mailboxes/multilingual.mbox",
            "triage": "inboxpilot triage",
            "summary": "inboxpilot summary",
            "actions": "inboxpilot actions",
            "connect": "inboxpilot connect --no-keyring",
            "sync-inbox": "inboxpilot sync --folders INBOX",
            "sync-archive": "inboxpilot sync --folders Archive",
            "sync-incremental": "inboxpilot sync --folders INBOX   # a new message arrived"}
    for label, session in zip(SESSION_LABELS, sessions, strict=True):
        seg, meta = terminal_segment(build, session, label, CMDS[label],
                                     TERMINAL_SHOWN[label])
        segs.append(seg)
        manifest_segments.append(meta)

    flow = [
        ("connect", 0.0, ms["connect-shown"],
         "Connect — one mailbox at a time; the password lives in the keyring or env, "
         "never in the app"),
        ("inbox", ms["connect-shown"], ms["inbox-shown"],
         "The inbox — needs-reply first; Sync now the one primary; the model choice "
         "behind 'How this works'"),
        ("briefing", ms["inbox-shown"], ms["briefing-shared"],
         "The daily briefing — the three sections, every entry a real thread link; "
         "Share copies the plain text"),
        ("thread-draft", ms["briefing-shared"], ms["thread-draft-preview"],
         "A thread — the summary quotes, the actions with dates, the EXACT operation "
         "approval will run; the draft edited on camera"),
        ("approval-confirmation", ms["thread-draft-preview"], ms["approval-confirmation"],
         "Approve, step one — the confirmation shows the exact effect and this exact "
         "draft's fingerprint; the mailbox is still untouched"),
        ("draft-executed", ms["approval-confirmation"], ms["draft-approved"],
         "Execute, step two — the draft lands in the Drafts folder; nothing sends"),
        ("draft-exactly-once", ms["draft-approved"], ms["draft-refused-exactly-once"],
         "Exactly once — the second approval is refused; the mailbox is untouched"),
        ("language-notice", ms["draft-refused-exactly-once"], ms["language-notice"],
         "A below-bar language — the human notice on screen; the code stays behind "
         "the disclosure"),
        ("offline-banner", ms["language-notice"], ms["offline-banner"],
         "Offline — the banner shows the exact copy; summaries and drafts still work"),
        ("back-online", ms["offline-banner"], min(ms["back-online"] + 1.2, browser_dur),
         "Back online — the banner clears itself"),
    ]
    for label, a, b, caption in flow:
        if b <= a:
            continue
        seg, meta = browser_segment(build, webm, a, b, label, caption)
        segs.append(seg)
        manifest_segments.append(meta)

    segs.append(card_segment(build, "end", "inboxpilot",
                             "the demo + manifest: docs/demo/ · the receipts: docs/evidence/Demo2/",
                             "re-run everything: bash scripts/verify.sh", 4.0))

    lst = textfile(build, "all.txt", "".join(f"file '{s}'\n" for s in segs))
    assembled = build / "assembled.mp4"
    p = sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
            str(assembled)])
    assert p.returncode == 0, p.stderr[-500:]

    DEMO.mkdir(parents=True, exist_ok=True)
    final = DEMO / "inboxpilot-demo.mp4"
    assembled_dur = float(ffprobe_json(assembled)["format"]["duration"])

    def remux_faststart(src: pathlib.Path, dst: pathlib.Path) -> None:
        r = sh(["ffmpeg", "-y", "-i", str(src), "-c", "copy", "-movflags", "+faststart", str(dst)])
        assert r.returncode == 0, r.stderr[-400:]

    size = assembled.stat().st_size
    if size <= SIZE_BUDGET:
        remux_faststart(assembled, final)
        crf_note = "CRF 30 one-pass (under budget directly)"
    else:
        # ladder: CRF 32, then a two-pass ABR to 14 MB
        p32 = build / "crf32.mp4"
        r = sh(["ffmpeg", "-y", "-i", str(assembled), *ENC[:-2], "-crf", "32", str(p32)])
        assert r.returncode == 0, r.stderr[-400:]
        if p32.stat().st_size <= SIZE_BUDGET:
            remux_faststart(p32, final)
            crf_note = "CRF 32 (second rung of the ladder)"
        else:
            target = int(14 * 1024 * 1024 * 8 / max(assembled_dur, 1))
            twopass = build / "twopass.mp4"
            r = sh(["ffmpeg", "-y", "-i", str(assembled), "-b:v", str(target),
                    "-pass", "1", "-an", "-vcodec", "libx264", "-profile:v", "baseline",
                    "-pix_fmt", "yuv420p", "-r", "15", "-f", "mp4", "/dev/null"])
            r2 = sh(["ffmpeg", "-y", "-i", str(assembled), "-b:v", str(target),
                     "-pass", "2", "-an", "-vcodec", "libx264", "-profile:v", "baseline",
                     "-pix_fmt", "yuv420p", "-r", "15", str(twopass)])
            assert r2.returncode == 0, r2.stderr[-400:]
            remux_faststart(twopass, final)
            crf_note = f"two-pass ABR to {target // 1000} kb/s (final rung)"

    size = final.stat().st_size
    if size > SIZE_BUDGET:
        print(f"make_demo_video_demo2: BUDGET BLOWN — {size} > {SIZE_BUDGET}; exit 1")
        return 1

    # GIF comparison (palettegen/paletteuse, 640px, 8fps) — kept in the raw
    # build dir (gitignored): the plan's committed artifact is the mp4; the
    # comparison is recorded by size in the manifest, honestly, either way.
    gif = OUT / "build" / "inboxpilot-demo.gif"
    r = sh(["ffmpeg", "-y", "-i", str(final), "-vf",
            "fps=8,scale=640:-1:flags=lanczos,palettegen=stats_mode=diff",
            str(build / "palette.png")])
    assert r.returncode == 0, r.stderr[-400:]
    r = sh(["ffmpeg", "-y", "-i", str(final), "-i", str(build / "palette.png"),
            "-lavfi", "fps=8,scale=640:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer",
            str(gif)])
    assert r.returncode == 0, r.stderr[-400:]

    probe = ffprobe_json(final)
    duration = round(float(probe["format"]["duration"]), 2)
    sha = hashlib.sha256(final.read_bytes()).hexdigest()
    git_sha = sh(["git", "rev-parse", "HEAD"], cwd=str(ROOT)).stdout.strip() or "unknown"
    git_branch = sh(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                    cwd=str(ROOT)).stdout.strip() or "unknown"
    compressed = [s for s in manifest_segments if (s.get("compression_factor") or 1) > 1]
    if compressed:
        comp_disclosure = (
            "the inherently slow stages are time-compressed with the factor computed "
            "from each stage's REAL measured duration and printed on screen for that "
            "segment (and recorded per segment here): "
            + ", ".join(f"{s['label']} ×{s['compression_factor']} "
                        f"(real {s['real_duration_s']}s -> shown {s['shown_duration_s']}s)"
                        for s in compressed)
            + "; every browser stage runs at natural pace (factor 1), captioned as such")
    else:
        comp_disclosure = ("every stage ran under its target shown time, so no segment "
                           "needed time-compression — factor 1 (natural pace) everywhere, "
                           "captioned as such on screen per segment and recorded here")
    doc = {
        "file": "docs/demo/inboxpilot-demo.mp4",
        "sha256": sha,
        "size_bytes": size,
        "size_budget_bytes": SIZE_BUDGET,
        "budget_check": "PASS (≤ 15 MB)" if size <= SIZE_BUDGET else "FAIL",
        "duration_s": duration,
        "resolution": f"{probe['streams'][0]['width']}x{probe['streams'][0]['height']}",
        "fps": 15,
        "codec": "H.264 Constrained Baseline, yuv420p, no audio",
        "encode": crf_note,
        "records": {
            "product": "inboxpilot — the CURRENT shipped app: the CASCADE default triage "
                       "(I184, the repo's first general-model win: rules decide the "
                       "confident threads, the pinned local model labels the rest — "
                       "0.7388 vs rules 0.5639 macro-F1), the TWO-STEP approval (I149: "
                       "the approve renders the confirmation with the exact effect and "
                       "its fingerprint; only the execute runs the APPEND), the "
                       "self-hosted Nunito Sans OFL font (I156); every visible string "
                       "from static/copy.json, internals behind closed disclosures, the "
                       "one primary action per screen; the other measured engines "
                       "(extractive summaries, rules actions, templates drafts)",
            "recorded_on_commit": git_sha,
            "branch": git_branch,
        },
        "segments": manifest_segments,
        "capture": {
            "terminal": "real pty sessions of the CLI import/triage/summary/actions and "
                        "the S3 connect/sync flow against the local fake IMAP test "
                        "server, rendered with their real chunk timing — triage runs "
                        "the CASCADE default (the summary line says engine=cascade; the "
                        "confident threads carry the rules decision, the residue the "
                        "model's label-first line) and the sync triages arrivals the "
                        "same way; the sync stages run ONE FOLDER PER COMMAND (the "
                        "local fake test server closes an idle connection after 30 s "
                        "and the cascade's mid-pass model asks idle it longer than "
                        "that between folders; the product's logout tolerates the "
                        "dead socket, so a single-folder pass always completes — "
                        "arrivals still triaged by the REAL cascade, never staged)",
            "browser": "Playwright Chromium 1280x720 recordVideo of the live personality "
                       "UI (localhost server, the self-hosted Nunito Sans rendering): "
                       "the connect screen, the inbox, the briefing with Share (clipboard "
                       "read back), a thread with its summary/actions/why-disclosure, "
                       "the draft edit + the exact APPEND preview, the TWO-STEP approval "
                       "(the approve renders the confirmation — the exact effect and "
                       "this exact draft's fingerprint, the fake-server log still empty; "
                       "the execute runs exactly one APPEND to the Drafts folder; the "
                       "second approval refused), the below-bar language notice, the "
                       "offline banner, back online",
            "driver_junit": "docs/evidence/Demo2/junit/web-demo.xml"
                            "::test_a21_demo2_real_end_to_end_demo_recorded",
            "driver_assertions": "in-run assertions at every stage incl. the personality's "
                                 "copy.json strings, the cascade's visible arms, the "
                                 "two-step confirmation's fingerprint + exact effect, and "
                                 "the fake-server log as the untouched-mailbox control "
                                 "(the video records a PASSING run; exit 0 junit "
                                 "committed as web-demo.xml)",
            "personality_copy_asserted": personality_copy,
            "host_load": loadavg,
            "raw_markers": ".cache/demo-video/demo2/markers.json (gitignored raw capture)",
            "terminal_transcript": "committed in docs/evidence/Demo2/demo-video-terminal-transcript.txt",
            "structural_verification": "docs/evidence/Demo2/video-structural-verify.log "
                                       "(frame math, luminance, caption-band and null-decode "
                                       "checks; NOT human-watched — see the log's caveat)",
        },
        "compression_disclosure": comp_disclosure,
        "gif_comparison": {"file": ".cache/demo-video/demo2/build/inboxpilot-demo.gif "
                                   "(raw build dir, not committed)",
                           "size_bytes": gif.stat().st_size,
                           "smaller": "mp4" if size <= gif.stat().st_size else "gif",
                           "note": "the plan's committed artifact is the mp4 "
                                   "(docs/demo/inboxpilot-demo.mp4); both sizes are "
                                   "recorded here for the comparison"},
        "retirement": {
            "supersedes": SUPERSEDES,
            "prior_records": "the S8-era record (built by scripts/make_demo_video_s8.py "
                             "from the S8 driver's run, recorded on 7aebb3a) was the first "
                             "committed demo record; it is retired by THIS re-record per "
                             "the owner's keep-the-latest rule — its receipts stay as "
                             "written in docs/evidence/S8/ (they describe the tree they "
                             "were produced on)",
        },
        "generated": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    (DEMO / "video_manifest.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    transcript_out = EV / "demo-video-terminal-transcript.txt"
    transcript_out.parent.mkdir(parents=True, exist_ok=True)
    src = OUT / "terminal-transcript.txt"
    if src.is_file():
        import shutil
        shutil.copy2(src, transcript_out)
    print(f"make_demo_video_demo2: OK {final} ({size} bytes, {duration}s, "
          f"{probe['streams'][0]['width']}x{probe['streams'][0]['height']})")
    print(f"  gif comparison: {gif} ({gif.stat().st_size} bytes) — committing the mp4 "
          f"(the plan names it)")
    print(f"  encode: {crf_note}")
    print(f"  personality copy asserted in-run: {len(personality_copy)} strings")
    for s in manifest_segments:
        print(f"  segment {s['label']}: real {s['real_duration_s']}s "
              f"shown {s['shown_duration_s']}s (×{s['compression_factor']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
