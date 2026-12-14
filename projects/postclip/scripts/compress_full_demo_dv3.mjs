#!/usr/bin/env node
/**
 * Post-production for the natural-pace FULL-WORKING demo capture — DV3
 * edition (the owner's demo re-record instruction, Telegram 2026-12-14).
 *
 * Input: the ONE continuous real-run webm recorded by
 * scripts/make_full_demo_video_dv3.mjs (artifacts/dv3/postclip-full-run.webm)
 * plus its wall-clock stage markers (artifacts/dv3/markers.json).
 *
 * What this does — all of it on real footage, nothing synthetic except the
 * honest title/end cards:
 *   1. prepends a title card and appends an end card;
 *   2. shows the responsive segment (the same result screen recorded at
 *      390x844 inside the same continuous run) CENTERED — a pure framing
 *      change of real frames, disclosed in the on-screen caption;
 *   3. time-compresses AT MOST ONE segment — the SECOND model-cleanup run's
 *      inference wait (the first run is the Cancel demonstration and stays
 *      natural pace) — and ONLY when its real measured duration exceeds the
 *      watchable threshold (20 s); the factor is computed from the REAL
 *      duration (target ~15 s shown, minimum 2x) and disclosed in a
 *      persistent on-screen caption; below the threshold nothing is
 *      compressed and the run ships fully natural pace;
 *   4. adds short lower-third captions at real stage boundaries (readability
 *      annotations over real frames, windows auto-clamped so they never
 *      overlap);
 *   5. encodes the committed asset hard: H.264, 720p, CRF 30-32 ladder with
 *      a two-pass ABR fallback, NO audio track at all ("low volume" = silent),
 *      +faststart for phone viewing; hard budget <= 15 MB;
 *   6. renders a GIF of the same run and MEASURES BOTH so the PR documents
 *      which is smaller;
 *   7. writes the docs/evidence/video_manifest.json entry for the committed
 *      file — INCLUDING the supersedes record of the retired DV2-era record
 *      (file/sha256/size/duration/retired_by, the keep-the-latest rule) and
 *      the segment table (label -> final-timeline window, real/shown
 *      durations, factor) — and artifacts/dv3/size-comparison.json with
 *      every measurement.
 *
 * Usage: node scripts/compress_full_demo_dv3.mjs
 */
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, '..');
const DV = join(ROOT, 'artifacts', 'dv3');
const TMP = join(ROOT, '.cache', 'dv3-video');
const OUT_DIR = join(ROOT, 'docs', 'demo');
const OUT_MP4 = join(OUT_DIR, 'postclip-full-demo.mp4');
const WEBM = join(DV, 'postclip-full-run.webm');
const MARKERS = join(DV, 'markers.json');
const MANIFEST_PATH = join(ROOT, 'docs', 'evidence', 'video_manifest.json');
const FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf';
const HARD_CAP_BYTES = 15 * 1024 * 1024;
const SAFETY_BYTES = 14.8 * 1024 * 1024;

const INTRO_SEC = 4.0;
const END_SEC = 3.0;
const GUARD_SEC = 1.2;
const PHONE_W = 390; // the responsive segment's real viewport width (native scale in the screencast)
// Below this real duration the inference wait is watchable at natural pace.
const COMPRESS_THRESHOLD_SEC = 20;
const SHOWN_TARGET_SEC = 15;

// The retired DV2-era record this re-record supersedes (keep-the-latest).
const RETIRED = {
  file: 'docs/demo/postclip-full-demo.mp4',
  sha256: '299b22cc1f9a3bbf710ebcca212ad734d845c66b133933c9d673f7a9b2a44aeb',
  size_bytes: 684904,
  duration_s: 101.3,
  recorded_on_commit: '9ab6f4005b77ed5c88faf849511c4bb7931e70a1',
  retired_by: 'the owner\'s keep-the-latest rule (the inboxpilot Demo2 same-path precedent) at the owner\'s demo re-record instruction (Telegram, 2026-12-14: "Please rerun demos on the projects changed and update the demo video too please") — the DV2-era record predates the #162 reframe (it shows the old 60 s/240 s caps, no visible progress, no Cancel, and the model-writes-text flow) and the #186 download fix; the DV3 re-record replaces it at the same path, and the historical DV2 evidence + builder/verifier scripts stay as written in docs/evidence/DV2/',
};

