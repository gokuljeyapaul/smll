/**
 * The main-thread client for the model-cleanup Worker (S4; #162). One
 * cleanup at a time. There is NO time limit (#162, owner decision): the
 * user sees progress and can Cancel. Cancel terminates the worker (a wasm
 * generation cannot be interrupted from inside), resolves the pending run as
 * a designed 'cancelled' outcome, and the next cleanup starts a fresh worker
 * (the model reloads from the local cache — never the network).
 *
 * If the worker dies on its own (a wasm abort kills the thread), the client
 * fails closed: every pending and FUTURE call resolves as a runtime-error
 * fallback — the app keeps the deterministic cleanup and says so (plan
 * point 4), never a silent gap.
 */

import type { CleanupOutcome, ProgressPhase } from './pipeline';
import type { WorkerRequest, WorkerResponse } from './worker';

export interface ClientResult {
  outcome: CleanupOutcome;
  /** Non-user debug detail (worker error message); never post text. */
  detail?: string;
}

export type CleanupProgress = { phase: ProgressPhase | 'loading'; lines: number };

interface Pending {
  resolve: (result: ClientResult) => void;
  onProgress?: (progress: CleanupProgress) => void;
  started: number;
}

/** The Worker factory (injectable so vitest can drive the client without a
 *  browser; the app uses the real module worker). */
export type WorkerFactory = () => Worker;

const defaultFactory: WorkerFactory = () =>
  new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' });

export class LlmCleanupClient {
  private worker: Worker | null = null;
  private nextId = 1;
  private pending = new Map<number, Pending>();
  private broken = false;

  constructor(private readonly factory: WorkerFactory = defaultFactory) {}

  private ensureWorker(): Worker {
    if (this.worker) return this.worker;
    const worker = this.factory();
    worker.addEventListener('message', (event: MessageEvent<WorkerResponse>) => {
      const data = event.data;
      const pending = this.pending.get(data.id);
      if (!pending) return;
      if (data.type === 'progress') {
        pending.onProgress?.({ phase: data.phase, lines: data.lines });
        return;
      }
      this.pending.delete(data.id);
      pending.resolve({ outcome: data.outcome, detail: data.detail });
    });
    worker.addEventListener('error', () => {
      if (this.worker === worker) this.failAll('the cleanup worker crashed');
    });
    worker.addEventListener('messageerror', () => {
      if (this.worker === worker) this.failAll('the cleanup worker received an unserializable message');
    });
    this.worker = worker;
    return worker;
  }

  /** Fail closed: resolve every pending request as a runtime error and
   *  disable the worker for the rest of the session. */
  private failAll(why: string): void {
    this.broken = true;
    this.worker?.terminate();
    this.worker = null;
    console.warn(`postclip: model-cleanup worker failed (${why}); falling back to the standard cleanup`);
    for (const [, pending] of this.pending) {
      pending.resolve({
        outcome: { kind: 'fallback', reason: 'runtime-error', latencyMs: 0 },
        detail: 'worker-unavailable',
      });
    }
    this.pending.clear();
  }

  /** #162: the user's Cancel. Stops the running cleanup NOW (terminates the
   *  worker) and resolves it as 'cancelled'. Not a failure: the next
   *  cleanup starts a fresh worker. Returns whether anything was running. */
  cancel(): boolean {
    if (this.pending.size === 0) return false;
    this.worker?.terminate();
    this.worker = null;
    for (const [, pending] of this.pending) {
      pending.resolve({
        outcome: { kind: 'fallback', reason: 'cancelled', latencyMs: Date.now() - pending.started },
        detail: 'cancelled-by-user',
      });
    }
    this.pending.clear();
    return true;
  }

  /** Run one model cleanup. Resolves ONLY with a designed outcome: a
   *  guard-passed model result, an explicit fallback, or 'cancelled' —
   *  never throws, never times out. */
  async cleanup(
    lines: string[],
    opts: { onProgress?: (progress: CleanupProgress) => void; testDelayMs?: number } = {},
  ): Promise<ClientResult> {
    if (this.broken) {
      return {
        outcome: { kind: 'fallback', reason: 'runtime-error', latencyMs: 0 },
        detail: 'worker-unavailable',
      };
    }
    const worker = this.ensureWorker();
    const id = this.nextId++;
    return new Promise<ClientResult>((resolve) => {
      this.pending.set(id, { resolve, onProgress: opts.onProgress, started: Date.now() });
      const request: WorkerRequest = { type: 'cleanup', id, lines, testDelayMs: opts.testDelayMs };
      worker.postMessage(request);
    });
  }
}

/** The app's single client instance (the worker outlives picks; the model
 *  loads once per session unless the user cancels a run). */
export const llmCleanupClient = new LlmCleanupClient();
