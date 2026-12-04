#!/usr/bin/env python3
"""Build docs/demo/folderchat-demo-r3.mp4 (A38/O09, issue #119) from the
round-3 demo driver's raw capture (.cache/demo-video/r3): the real pty
terminal sessions (rendered with their real timing) + the Playwright
Chromium 1280x720 recording of the browser flow on the round-3 personality
UI (the calm librarian), cut by the driver's markers, captioned,
time-compressed ONLY on the inherently slow stages with the factor printed
on screen, hard-encoded to the plan's budget (<= 15 MB, 720p) with a GIF
comparison and the video manifest. The manifest also records the
retirement it performs (the `supersedes` entry: the R2 record, retired by
the owner's keep-the-latest rule once this replacement was committed) and
the personality copy the driver asserted in-run (personality-copy.json —
the A38 gate cross-checks every string against static/copy.json).

Honesty rules (demo-video-capture skill + plan A38):
  - every frame comes from THIS run's real capture; nothing is re-enacted;
  - input-side -ss/-t only (output-side cuts after setpts drop every frame);
  - compression factors are computed from the REAL measured durations and
    disclosed on screen for every compressed segment;
  - the manifest records sha256/size/duration/segments/factors + the junit
    testcase of the driver whose run the video records;
  - the size budget is a hard gate: exit non-zero if blown.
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
# FILE's directory, so relative OUT paths (the evidence script exports
# FOLDERCHAT_DEMO_VIDEO_DIR=.cache/...) must be made absolute up front.
OUT = pathlib.Path(os.environ.get("FOLDERCHAT_DEMO_VIDEO_DIR",
                                  ROOT / ".cache" / "demo-video" / "r3")).resolve()
DEMO = ROOT / "docs" / "demo"
EV = ROOT / "docs" / "evidence" / "R3-demo"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SIZE_BUDGET = 15 * 1024 * 1024
ENC = ["-vcodec", "libx264", "-profile:v", "baseline", "-level", "3.0", "-pix_fmt", "yuv420p",
       "-r", "15", "-an", "-crf", "30", "-preset", "veryfast"]
TERMINAL_SHOWN = {"add": 12.0, "drive": 6.0}  # target shown seconds per terminal stage
# the R2 record this re-record retires (the owner's keep-the-latest rule, #119)
SUPERSEDED = {
    "file": "docs/demo/folderchat-demo-r2.mp4",
    "sha256": "9fe6f790e87c0d04ee2b8608250de19c2e3247a05d0d52e1c7d92c1086e4a9d0",
    "size_bytes": 806649,
    "duration_s": 72.87,
    "recorded_by": "the R2-demo slice (PR #115; docs/evidence/R2-demo/ — junit/chromium-demo.xml, "
                   "demo-video-terminal-transcript.txt, video-build.log)",
    "retired_by": "issue #119 — the owner's keep-the-latest rule (one demo video in the "
                  "repo, the latest)",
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
    real chunk times, compressed by the computed factor (disclosed on screen)."""
    real = float(session["duration_s"])
    factor = max(1, round(real / target_shown))
    shown = round(real / factor, 2)
    chunks = session["chunks"]
    acc = ""
    # screens at real fractions of the session: the command, then ~5 progress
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
    parts: list[pathlib.Path] = []
    prev_t = 0.0
    shown_actual = 0.0
    for i, (t, screen_text) in enumerate(dedup):
        # the FINAL screen (the command's real summary output) always gets a
        # meaningful share of the shown time — it must be readable, not a flash
        if i == len(dedup) - 1:
            dur = max(0.4, (t - prev_t) / factor, shown * 0.45)
        else:
            dur = max(0.4, (t - prev_t) / factor)
        shown_actual += dur
        tf = textfile(seg_dir, f"screen{i}.txt", screen_text)
        cap = textfile(seg_dir, f"cap{i}.txt",
                       f"terminal — real session ×{factor} time-compression "
                       f"(real {real:.0f}s, shown {shown:.0f}s); full transcript committed")
        filt = (f"color=c=0x0B0E14:s=1280x720:d={dur},format=yuv420p,"
                f"{drawtext(tf, font=MONO, size=21, color=0xD8DEE9, x=56, y=44)},"
                f"{drawtext(cap, font=BOLD, size=20, color=0x9EC1E3, x=56, y=668, box=True)}")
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
            "caption": f"$ {command_display} — ×{factor} time-compression"}
    return out, meta