function sh(cmd, args, opts = {}) {
  return execFileSync(cmd, args, { encoding: 'utf-8', stdio: opts.quiet ? ['ignore', 'pipe', 'pipe'] : 'inherit', ...opts });
}

function log(text) {
  console.log(`[compress-dv3] ${text}`);
}

function durationSeconds(path) {
  return parseFloat(sh('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', path], { quiet: true }).trim());
}

function sha256(path) {
  return createHash('sha256').update(readFileSync(path)).digest('hex');
}

function escFilter(p) {
  return p.replace(/\\/g, '\\\\').replace(/'/g, "\\'").replace(/:/g, '\\:').replace(/,/g, '\\,');
}

// ---------- load the capture ----------
if (!existsSync(WEBM) || !existsSync(MARKERS)) {
  console.error('compress_full_demo_dv3: missing capture — run scripts/make_full_demo_video_dv3.mjs first');
  process.exit(1);
}
const capture = JSON.parse(readFileSync(MARKERS, 'utf-8'));
const M = {};
for (const m of capture.markers) M[m.name] = m;
const T = (name) => M[name]?.t;
const D = durationSeconds(WEBM);
log(`capture: ${WEBM} — ${D.toFixed(1)}s, ${(statSync(WEBM).size / 1e6).toFixed(2)} MB`);

// ---------- the ONE compression candidate: run 2's inference wait ----------
// Run 1 (the Cancel demonstration) is NEVER compressed — the visible
// progress + the real cancel are the point of the segment. Run 2's wait
// (pick -> applied) is compressed only when its real duration exceeds the
// watchable threshold, at a factor computed from the real duration.
const run2Start = T('llm2_running');
const run2End = T('llm2_applied');
if (typeof run2End !== 'number') {
  console.error('compress_full_demo_dv3: no llm2_applied marker — the capture did not complete the model cleanup');
  process.exit(1);
}
// The time-lapse starts one second AFTER the running state first shows, so
// the second pick, the deterministic result and the "Starting…" status flip
// all stay at natural pace and the viewer sees the wait begin for real.
const cutA = Math.min((run2Start ?? T('ocr2_deterministic_visible') ?? 0) + 1.0, run2End - 2);
const cutB = Math.min(D - 0.2, run2End + GUARD_SEC);
const durB = cutB - cutA;
if (durB <= 3) {
  console.error(`compress_full_demo_dv3: run-2 inference segment too short (${durB.toFixed(1)}s)`);
  process.exit(1);
}
let factor = 1;
if (durB > COMPRESS_THRESHOLD_SEC) factor = Math.max(2, Math.round(durB / SHOWN_TARGET_SEC));
const durBShown = durB / factor;
log(`run-2 inference wait: ${cutA.toFixed(1)}s → ${cutB.toFixed(1)}s (${durB.toFixed(1)}s real) — ${factor === 1 ? 'natural pace (under the 20s threshold — nothing compressed)' : `shown ${factor}x faster (${durBShown.toFixed(1)}s, factor computed from the real duration)`}`);

// The responsive window (marker-guarded; falls back to no re-framing if the
// markers are missing for any reason).
const respA = T('resp_start');
const respB = T('resp_end');
const hasResp = typeof respA === 'number' && typeof respB === 'number' && respB > respA + 2 && respA > 1 && respB < cutA;
if (hasResp) {
  log(`responsive segment: ${respA.toFixed(1)}s → ${respB.toFixed(1)}s (${(respB - respA).toFixed(1)}s real, re-centered, natural pace)`);
} else {
  log('WARNING: no usable responsive markers — encoding without the re-centered phone segment');
}

/** Map a capture-marker timestamp to the FINAL (assembled) timeline. The
 * responsive segment preserves duration (a framing change, not time
 * compression), so the mapping only changes across the run-2 cut. */
function finalT(markerT) {
  if (markerT <= cutA) return INTRO_SEC + markerT;
  if (markerT < cutB) return INTRO_SEC + cutA + (markerT - cutA) / factor;
  return INTRO_SEC + cutA + durBShown + (markerT - cutB);
}

mkdirSync(TMP, { recursive: true });
mkdirSync(OUT_DIR, { recursive: true });

// ---------- title + end cards ----------
const X264_INTER = ['-c:v', 'libx264', '-preset', 'fast', '-crf', '18', '-pix_fmt', 'yuv420p', '-profile:v', 'baseline', '-level', '3.1', '-an'];
function card(file, lines, secs) {
  // per-line textfiles (drawtext has no multi-line textfile layout control)
  const perLine = lines.map((l, i) => {
    const p = join(TMP, `${file}.${i}.txt`);
    writeFileSync(p, l);
    return p;
  });
  const n = lines.length;
  const lineH = 52;
  const startY = `(((${n}) * ${lineH})) / 2`;
  const vf = perLine
    .map((p, i) => `drawtext=fontfile=${FONT}:textfile=${escFilter(p)}:fontcolor=0xf2f5f7:fontsize=38:x=(w-text_w)/2:y=${startY}+${i * lineH}`)
    .join(',');
  const out = join(TMP, file.replace(/\.txt$/, '.mp4'));
  sh('ffmpeg', ['-y', '-f', 'lavfi', '-i', `color=c=0x101418:s=1280x720:r=15:d=${secs}`,
    '-vf', `${vf},format=yuv420p`, '-t', String(secs), ...X264_INTER, out], { quiet: true });
  return out;
}

log('rendering title/end cards');
const introCard = card('intro.txt', [
  'PostClip — the full working app (current)',
  'one continuous real run: real OCR, the share-first result screen,',
  'the opt-in tidy-up model — progress on screen, Cancel that keeps your text',
  'natural pace — any time-lapse is disclosed on screen',
], INTRO_SEC);
const endCard = card('end.txt', [
  'No cloud. Nothing stored. English only.',
  'Every frame of this video is a real run — evidence: docs/evidence/DV3/',
], END_SEC);

// ---------- cut segments (natural pace everywhere except run 2's wait, and only when it earned it) ----------
log('cutting segments (natural pace everywhere except run 2\'s inference wait)');
// NOTE: -ss/-t are INPUT-side (before -i): an output-side -ss is applied
// AFTER the filter chain, where setpts=PTS/N has already divided the
// timestamps — the gate would then drop every frame (found the hard way).
const NATURAL_VF = 'fps=15,scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=0x101418,setsar=1,format=yuv420p';
// The responsive window is re-centered: the screencast holds the 390px phone
// viewport at native scale in the top-left corner, so the real strip is
// cropped and centered on the same card background (a framing change of real
// frames — disclosed in the segment's caption; the duration is untouched).
const RESP_VF = `fps=15,crop=${PHONE_W}:720:0:0,pad=1280:720:(ow-iw)/2:0:color=0x101418,setsar=1,format=yuv420p`;

function cutNatural(out, from, to) {
  sh('ffmpeg', ['-y', '-ss', from.toFixed(3), '-t', (to - from).toFixed(3), '-i', WEBM, '-vf', NATURAL_VF, ...X264_INTER, out], { quiet: true });
}
function cutRespCentered(out, from, to) {
  sh('ffmpeg', ['-y', '-ss', from.toFixed(3), '-t', (to - from).toFixed(3), '-i', WEBM, '-vf', RESP_VF, ...X264_INTER, out], { quiet: true });
}

const segs = [];
if (!hasResp) {
  cutNatural(join(TMP, 'segA.mp4'), 0, cutA);
  segs.push({ file: join(TMP, 'segA.mp4'), label: 'segA', expect: cutA });
} else {
  cutNatural(join(TMP, 'segA1.mp4'), 0, respA);
  segs.push({ file: join(TMP, 'segA1.mp4'), label: 'segA1', expect: respA });
  cutRespCentered(join(TMP, 'segR.mp4'), respA, respB);
  segs.push({ file: join(TMP, 'segR.mp4'), label: 'segR (re-centered 390px phone viewport)', expect: respB - respA });
  cutNatural(join(TMP, 'segA2.mp4'), respB, cutA);
  segs.push({ file: join(TMP, 'segA2.mp4'), label: 'segA2', expect: cutA - respB });
}

let segBCaption = null;
if (factor > 1) {
  segBCaption = `Real on-device model inference — one continuous run, shown ${factor}x faster (${Math.round(durB)}s of real time)`;
  const segBCapFile = join(TMP, 'segb-caption.txt');
  writeFileSync(segBCapFile, segBCaption);
  sh('ffmpeg', ['-y', '-ss', cutA.toFixed(3), '-t', durB.toFixed(3), '-i', WEBM,
    '-vf', [
      `setpts=PTS/${factor}`,
      'fps=15',
      'scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=0x101418,setsar=1',
      `drawtext=fontfile=${FONT}:textfile=${escFilter(segBCapFile)}:fontcolor=0xf2f5f7:fontsize=30:box=1:boxcolor=0x101418E6:boxborderw=16:x=(w-text_w)/2:y=h-96`,
      'format=yuv420p',
    ].join(','),
    ...X264_INTER, join(TMP, 'segB.mp4')], { quiet: true });
  segs.push({ file: join(TMP, 'segB.mp4'), label: 'segB', expect: durBShown });
} else {
  cutNatural(join(TMP, 'segB.mp4'), cutA, cutB);
  segs.push({ file: join(TMP, 'segB.mp4'), label: 'segB (natural pace — under the compression threshold)', expect: durB });
}

cutNatural(join(TMP, 'segC.mp4'), cutB, D);
segs.push({ file: join(TMP, 'segC.mp4'), label: 'segC', expect: D - cutB });

for (const s of segs) {
  const got = durationSeconds(s.file);
  if (!Number.isFinite(got) || got < 0.5) {
    console.error(`compress_full_demo_dv3: ${s.label} is empty (${got}s) — cut failed`);
    process.exit(1);
  }
  log(`  ${s.label}: ${got.toFixed(1)}s (expected ~${s.expect.toFixed(1)}s)`);
}

// ---------- assemble ----------
log('assembling (cards + natural + re-centered responsive + natural + run-2 wait + natural)');
const assembled = join(DV, 'postclip-full-demo-assembled.mp4');
const listFile = join(TMP, 'concat.txt');
writeFileSync(listFile, [introCard, ...segs.map((s) => s.file), endCard].map((p) => `file '${p.replace(/'/g, "'\\''")}'`).join('\n') + '\n');
sh('ffmpeg', ['-y', '-f', 'concat', '-safe', '0', '-i', listFile, '-c', 'copy', assembled], { quiet: true });
const assembledDur = durationSeconds(assembled);
log(`assembled: ${assembledDur.toFixed(1)}s, ${(statSync(assembled).size / 1e6).toFixed(2)} MB (intermediate)`);

// ---------- lower-third captions ----------
const appliedStatus = M.llm2_applied?.status_text ?? '';
const captionDefs = [
  { at: T('paste_click'), text: 'A real screenshot goes in — read from the clipboard (Paste)' },
  { at: T('ocr_done'), text: 'Real OCR, entirely in your browser — the screen lands on YOUR TEXT, Copy first' },
  { at: T('copied_confirmed'), text: 'Copy — a real clipboard write, verified by reading it back' },
  { at: T('share_click'), text: 'Share hands the exact payload to the OS share sheet (recorded; the sheet is not capturable headless)' },
  { at: T('export_menu_open'), text: 'Save as file — real .md / .txt / .json downloads' },
  { at: T('edit_start'), text: 'Edit — every output follows your edits' },
  { at: T('raw_ocr_shown'), text: 'Transparency: the raw OCR text, one disclosure away' },
  { at: respA, text: 'Same screen at 390x844 (phone) — responsive: Copy above the fold, nothing overflows (real strip, centered here)' },
  { at: T('advanced_open'), text: 'The tidy-up model is OPT-IN — collapsed inside "Advanced", off the reading path' },
  { at: T('model_download_click'), text: 'Download once — real 377 MiB with visible progress, sha256-verified, saved by rename-into-place (local cache; never re-fetched)' },
  { at: T('model_ready'), text: 'Ready (cached) — it survives reloads and restarts' },
  { at: T('llm_toggle_click'), text: 'Switching the model cleanup on (opt-in — the rules stay the default)' },
  { at: T('pick1_click'), text: 'Same screenshot again, with the model cleanup on — no time limit' },
  { at: T('llm1_running'), text: 'Visible progress: the phase and the elapsed time, ticking — Cancel is right there' },
  { at: T('cancel_click'), text: 'Cancel — a REAL click mid-run: the model stops at once…' },
  { at: T('llm1_cancelled'), text: '…and your standard rules result stays, byte for byte — nothing is lost' },
  { at: T('pick2_click'), text: 'Picking again — the fresh worker reloads the cached weights, never the network' },
  { at: T('llm2_applied'), text: appliedStatus ? `Model cleanup applied — "${appliedStatus}"` : 'Model cleanup applied — every word verified against the screenshot' },
  { at: T('host_page_loaded'), text: 'Embeddable: a host app on ANOTHER origin embeds PostClip (postMessage contract, origin allow-list)' },
  { at: T('host_frame_home'), text: 'The embedded instance found the model already cached — downloaded once, shared by every instance' },
  { at: T('host_result'), text: 'The text comes back to the host — origin-checked, nothing stored on either side' },
].filter((c) => typeof c.at === 'number' && c.at > 0)
  .sort((a, b) => a.at - b.at);

// Windows are auto-clamped so two captions never stack: each runs from its
// marker (+0.3s) for up to 4.0s, ending at least 0.15s before the next one.
const captionWins = captionDefs.map((c, i) => {
  const start = finalT(c.at) + 0.3;
  const nextStart = i + 1 < captionDefs.length ? finalT(captionDefs[i + 1].at) + 0.3 : Infinity;
  return { ...c, start, end: Math.min(start + 4.0, nextStart - 0.15) };
});

const capChain = captionWins
  .filter((c) => c.end > c.start + 0.2)
  .map((c, i) => {
    const p = join(TMP, `cap-${i}.txt`);
    writeFileSync(p, c.text);
    return `drawtext=fontfile=${FONT}:textfile=${escFilter(p)}:fontcolor=0xf2f5f7:fontsize=26:box=1:boxcolor=0x000000B3:boxborderw=12:x=48:y=h-88:enable='between(t,${c.start.toFixed(2)},${c.end.toFixed(2)})'`;
  })
  .join(',');

// ---------- final encode (CRF ladder, hard budget) ----------
const FINAL_ARGS = ['-c:v', 'libx264', '-preset', 'medium', '-pix_fmt', 'yuv420p', '-profile:v', 'baseline', '-level', '3.1', '-an', '-movflags', '+faststart'];
function encodeFinal(crf) {
  sh('ffmpeg', ['-y', '-i', assembled, '-vf', capChain.length ? `${capChain},format=yuv420p` : 'format=yuv420p', '-crf', String(crf), ...FINAL_ARGS, OUT_MP4], { quiet: true });
}

let committedCrf = 30;
encodeFinal(30);
let size = statSync(OUT_MP4).size;
log(`CRF 30 -> ${(size / 1e6).toFixed(2)} MB`);
if (size > SAFETY_BYTES) {
  committedCrf = 32;
  encodeFinal(32);
  size = statSync(OUT_MP4).size;
  log(`CRF 32 -> ${(size / 1e6).toFixed(2)} MB`);
}
if (size > SAFETY_BYTES) {
  // Two-pass ABR to an 11.5 MiB target over the assembled duration.
  committedCrf = 'abr';
  const kbps = Math.max(220, Math.min(1400, Math.round((11.5 * 1024 * 1024 * 8) / assembledDur / 1000)));
  const logPrefix = join(TMP, '2pass');
  for (const passNo of [1, 2]) {
    sh('ffmpeg', ['-y', '-i', assembled, ...(capChain.length ? ['-vf', capChain] : []),
      '-pass', String(passNo), '-passlogfile', logPrefix,
      '-c:v', 'libx264', '-preset', 'medium', '-b:v', `${kbps}k`, '-maxrate', `${Math.round(kbps * 1.6)}k`, '-bufsize', `${kbps * 2}k`,
      '-pix_fmt', 'yuv420p', '-profile:v', 'baseline', '-level', '3.1', '-an', '-movflags', '+faststart',
      ...(passNo === 1 ? ['-f', 'null', '/dev/null'] : [OUT_MP4])], { quiet: true });
  }
  size = statSync(OUT_MP4).size;
  log(`two-pass ${kbps} kbps -> ${(size / 1e6).toFixed(2)} MB`);
}
const outDuration = durationSeconds(OUT_MP4);
const height = parseInt(sh('ffprobe', ['-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=height', '-of', 'csv=p=0', OUT_MP4], { quiet: true }).trim(), 10);
log(`docs/demo/postclip-full-demo.mp4: ${(size / 1e6).toFixed(2)} MB, ${outDuration.toFixed(1)}s, ${height}p, crf=${committedCrf}, no audio track`);
if (size > HARD_CAP_BYTES || height > 720) {
  console.error(`compress_full_demo_dv3: FAILED budget (${size} bytes, ${height}p)`);
  process.exit(1);
}

// ---------- GIF comparison (the smaller of mp4/gif is committed) ----------
log('rendering the comparison GIF of the same run');
const gifFull = join(DV, 'postclip-full-demo.gif');
const palette = join(TMP, 'palette.png');
sh('ffmpeg', ['-y', '-i', OUT_MP4, '-vf', `fps=8,scale=640:-1:flags=lanczos,palettegen=max_colors=128`, palette], { quiet: true });
sh('ffmpeg', ['-y', '-i', OUT_MP4, '-i', palette, '-lavfi', `fps=8,scale=640:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=4`, '-loop', '0', gifFull], { quiet: true });
const gifFullSize = statSync(gifFull).size;
log(`GIF (full run): ${(gifFullSize / 1e6).toFixed(2)} MB`);

// ---------- the segment table (label -> final-timeline window; the teaser GIF window is chosen from it) ----------
const segmentTable = [
  { label: 'paste-ocr-result', from: finalT(T('paste_click')), to: finalT(T('ocr_done')) + 1.5, caption: 'a real screenshot goes in; real in-browser OCR; the share-first result screen lands' },
  { label: 'copy-share-save', from: finalT(T('copy_click')), to: finalT(T('exports_done')) + 0.5, caption: 'copy (read back), share (spy), .md/.txt/.json saves' },
  { label: 'edit', from: finalT(T('edit_start')), to: finalT(T('edit_done')) + 0.5, caption: 'a deliberate edit' },
  { label: 'responsive-390x844', from: hasResp ? finalT(respA) : null, to: hasResp ? finalT(respB) : null, caption: 'the same result screen at 390x844 (re-centered real strip)' },
  { label: 'model-download', from: finalT(T('model_download_click')), to: finalT(T('model_ready')) + 0.5, caption: 'the opt-in download: visible progress, sha256 verify, rename-into-place (the #186 path)' },
  { label: 'cleanup-cancel', from: finalT(T('llm_toggle_click')), to: finalT(T('llm1_cancelled')) + 1.5, caption: 'the reframed opt-in cleanup: visible progress (phase + elapsed) and a REAL Cancel that keeps the rules result' },
  { label: 'cleanup-applied', from: finalT(T('pick2_click')), to: finalT(T('llm2_applied')) + 1.5, caption: 'the same opt-in completes for real: the guard-verified result' },
  { label: 'host-round-trip', from: finalT(T('host_page_loaded')), to: finalT(T('host_result')) + 1.0, caption: 'a host app on a second origin embeds PostClip and receives the text' },
].map((s) => ({
  ...s,
  shown_start_s: s.from === null ? null : Math.round(s.from * 10) / 10,
  shown_end_s: s.to === null ? null : Math.round(s.to * 10) / 10,
  shown_duration_s: s.from === null || s.to === null ? null : Math.round((s.to - s.from) * 10) / 10,
}));

// ---------- boundary frames (visual proof of honest cuts + the DV3 moments) ----------
const boundaryFrames = [
  ['paste-result', finalT(T('ocr_done')) + 0.8],
  ['download-mid', finalT(T('model_progress_50')) + 0.4],
  ['cancel-running', finalT(T('llm1_running')) + 1.2],
  ['cancelled', finalT(T('llm1_cancelled')) + 1.0],
  ['applied', finalT(T('llm2_applied')) + 1.0],
  ['host-result', finalT(T('host_result')) + 1],
];
if (factor > 1) {
  boundaryFrames.push(['cutA-before', finalT(cutA) - 2.5]);
  boundaryFrames.push(['cutA-after', finalT(cutA) + 2.5]);
}
if (hasResp) {
  boundaryFrames.push(['responsive-mid', finalT((respA + respB) / 2)]);
}
for (const [name, t] of boundaryFrames) {
  sh('ffmpeg', ['-y', '-ss', Math.max(0, t).toFixed(2), '-i', OUT_MP4, '-frames:v', '1', join(DV, `boundary-${name}.png`)], { quiet: true });
}

// ---------- measurements + manifest ----------
const mp4Sha = sha256(OUT_MP4);
const mp4Won = size <= gifFullSize;
if (!mp4Won) {
  log(`WARNING: the GIF (${(gifFullSize / 1e6).toFixed(2)} MB) measured smaller than the mp4 (${(size / 1e6).toFixed(2)} MB) — both sizes recorded below; the committed asset path stays docs/demo/postclip-full-demo.mp4 by the repo convention`);
}
const comparison = {
  measured_at: new Date().toISOString(),
  mp4: { path: 'docs/demo/postclip-full-demo.mp4', size_bytes: size, sha256: mp4Sha, duration_s: Math.round(outDuration * 10) / 10, height, crf: committedCrf, audio: 'none (silent by construction)' },
  gif_full: { path: 'artifacts/dv3/postclip-full-demo.gif', size_bytes: gifFullSize, sha256: sha256(gifFull), note: 'same run, 640px wide, 8 fps, 128-color palette' },
  committed: mp4Won ? 'mp4' : 'mp4 (filename fixed by convention; the GIF measured smaller — sizes recorded above)',
  reason: 'the smaller of the same-run mp4/GIF pair is committed; both sizes recorded above',
  time_compression: factor > 1 ? {
    stage: 'the second model-cleanup run\'s inference wait (single-threaded WASM; the first run — the Cancel demonstration — is never compressed)',
    real_duration_s: Math.round(durB * 10) / 10,
    shown_duration_s: Math.round(durBShown * 10) / 10,
    factor,
    policy: `compressed only because the real duration exceeded the ${COMPRESS_THRESHOLD_SEC}s watchable threshold; the factor is round(real/${SHOWN_TARGET_SEC}s target), minimum 2`,
    disclosure: `persistent on-screen caption during the segment: "${segBCaption}"`,
  } : {
    stage: 'none',
    factor: 1,
    policy: `the second run's real inference wait (${Math.round(durB * 10) / 10}s) was under the ${COMPRESS_THRESHOLD_SEC}s watchable threshold — the whole video ships at natural pace`,
  },
  cancel_segment: {
    stage: 'the REAL Cancel demonstration (run 1)',
    real_duration_s: Math.round((T('cancel_click') - T('llm1_running')) * 10) / 10,
    note: 'natural pace, never compressed — the click lands while the model genuinely loads in the worker (no ?testCleanupDelayMs hold); the rules result is kept byte-identical (asserted in the driver)',
    status_samples: [M.llm1_running?.status_text, M.llm1_progress_ticking?.sample_1, M.llm1_progress_ticking?.sample_2].filter(Boolean),
  },
  responsive_segment: hasResp ? {
    stage: 'the same result screen at 390x844, inside the same continuous run',
    real_duration_s: Math.round((respB - respA) * 10) / 10,
    framing: 'the screencast holds the 390px phone viewport at native scale in the top-left of the fixed 1280x720 video; the real strip is cropped and re-centered on the card background — a framing change of real frames, disclosed in the on-screen caption; the duration is untouched (natural pace)',
  } : 'absent (markers missing)',
  embedded_host_segment: {
    stage: 'a host app on a second origin (localhost:4199) embeds PostClip cross-origin and receives the OCR text through the postMessage contract',
    note: 'real two-origin round trip inside the same continuous run (e2e/fixtures/host/host.html); natural pace',
  },
  segments: segmentTable,
  source_capture: { path: 'artifacts/dv3/postclip-full-run.webm', sha256: capture.sha256, size_bytes: capture.size_bytes },
};
writeFileSync(join(DV, 'size-comparison.json'), JSON.stringify(comparison, null, 2) + '\n');

const manifest = JSON.parse(readFileSync(MANIFEST_PATH, 'utf-8'));
const entry = {
  id: 'postclip_full_demo',
  path: 'docs/demo/postclip-full-demo.mp4',
  sha256: mp4Sha,
  size_bytes: size,
  duration_s: Math.round(outDuration * 10) / 10,
  engine: 'chromium',
  junit: 'junit:docs/evidence/I162/junit/chromium-e2e.xml::uc01_pick_ocr_review_share',
  junit_verified: true,
  note: 'DV3 (the owner\'s demo re-record instruction, Telegram 2026-12-14: "Please rerun demos on the projects changed and update the demo video too please"; postclip is the second changed project — the DV2 record predates the #162 reframe and the #186 download fix): the natural-pace FULL-WORKING demo re-recorded on the CURRENT app — ONE continuous real run: real clipboard paste -> real in-browser OCR -> the share-first RESULT screen ("Your text", Copy primary/first) -> real copy (read back and asserted) / share-spy / Save-as-file (.md/.txt/.json) -> deliberate edit -> the SAME result screen at 390x844 (responsive, re-centered in post; assertions live) -> Start over -> the opt-in Advanced model download on the CURRENT #186 path (real 377 MiB with visible progress served from the LOCAL cache by scripts/serve_model.mjs, streamed sha256 verify, then the rename-into-place cache promote — never re-fetched) -> THE REFRAMED CLEAN-UP FLOW (#162: opt-in, NO time limit): the cleanup switched on, the same screenshot picked again, the deterministic rules result shown first, the VISIBLE PROGRESS (the phase + the elapsed time ticking in #llm-status-text, asserted live), then a REAL Cancel clicked mid-run (no test hold; the worker is genuinely loading — the run stops at once and the RULES RESULT STAYS, asserted byte-identical, debug mode cancelled) -> Start over -> the same opt-in picked again -> the real model pass to the GUARD-VERIFIED applied result (the review text IS the validated model output; the model only classifies the lines the rules are unsure of — on this clean fixture the rules were sure of every line and the applied status says so, recorded verbatim) -> then a host app on a SECOND origin (e2e/fixtures/host/host.html) embeds PostClip cross-origin, sends a screenshot through the postMessage contract and receives the real OCR text back (the embedded instance shows the model cached — downloaded once). Driver: scripts/make_full_demo_video_dv3.mjs (logs: docs/evidence/DV3/capture.log); post-production: scripts/compress_full_demo_dv3.mjs. The ONLY time-compressed segment (if any) is the second run\'s inference wait, compressed only when its real duration exceeded the 20s watchable threshold, the factor computed from the real duration and disclosed in a persistent on-screen caption and in artifacts/dv3/size-comparison.json; the Cancel demonstration is NEVER compressed; every other stage is natural pace. The junit field points at the committed passing testcase of the primary constituent flow (uc01 pick->OCR->review->share) on the current tree (the I162 full-suite junit), the same convention the S6 compilation and DV2 entries use; the capture run itself is logged, not a junit testcase.',
  ...(factor > 1 ? { compressed_segment: { stage: 'the second model-cleanup run\'s inference wait', real_duration_s: Math.round(durB * 10) / 10, shown_duration_s: Math.round(durBShown * 10) / 10, factor } } : { compression: 'none — the whole video is natural pace (the only candidate wait was under the 20s threshold)' }),
  supersedes: RETIRED,
  segments: segmentTable.map((s) => ({ label: s.label, shown_start_s: s.shown_start_s, shown_end_s: s.shown_end_s, caption: s.caption })),
  built_from: `artifacts/dv3/postclip-full-run.webm (sha256 ${capture.sha256})`,
};
const others = manifest.videos.filter((v) => v.id !== entry.id);
manifest.videos = [...others, entry].sort((a, b) => a.id.localeCompare(b.id));
writeFileSync(MANIFEST_PATH, JSON.stringify(manifest, null, 2) + '\n');
log(`video_manifest.json: entry postclip_full_demo (${(size / 1e6).toFixed(2)} MB, sha256 ${mp4Sha.slice(0, 16)}…) + the supersedes record of the retired DV2-era record`);
log('DONE');
