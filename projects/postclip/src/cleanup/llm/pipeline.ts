/**
 * The model-cleanup pipeline orchestration (S4 — plan "LLM safety design"
 * points 2-4; A17; reframed by #162): rules first, then the per-line
 * keep/drop classifier on the few lines the rules are unsure about
 * (classify.ts), constrained generation with AT MOST ONE re-generation retry
 * on a PARSE failure, then the deterministic validator + guard, and the
 * fail-closed fallback to the deterministic cleanup with a visible flag.
 * Never shows unvalidated model text: a fallback outcome carries NO output
 * value, only the eval-only rawModelText record.
 *
 * #162 (owner decision 2026-12-12): the opt-in path has NO time limit. The
 * old 240 s cut-off is gone; the user sees progress and can Cancel (the
 * client stops the worker), and a cancelled run is a designed outcome, not a
 * failure.
 *
 * The generation step is injected as a pure async function so the vitest
 * suite can drive the orchestration logic with adversarial fakes (a stub
 * proves the ORCHESTRATION, never the model — the real model is exercised
 * by the browser eval on the real pinned weights, plan rule).
 */

import type { LlmCleanupOutput } from './schema';
import { dropJsonSchema } from './schema';
import { MAX_GENERATION_ATTEMPTS } from './parse';
import { buildCleanupMessages, type LlmMessage } from './prompt';
import { buildOutput, chromeDecisions, parseDrops, shownContext, uncertainCandidates } from './classify';
import { validateLlmCleanup, type ValidationResult } from './validate';

export type FallbackReason = 'invalid-output' | 'runtime-error' | 'cancelled';

export interface ModelCleanupResult {
  /** 'model' — a verified, guard-passed model cleanup is available. */
  kind: 'model';
  output: LlmCleanupOutput;
  validation: ValidationResult;
  /** Generation attempts used (0 = nothing to ask, 1 = first try, 2 = one retry). */
  attempts: number;
  /** How many uncertain lines the model judged (0 = the rules were sure of every line). */
  checkedLines: number;
  /** How many of those the model dropped as chrome. */
  droppedLines: number;
  latencyMs: number;
}

export interface ModelCleanupFallback {
  kind: 'fallback';
  reason: FallbackReason;
  /** Never shown to the user; recorded for the eval evidence only. */
  rawModelText?: string;
  latencyMs: number;
}

export type CleanupOutcome = ModelCleanupResult | ModelCleanupFallback;

/** One generation attempt: messages + the constraining schema in, raw text out. */
export type GenerateFn = (messages: LlmMessage[], schema: object, attempt: number) => Promise<string>;

/** Progress the UI shows while the opt-in cleanup runs (no time limit). */
export type ProgressPhase = 'checking';

export async function runModelCleanup(
  generate: GenerateFn,
  ocrLines: string[],
  opts: { now?: () => number; onProgress?: (phase: ProgressPhase, lines: number) => void } = {},
): Promise<CleanupOutcome> {
  const now = opts.now ?? Date.now;
  const started = now();
  const decisions = chromeDecisions(ocrLines);
  const candidates = uncertainCandidates(decisions).map((i) => i + 1);

  const finish = (drops: number[], attempts: number, raw: string): CleanupOutcome => {
    const validation = validateLlmCleanup(buildOutput(decisions, drops), ocrLines);
    if (!validation.ok || !validation.value) {
      return { kind: 'fallback', reason: 'invalid-output', rawModelText: raw || undefined, latencyMs: now() - started };
    }
    return {
      kind: 'model',
      output: validation.value,
      validation,
      attempts,
      checkedLines: candidates.length,
      droppedLines: drops.length,
      latencyMs: now() - started,
    };
  };

  if (candidates.length === 0) return finish([], 0, '');
  opts.onProgress?.('checking', candidates.length);
  const shown = shownContext(decisions);
  const schema = dropJsonSchema(candidates);
  let lastRaw = '';
  for (let attempt = 1; attempt <= MAX_GENERATION_ATTEMPTS; attempt++) {
    let raw: string;
    try {
      raw = await generate(buildCleanupMessages(shown, candidates, attempt), schema, attempt);
    } catch {
      return { kind: 'fallback', reason: 'runtime-error', rawModelText: lastRaw || undefined, latencyMs: now() - started };
    }
    lastRaw = raw;
    const parsed = parseDrops(raw, candidates);
    if (parsed.ok) return finish(parsed.drops, attempt, raw);
    // A17: at most ONE retry, and only for a parse failure; an answer that
    // parses but names a line that was not offered falls back at once.
    if (!parsed.parse) break;
  }
  return { kind: 'fallback', reason: 'invalid-output', rawModelText: lastRaw || undefined, latencyMs: now() - started };
}
