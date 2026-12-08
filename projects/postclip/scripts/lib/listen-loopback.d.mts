/**
 * Type declarations for scripts/lib/listen-loopback.mjs (issue #146) — the
 * shared 127.0.0.1 + probed-::1 loopback listener used by the a43/a45 e2e
 * host server and the two demo/gallery scripts. Plain JS at runtime (the
 * .mjs scripts import it directly); typed here for `tsc --noEmit`, which
 * covers e2e/helpers/host-server.ts.
 */
import type { IncomingMessage, ServerResponse } from 'node:http';

export type ListenLoopbackHandle = {
  /** The bound addresses, in bind order: '127.0.0.1' (always), then '::1' when IPv6 exists. */
  addresses: (string | undefined)[];
  close(): Promise<void>;
};

export function hasIPv6Loopback(): Promise<boolean>;

export function listenLoopback(
  port: number,
  handler: (req: IncomingMessage, res: ServerResponse) => void,
): Promise<ListenLoopbackHandle>;
