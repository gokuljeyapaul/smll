/**
 * Shared loopback listener (issue #146, review-2026-12-08): serve ONE HTTP
 * handler on 127.0.0.1:port ALWAYS, and ALSO on ::1:port when the stack has
 * usable IPv6 — so both origins the embedding tests and the demo/gallery
 * scripts need (`localhost:PORT` = the allow-listed origin, `127.0.0.1:PORT`
 * = the stranger origin) resolve on EVERY host, with or without IPv6.
 *
 * This replaces the former `listen(PORT, '::')` (dual-stack wildcard), which
 * hard-required IPv6: on hosts without it the bind fails with
 * `EAFNOSUPPORT` ("listen EAFNOSUPPORT: address family not supported
 * :::PORT") and everything downstream dies (review run: 86 passed / 2 failed
 * — the a43 spec in both engines). Loopback is all these servers ever
 * served; the wildcard bind bought nothing.
 *
 * Used by all three former listen(PORT, '::') sites (issue #146):
 *   - e2e/helpers/host-server.ts  (the a43/a45 cross-origin iframe specs)
 *   - scripts/capture_owner_gallery_r2_2.mjs
 *   - scripts/make_full_demo_video.mjs
 */
import { createServer } from 'node:http';

/**
 * True when an ephemeral bind on ::1 works — i.e. the stack has usable IPv6
 * loopback. On a host without IPv6 (or under the I146 probe) the bind fails
 * (EAFNOSUPPORT) and this resolves `false`; it never throws.
 */
export async function hasIPv6Loopback() {
  return await new Promise((resolve) => {
    const probe = createServer(() => {});
    probe.once('error', () => resolve(false));
    probe.listen(0, '::1', () => {
      probe.close(() => resolve(true));
    });
  });
}

/**
 * Listen on loopback: 127.0.0.1 first (REQUIRED — the stranger origin), then
 * ::1 when IPv6 exists (localhost on IPv6-capable stacks). A failure to bind
 * 127.0.0.1 — or ::1 after a successful probe — REJECTS loudly (fail-closed:
 * a silent v4-only fallback on an IPv6 host would make `localhost` hit some
 * OTHER server's ::1 listener, a correctness hazard for the origin tests).
 *
 * @param {number} port
 * @param {(req: import('node:http').IncomingMessage, res: import('node:http').ServerResponse) => void} handler
 * @returns {Promise<{ addresses: (string | undefined)[]; close(): Promise<void> }>}
 */
export async function listenLoopback(port, handler) {
  const servers = [];
  const listenOne = async (host) => {
    const server = createServer(handler);
    await new Promise((resolve, reject) => {
      const onListenError = (err) => reject(err);
      server.once('error', onListenError);
      server.listen(port, host, () => {
        server.removeListener('error', onListenError);
        // Post-listen socket errors (rare accept/read failures) must not
        // crash the process; the request handler reports real failures.
        server.on('error', () => {});
        resolve();
      });
    });
    servers.push(server);
  };
  await listenOne('127.0.0.1');
  if (await hasIPv6Loopback()) {
    await listenOne('::1');
  }
  return {
    addresses: servers.map((s) => s.address()?.address),
    close: async () => {
      await Promise.all(
        servers.map((s) => new Promise((resolve) => s.close(() => resolve()))),
      );
    },
  };
}
