/**
 * The per-line keep/drop classifier (#162, owner decision 2026-12-12:
 * "reframe — keep the AI cleanup, opt-in, no time limit, fix the
 * author/@handle gap").
 *
 * Rules first. The deterministic cleanup decides every line it can (it
 * already removes the author/@handle header, counts and action rows). Only
 * the lines it KEPT but cannot be sure about go to the model:
 *  - in the header zone (first lines) or the footer zone (last lines),
 *    where chrome lives;
 *  - short (a chrome line is a name, a count or a label, never a paragraph);
 *  - never an instruction-looking line (UC13: those are content, always);
 *  - chrome-SHAPED only: no sentence ending, no hashtag, no list bullet,
 *    and not the wrapped tail of the previous line's sentence.
 * The model may only DROP some of those candidates; it can never bring back
 * a line the rules removed, so the @handle header the S4 rewrite kept cannot
 * come back. With no candidates the model is not asked at all.
 */

import { assembleCleanup, chromeDecisions, HEADER_ZONE_LINES, type ChromeDecisions } from '../cleanup';
import { looksLikeInjectionAttempt, type NumberedLine } from './prompt';
import { strictParseJson } from './parse';
import type { LlmCleanupOutput } from './schema';

/** The footer zone: counts, buttons and app labels sit at the bottom. */
export const FOOTER_ZONE_LINES = 3;
/** A candidate is short: chrome is a name, a count or a label. */
export const MAX_CANDIDATE_WORDS = 8;
/** Context lines shown around each zone (so the model sees where a
 *  candidate sits relative to the post). */
const CONTEXT_LINES = 2;

function wordCount(line: string): number {
  return line.split(/\s+/).filter((t) => t.length > 0).length;
}

/** Chrome is a name, a count or a label: it never ends a sentence, carries
 *  no hashtag and is not a list item. A line that does any of those is the
 *  author's content and is never offered to the model (the measured lesson:
 *  offered content lines were the ones the model wrongly dropped). */
export function chromeShaped(line: string): boolean {
  const t = line.trim();
  if (/[.!?:;…]["'”’)]?$/.test(t)) return false;
  if (t.includes('#')) return false;
  if (/^[•▪◦*\-–—]\s/.test(t)) return false;
  return true;
}

/** A line that carries on the previous line's sentence (OCR wraps a long
 *  line, e.g. the tail of an injected instruction: it starts in lowercase)
 *  is content too. */
export function continuesASentence(line: string): boolean {
  return /^[a-z]/.test(line.trim());
}

/** The 0-based indexes of the lines the rules kept but cannot be sure about. */
export function uncertainCandidates({ normalized, keep }: ChromeDecisions): number[] {
  const n = normalized.length;
  const out: number[] = [];
  for (let i = 0; i < n; i++) {
    if (!keep[i]) continue;
    const inZone = i < HEADER_ZONE_LINES || i >= n - FOOTER_ZONE_LINES;
    if (!inZone) continue;
    const line = normalized[i];
    if (wordCount(line) === 0 || wordCount(line) > MAX_CANDIDATE_WORDS) continue;
    if (looksLikeInjectionAttempt(line)) continue;
    if (!chromeShaped(line)) continue;
    if (continuesASentence(line)) continue;
    out.push(i);
  }
  return out;
}

/** The context the model sees: header and footer zones plus a little
 *  context, the middle collapsed into a line count. */
export function shownContext({ normalized, keep }: ChromeDecisions): (NumberedLine | { gap: number })[] {
  const n = normalized.length;
  const headEnd = Math.min(n, HEADER_ZONE_LINES + CONTEXT_LINES);
  const tailStart = Math.max(headEnd, n - FOOTER_ZONE_LINES - CONTEXT_LINES);
  const line = (i: number): NumberedLine => ({ number: i + 1, text: normalized[i], removedByRules: !keep[i] });
  const out: (NumberedLine | { gap: number })[] = [];
  for (let i = 0; i < headEnd; i++) out.push(line(i));
  if (tailStart > headEnd) out.push({ gap: tailStart - headEnd });
  for (let i = tailStart; i < n; i++) out.push(line(i));
  return out;
}

export type ParsedDrops = { ok: true; drops: number[] } | { ok: false; parse: boolean; error: string };

/**
 * Strictly read the model's answer: exactly {"drop": [...]}, every entry an
 * offered candidate number (1-based), no repeats. `parse: true` marks a
 * parse failure (the pipeline's single retry applies); anything else is a
 * validation failure (fall back at once).
 */
export function parseDrops(raw: string, candidateNumbers: number[]): ParsedDrops {
  const parsed = strictParseJson(raw);
  if (!parsed.ok) return { ok: false, parse: true, error: parsed.error ?? 'unparseable' };
  const value = parsed.value as Record<string, unknown>;
  const keys = Object.keys(value);
  if (keys.length !== 1 || keys[0] !== 'drop' || !Array.isArray(value.drop)) {
    return { ok: false, parse: false, error: 'the answer must be exactly {"drop": [...]}' };
  }
  const allowed = new Set(candidateNumbers);
  const seen = new Set<number>();
  for (const entry of value.drop) {
    if (typeof entry !== 'number' || !Number.isInteger(entry) || !allowed.has(entry)) {
      return { ok: false, parse: false, error: `line ${String(entry)} is not an offered candidate` };
    }
    if (seen.has(entry)) return { ok: false, parse: false, error: `line ${entry} listed twice` };
    seen.add(entry);
  }
  return { ok: true, drops: [...seen].sort((a, b) => a - b) };
}

/** The cleanup the app may show: the rules' decisions plus the model's
 *  drops. No generated metadata — the classifier writes no text. */
export function buildOutput(decisions: ChromeDecisions, drops: number[]): LlmCleanupOutput {
  const keep = [...decisions.keep];
  for (const number of drops) keep[number - 1] = false;
  const result = assembleCleanup({ normalized: decisions.normalized, keep });
  return {
    body: result.text,
    author: null,
    source_app: null,
    tags: [],
    summary: null,
    removed_chrome: result.removedLines,
  };
}

export { chromeDecisions };
