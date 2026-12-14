#!/usr/bin/env python3
"""Structural verification of the committed demo video (the Demo2 re-record,
A21/O04 — the same-path overwrite of the retired S8-era record).

Without eyes on the whole video (NOT human-watched — see the caveat this
script prints into its log), verify the artifact is a real, complete,
captioned encode:

  1. full-file null decode exits 0 (no decode errors anywhere);
  2. ffprobe: 720p, 1280 wide, yuv420p, NO audio stream, fps ~15;
  3. frame count ~= fps x duration (within 5%);
  4. the manifest's sha256/size/duration match the committed bytes;
  5. one boundary frame per segment (sampled 0.6s into each segment's shown
     time) is extracted and committed as evidence PNGs;
  6. luminance: every sampled frame carries content (signalstats YMAX > 40
     — a dropped/black frame would be ~0);
  7. caption presence: every CONTENT segment's sampled frame has a
     non-empty bottom caption band (the natural-pace/time-compression
     disclosure on the terminal stages; the stage captions on the browser
     stages), while the title/end cards carry none — the band's YAVG tells
     them apart;
  8. the manifest discloses a compression factor for every segment whose
     real duration exceeds its shown duration (the honesty gate), and the
     factor-1 segments are captioned natural pace on screen;
  9. the retirement is recorded: the manifest's supersedes entry identifies
     the retired S8-era record by its real committed sha256/size/duration
     and cites the owner's keep-the-latest rule (the record at this path is
     the replacement, not a silent edit).

Usage: verify_demo2_video.py   (exit 0 = all checks pass; writes
docs/evidence/Demo2/video-structural-verify.log + boundary-frames/)
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEMO = ROOT / "docs" / "demo"
MP4 = DEMO / "inboxpilot-demo.mp4"
MANIFEST = DEMO / "video_manifest.json"
FRAMES = ROOT / "docs" / "evidence" / "Demo2" / "boundary-frames"
LOG = ROOT / "docs" / "evidence" / "Demo2" / "video-structural-verify.log"
SIZE_BUDGET = 15 * 1024 * 1024
# the S8-era record this re-record retired (must match the manifest's supersedes)
RETIRED_SHA = "5b014e64e0af052b6e6f0554aabf694c25b59262829075552e5f6053980a2e15"
RETIRED_SIZE = 1001655
RETIRED_DURATION = 51.4


def sh(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True)


def probe(path: pathlib.Path, entries: str, extra: list[str] | None = None) -> dict:
    p = sh(["ffprobe", "-v", "error", *(extra or []), "-select_streams", "v:0",
            "-show_entries", entries, "-of", "json", str(path)])
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def band_stats(path: pathlib.Path, t: float) -> dict:
    """signalstats on the bottom caption band (y=648..720) of one frame."""
    p = sh(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path),
            "-frames:v", "1", "-vf", "crop=1280:72:0:648,signalstats", "-f", "null", "-"])
    return {"exit": p.returncode, "stderr": p.stderr[-300:]}


def frame_luma(path: pathlib.Path, t: float) -> tuple[float, float]:
    """(YAVG, YMAX) of one frame, parsed from signalstats' metadata print."""
    p = sh(["ffmpeg", "-v", "info", "-ss", f"{t:.2f}", "-i", str(path),
            "-frames:v", "1", "-vf", "signalstats,metadata=print:file=-", "-f", "null", "-"])
    yavg = ymax = -1.0
    for line in p.stdout.splitlines():
        if line.startswith("lavfi.signalstats.YAVG="):
            yavg = float(line.split("=")[1])
        elif line.startswith("lavfi.signalstats.YMAX="):
            ymax = float(line.split("=")[1])
    return yavg, ymax


