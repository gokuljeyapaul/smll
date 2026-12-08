// @vitest-environment node
/**
 * Unit regression for scripts/lib/listen-loopback.mjs (issue #146,
 * review-2026-12-08): the shared helper that replaced the three
 * `listen(PORT, '::')` sites. The property I146 is about: 127.0.0.1 is
 * served on EVERY host; ::1 is served exactly when the stack has usable
 * IPv6 — so the localhost origin never depends on the runner's stack.
 * Real sockets on loopback (no stubs): the RED/GREEN engine-level proof is
 * the a43/a45 spec run with and without IPv6 (docs/evidence/I146/); this is
 * the host-level seam.
 */
import { describe, expect, it } from 'vitest';
import { createServer } from 'node:http';
import { listenLoopback, hasIPv6Loopback } from '../../scripts/lib/listen-loopback.mjs';

/** Grab a free TCP port (bind :0, read it, close) to keep tests parallel-safe. */
async function freePort(family = '127.0.0.1') {
  const probe = createServer(() => {});
  await new Promise<void>((resolve) => probe.listen(0, family, () => resolve()));
  const addr = probe.address();
  if (typeof addr !== 'object' || addr === null) throw new Error('probe did not bind a port');
  const { port } = addr;
  await new Promise<void>((resolve) => probe.close(() => resolve()));
  return port;
}

describe('listen-loopback (I146)', () => {
  it('serves the handler on 127.0.0.1 on every host', async () => {
    const port = await freePort();
    const handle = await listenLoopback(port, (_req, res) => {
      res.writeHead(200, { 'content-type': 'text/plain' });
      res.end('i146-ok');
    });
    try {
      const res = await fetch(`http://127.0.0.1:${port}/host.html`);
      expect(res.status).toBe(200);
      expect(await res.text()).toBe('i146-ok');
    } finally {
      await handle.close();
    }
  });

  it('also binds ::1 exactly when the stack has usable IPv6 (never a hard requirement)', async () => {
    const ipv6 = await hasIPv6Loopback();
    const port = await freePort(ipv6 ? '::1' : '127.0.0.1');
    const handle = await listenLoopback(port, (_req, res) => {
      res.writeHead(200);
      res.end('v6-ok');
    });
    try {
      if (ipv6) {
        expect(handle.addresses).toEqual(['127.0.0.1', '::1']);
        const res = await fetch(`http://[::1]:${port}/`);
        expect(res.status).toBe(200);
        expect(await res.text()).toBe('v6-ok');
      } else {
        // A host without IPv6 (or under the I146 probe): the v4 loopback is
        // still served and the helper stays silent about ::1 — the exact
        // EAFNOSUPPORT class of failure I146 fixes.
        expect(handle.addresses).toEqual(['127.0.0.1']);
      }
    } finally {
      await handle.close();
    }
  });

  it('close() stops every listener it opened', async () => {
    const port = await freePort();
    const handle = await listenLoopback(port, (_req, res) => res.end('bye'));
    const ipv6 = await hasIPv6Loopback();
    await handle.close();
    const refused = async (url: string) => {
      try {
        await fetch(url, { signal: AbortSignal.timeout(1500) });
        return false;
      } catch {
        return true;
      }
    };
    expect(await refused(`http://127.0.0.1:${port}/`)).toBe(true);
    if (ipv6) expect(await refused(`http://[::1]:${port}/`)).toBe(true);
  });

  it('fails closed when the port is taken (a wrong listener must never be served silently)', async () => {
    const port = await freePort();
    const squatter = await listenLoopback(port, (_req, res) => res.end('not-postclip'));
    try {
      await expect(listenLoopback(port, (_req, res) => res.end('postclip'))).rejects.toThrow();
    } finally {
      await squatter.close();
    }
  });
});
