/**
 * The model cleanup output schema (S4 — plan "LLM safety design" point 2,
 * A17). Since #162 the model answers only the keep/drop question
 * (dropJsonSchema below); classify.ts builds this shape from the rules'
 * decisions plus the model's drops, and validate.ts checks it:
 *
 *   { body, author|null, source_app|null, tags[<=5], summary<=280, removed_chrome[] }
 *
 * Extra fields are rejected (never silently ignored): anything outside the
 * contract never reaches the user (A17 "schema-validated").
 */

/** Hard bounds the validator enforces on every field (fail-closed). */
export const SCHEMA_BOUNDS = {
  /** tags: at most 5 short suggestions. */
  maxTags: 5,
  /** summary: at most 280 characters (the plan's bound). */
  maxSummaryChars: 280,
  /** tags: each tag short enough to be a tag, not a sentence. */
  maxTagChars: 40,
  /** removed_chrome: at most 20 accounted removals. */
  maxRemovedChromeEntries: 20,
  /** body: never more than 1.5x the OCR text (catches runaway repetition). */
  maxBodyToOcrCharRatio: 1.5,
  /** body: never fewer than half the OCR tokens kept unaccounted (guard),
   * expressed as the precision bar below. */
  /** Faithfulness bar (plan point 3): body multiset precision vs OCR. */
  minBodyPrecision: 0.98,
} as const;

/** The validated model-cleanup result the app may show (after the guard). */
export interface LlmCleanupOutput {
  body: string;
  author: string | null;
  source_app: string | null;
  tags: string[];
  summary: string | null;
  removed_chrome: string[];
}

/** The raw model output, before any validation (shape unknown). */
export type RawModelOutput = unknown;

/**
 * The JSON Schema handed to the runtime for CONSTRAINED DECODING (A17), #162:
 * the keep/drop answer. wllama (llama.cpp WASM) compiles it into a GBNF
 * grammar, so the model can only emit {"drop": [...]} with numbers drawn from
 * THIS screenshot's candidate lines: it cannot name a line the rules did not
 * offer, and it cannot write any text at all.
 */
export function dropJsonSchema(candidates: number[]) {
  return {
    type: 'object',
    properties: {
      drop: {
        type: 'array',
        items: { type: 'integer', enum: [...candidates] },
        maxItems: candidates.length,
      },
    },
    required: ['drop'],
    additionalProperties: false,
  } as const;
}