def browser_segment(build: pathlib.Path, webm: pathlib.Path, start_s: float, end_s: float,
                    label: str, caption: str) -> tuple[pathlib.Path, dict]:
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
    ms = {m["label"]: m["t"] / 1000.0 for m in markers["events"]}
    browser_dur = float(ffprobe_json(webm)["format"]["duration"])

    build = OUT / "build"
    if build.exists():
        subprocess.run(["rm", "-rf", str(build)], check=True)
    build.mkdir(parents=True)
    segs: list[pathlib.Path] = []
    manifest_segments: list[dict] = []

    segs.append(card_segment(build, "title", "folderchat",
                             "Ask your files. Get the quote.",
                             "a real recorded run of the round-3 app; slow stages are "
                             "time-compressed as labelled", 3.4))

    seg, meta = terminal_segment(build, sessions[0], "add", "folderchat add fixtures/corpus",
                                 TERMINAL_SHOWN["add"])
    segs.append(seg)
    manifest_segments.append(meta)
    seg, meta = terminal_segment(build, sessions[1], "drive",
                                 "folderchat drive add <Drive for desktop mirror>",
                                 TERMINAL_SHOWN["drive"])
    segs.append(seg)
    manifest_segments.append(meta)

    flow = [
        ("sources", 0.0, ms["sources-both-listed"],
         "Sources — the local folder and the synced Google Drive folder; full paths "
         "behind the 'Where this file lives' disclosures"),
        ("ask-empty", ms["sources-both-listed"], ms["ask-empty"],
         "The designed empty state — 'Ask anything about your files'; settings and "
         "internals behind closed disclosures"),
        ("ask-turn-1", ms["ask-empty"], ms["turn1-answered"],
         "Ask in the thread — the answer and its one highlighted quote first"),
        ("ask-turn-2", ms["turn1-answered"], ms["turn2-followup-answered"],
         "A follow-up in context — 'Interpreted as' shows the standalone question it answered"),
        ("theme-dark", ms["turn2-followup-answered"], ms["theme-dark-shown"],
         "The same conversation in the deep dark theme — the choice persists"),
        ("viewer-local", ms["theme-dark-shown"], ms["citation-viewer-local"],
         "Click the citation — the source opens at the cited page, its location "
         "behind the where-disclosure"),
        ("ask-drive", ms["citation-viewer-local"], ms["ask-drive-answered"],
         "Ask about a Drive file — cited with its readable Drive location"),
        ("share", ms["ask-drive-answered"], ms["share-copied"],
         "Share the answer — quoted citations + links copied to the clipboard"),
        ("viewer-drive", ms["share-copied"], min(ms["citation-viewer-drive"] + 1.5, browser_dur),
         "The Drive citation — 'Where this file lives' opens on the readable "
         "Drive location, with the permission note"),
    ]
    for label, a, b in [(f[0], f[1], f[2]) for f in flow]:
        caption = dict((f[0], f[3]) for f in flow)[label]
        if b <= a:
            continue
        seg, meta = browser_segment(build, webm, a, b, label, caption)
        segs.append(seg)
        manifest_segments.append(meta)

    segs.append(card_segment(build, "end", "folderchat",
                             "the demo + manifest: docs/demo/ · the receipts: "
                             "docs/evidence/R3-demo/",
                             "re-run everything: bash scripts/verify.sh", 4.0))

    lst = textfile(build, "all.txt", "".join(f"file '{s}'\n" for s in segs))
    assembled = build / "assembled.mp4"
    p = sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
            str(assembled)])
    assert p.returncode == 0, p.stderr[-500:]

    DEMO.mkdir(parents=True, exist_ok=True)
    final = DEMO / "folderchat-demo-r3.mp4"
    assembled_dur = float(ffprobe_json(assembled)["format"]["duration"])

    def remux_faststart(src: pathlib.Path, dst: pathlib.Path, extra: list[str] | None = None) -> None:
        r = sh(["ffmpeg", "-y", "-i", str(src), "-c", "copy", "-movflags", "+faststart",
                *(extra or []), str(dst)])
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
        print(f"make_demo_video_r3: BUDGET BLOWN — {size} > {SIZE_BUDGET}; exit 1")
        return 1

    # GIF comparison (palettegen/paletteuse, 640px, 8fps) — kept in the raw
    # build dir (gitignored): the plan's committed artifact is the mp4; the
    # comparison is recorded by size in the manifest, honestly, either way.
    gif = OUT / "build" / "folderchat-demo-r3.gif"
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
    doc = {
        "file": "docs/demo/folderchat-demo-r3.mp4",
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
            "product": "folderchat — the round-3 personality UI: the calm librarian "
                       "(S9, the ui-build kit rebuild; every visible string from "
                       "static/copy.json; the answer + one highlighted quote first, "
                       "internals behind the closed disclosures)",
            "recorded_on_commit": git_sha,
            "branch": git_branch,
        },
        "segments": manifest_segments,
        "capture": {
            "terminal": "real pty sessions of the CLI adds, rendered with their real chunk timing",
            "browser": "Playwright Chromium 1280x720 recordVideo of the live round-3 "
                       "personality UI (localhost server): the sources page with its "
                       "where-disclosures, a two-turn conversation with the resolved "
                       "follow-up, both themes, the citations' viewer, the share",
            "driver_junit": "docs/evidence/R3-demo/junit/chromium-demo.xml"
                            "::test_a38_r3_real_end_to_end_demo_recorded",
            "driver_assertions": "in-run assertions at every stage (the video records a "
                                 "PASSING run)",
            "personality_copy_asserted": personality_copy,
            "closed_disclosures": "the Answer settings, 'How this answer was found' and "
                                  "'Where this file lives' disclosures all ship CLOSED "
                                  "(PERSONALITY §8/§9); the video opens them on camera",
            "raw_markers": ".cache/demo-video/r3/markers.json (gitignored raw capture)",
            "terminal_transcript": "committed in docs/evidence/R3-demo/demo-video-terminal-transcript.txt",
            "structural_verification": "docs/evidence/R3-demo/video-structural-verify.log "
                                       "(frame math, luminance, caption-band and null-decode "
                                       "checks; NOT human-watched — see the log's caveat)",
        },
        "compression_disclosure": "only the terminal indexing stages are time-compressed; the "
                                  "factor is printed on screen per segment and recorded here; "
                                  "every browser stage runs at natural pace",
        "gif_comparison": {"file": ".cache/demo-video/r3/build/folderchat-demo-r3.gif "
                                   "(raw build dir, not committed)",
                           "size_bytes": gif.stat().st_size,
                           "smaller": "mp4" if size <= gif.stat().st_size else "gif",
                           "note": "the plan's committed artifact is the mp4 "
                                   "(docs/demo/folderchat-demo-r3.mp4); both sizes are "
                                   "recorded here for the comparison"},
        "supersedes": SUPERSEDED,
        "generated": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    (DEMO / "video_manifest.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    transcript_out = EV / "demo-video-terminal-transcript.txt"
    transcript_out.parent.mkdir(parents=True, exist_ok=True)
    src = OUT / "terminal-transcript.txt"
    if src.is_file():
        import shutil
        shutil.copy2(src, transcript_out)
    print(f"make_demo_video_r3: OK {final} ({size} bytes, {duration}s, "
          f"{probe['streams'][0]['width']}x{probe['streams'][0]['height']})")
    print(f"  gif comparison: {gif} ({gif.stat().st_size} bytes) — committing the mp4 (the plan names it)")
    print(f"  encode: {crf_note}")
    print(f"  personality copy asserted in-run: {len(personality_copy)} strings "
          f"(cross-checked against static/copy.json by the A38 gate)")
    for s in manifest_segments:
        print(f"  segment {s['label']}: real {s['real_duration_s']}s shown {s['shown_duration_s']}s "
              f"(×{s['compression_factor']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