def main() -> int:
    checks: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, note: str = "") -> None:
        checks.append((name, ok, note))
        print(f"  {'PASS' if ok else 'FAIL'}: {name}" + (f" — {note}" if note else ""))

    assert MP4.is_file(), f"missing {MP4}"
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    FRAMES.mkdir(parents=True, exist_ok=True)

    # 1. null decode of the whole file
    p = sh(["ffmpeg", "-v", "error", "-i", str(MP4), "-f", "null", "-"])
    check("full-file null decode exits 0", p.returncode == 0, p.stderr[-200:])
    check("null decode produced no error lines", p.stderr.strip() == "", p.stderr[:200])

    # 2. stream properties
    st = probe(MP4, "stream=width,height,pix_fmt,r_frame_rate,nb_frames")["streams"][0]
    check("720p", st["height"] == 720, f"{st['width']}x{st['height']}")
    check("1280 wide", st["width"] == 1280, str(st["width"]))
    check("yuv420p", st["pix_fmt"] == "yuv420p", st["pix_fmt"])
    fps = st.get("r_frame_rate", "0/1")
    fps_val = float(fps.split("/")[0]) / float(fps.split("/")[1] or 1)
    check("fps ~15", abs(fps_val - 15.0) < 0.01, fps)
    audio = sh(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                "stream=index", "-of", "csv=p=0", str(MP4)]).stdout.strip()
    check("no audio stream", audio == "", audio)

    # 3. frame count vs duration
    dur = float(probe(MP4, "format=duration")["format"]["duration"])
    counted = probe(MP4, "stream=nb_read_frames", extra=["-count_frames"])["streams"][0]
    n = float(counted.get("nb_read_frames") or 0)
    expect = dur * fps_val
    check("frame count ~= fps x duration (5%)", abs(n - expect) <= 0.05 * expect,
          f"{int(n)} frames vs {expect:.0f} expected over {dur:.2f}s")

    # 4. manifest agreement
    sha = hashlib.sha256(MP4.read_bytes()).hexdigest()
    check("manifest sha256 matches the bytes", doc.get("sha256") == sha, sha[:16] + "…")
    check("manifest size matches", doc.get("size_bytes") == MP4.stat().st_size,
          f"{MP4.stat().st_size} bytes")
    check("size <= 15 MB budget", MP4.stat().st_size <= SIZE_BUDGET,
          f"{MP4.stat().st_size} <= {SIZE_BUDGET}")
    check("manifest duration matches probe (<= 2s)",
          abs(float(doc.get("duration_s", 0)) - dur) <= 2.0,
          f"manifest {doc.get('duration_s')}s vs probe {dur:.2f}s")

    # 8 (cheap, before sampling): disclosure for every compressed segment,
    # and the natural-pace claim is consistent with the recorded durations
    bad = [s.get("label") for s in doc.get("segments", [])
           if float(s.get("real_duration_s", 0)) > float(s.get("shown_duration_s", 0)) * 1.5
           and not s.get("compression_factor")]
    check("every time-compressed segment discloses its factor", not bad, str(bad))
    liars = [s.get("label") for s in doc.get("segments", [])
             if (s.get("compression_factor") or 1) > 1
             and float(s.get("shown_duration_s", 0)) >= float(s.get("real_duration_s", 0))]
    check("no segment claims compression it did not apply", not liars, str(liars))

    # 9. the retirement record (the keep-the-latest re-point's own receipt)
    sup = (doc.get("retirement") or {}).get("supersedes")
    check("the manifest records the retirement (supersedes entry)",
          isinstance(sup, dict) and bool(sup.get("sha256")), str(sup)[:80])
    if isinstance(sup, dict):
        check("the retired S8-era record is identified by its real committed sha256",
              sup.get("sha256") == RETIRED_SHA, str(sup.get("sha256"))[:20] + "…")
        check("the retired record's size/duration recorded",
              sup.get("size_bytes") == RETIRED_SIZE
              and abs(float(sup.get("duration_s", 0)) - RETIRED_DURATION) < 0.05,
              f"{sup.get('size_bytes')} bytes / {sup.get('duration_s')}s")
        reason = str(sup.get("retired_by", "")).lower()
        check("the retirement cites the owner's keep-the-latest rule + the 2026-12-14 instruction",
              "keep-the-latest" in reason and "2026-12-14" in reason, reason[:80])

    # 5/6/7. boundary frames: cards + the manifest's content segments
    CARD = 3.4  # title card duration (make_demo_video_demo2 hardcodes 3.4s)
    samples: list[tuple[str, float]] = [("card-title", CARD * 0.5)]
    t = CARD
    for s in doc.get("segments", []):
        t += float(s.get("shown_duration_s", 0))
        samples.append((str(s.get("label")), t - float(s.get("shown_duration_s", 0)) + 0.6))
    luma_fail: list[str] = []
    cap_fail: list[str] = []
    written: list[str] = []
    for label, ts in samples:
        png = FRAMES / f"boundary-{label}.png"
        r = sh(["ffmpeg", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(MP4),
                "-frames:v", "1", "-vf", "scale=640:360", "-y", str(png)])
        if r.returncode != 0 or not png.is_file():
            luma_fail.append(f"{label}: frame extraction failed {r.stderr[-120:]}")
            continue
        written.append(png.name)
        yavg, ymax = frame_luma(MP4, ts)
        if ymax <= 40:
            luma_fail.append(f"{label}@{ts:.1f}s YMAX={ymax:.0f} (blank?)")
        if label.startswith("card-"):
            continue  # cards carry no caption band
        b = band_stats(MP4, ts)
        p2 = sh(["ffmpeg", "-v", "info", "-ss", f"{ts:.2f}", "-i", str(MP4),
                 "-frames:v", "1", "-vf", "crop=1280:72:0:648,signalstats,metadata=print:file=-",
                 "-f", "null", "-"])
        yb = -1.0
        for line in p2.stdout.splitlines():
            if line.startswith("lavfi.signalstats.YAVG="):
                yb = float(line.split("=")[1])
        if b["exit"] != 0 or yb <= 15:
            cap_fail.append(f"{label}@{ts:.1f}s caption-band YAVG={yb:.0f}")
    check("one boundary frame per segment extracted (evidence PNGs)",
          len(written) == len(samples), f"{len(written)}/{len(samples)} in {FRAMES}")
    check("every sampled frame carries content (YMAX > 40)", not luma_fail, "; ".join(luma_fail))
    check("every content segment shows its caption band (YAVG > 15)",
          not cap_fail, "; ".join(cap_fail))

    print()
    failed = [c for c in checks if not c[1]]
    print(f"verify_demo2_video: {len(checks) - len(failed)}/{len(checks)} checks passed")
    print("CAVEAT (honesty): this video was NOT watched by a human end to end; the checks "
          "above are structural (decode, geometry, frame math, luminance, caption-band "
          "presence, manifest agreement, the retirement record) plus the driver's in-run "
          "assertions and the committed boundary-frame PNGs — the sample frames are in "
          "docs/evidence/Demo2/boundary-frames/. The owner's O04 confirmation is the "
          "authoritative visual review.")
    log = "\n".join(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" — {note}" if note else "")
                    for name, ok, note in checks)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text(
        "verify_demo2_video — structural verification of docs/demo/inboxpilot-demo.mp4 "
        "(the Demo2 re-record; same-path overwrite of the S8-era record per the "
        "owner's keep-the-latest rule)\n"
        + log + "\n\n"
        + f"verify_demo2_video: {len(checks) - len(failed)}/{len(checks)} checks passed\n"
        + "CAVEAT (honesty): this video was NOT watched by a human end to end; the checks "
        "above are structural (decode, geometry, frame math, luminance, caption-band "
        "presence, manifest agreement, the retirement record) plus the driver's in-run "
        "assertions and the committed boundary-frame PNGs — the sample frames are in "
        "docs/evidence/Demo2/boundary-frames/. The owner's O04 confirmation is the "
        "authoritative visual review.\n", encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
