/**
 * Shared e2e helper (R2-2, A45): the HOST side of the embedding test — a
 * tiny static server on a FIXED port, reachable at TWO origins
 * (http://localhost:4199 and http://127.0.0.1:4199) — an allow-listed one
 * and a non-allow-listed one. The app itself stays on the Playwright
 * webServer (http://localhost:4173), so the host page and the embedded app
 * are always on DIFFERENT origins.
 *
 * I146 (issue #146, review-2026-12-08): the server used to bind
 * `listen(PORT, '::')` (dual-stack wildcard), which hard-requires IPv6 — on
 * hosts without it the bind fails with EAFNOSUPPORT and the whole spec dies
 * ("A passing result currently depends on the runner, not the code"). It
 * now uses the shared scripts/lib/listen-loopback.mjs helper: 127.0.0.1
 * ALWAYS, plus ::1 when an IPv6 probe succeeds, so both origins resolve on
 * every host, with and without IPv6. The two origins are loopback addresses
 * only — the wildcard bind never served anything else.
 */
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { listenLoopback, type ListenLoopbackHandle } from '../../scripts/lib/listen-loopback.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
export const HOST_SERVER_PORT = 4199;
export const HOST_ORIGIN_ALLOWED = `http://localhost:${HOST_SERVER_PORT}`;
export const HOST_ORIGIN_STRANGER = `http://127.0.0.1:${HOST_SERVER_PORT}`;
/** The embedded app's origin (the Playwright webServer). */
export const APP_ORIGIN = 'http://localhost:4173';

let host: ListenLoopbackHandle | null = null;
let started: Promise<void> | null = null;

export async function startHostServer(): Promise<void> {
  started ??= new Promise<void>((resolve, reject) => {
    const html = readFileSync(join(HERE, '..', 'fixtures', 'host', 'host.html'), 'utf-8');
    const png = readFileSync(join(HERE, '..', '..', 'fixtures', 'images', 'clean01.png'));
    void listenLoopback(HOST_SERVER_PORT, (req, res) => {
        const path = (req.url ?? '/').split('?')[0];
        if (path === '/host.html' || path === '/') {
          res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
          res.end(html);
        } else if (path === '/fixture.png') {
          res.writeHead(200, { 'content-type': 'image/png' });
          res.end(png);
        } else {
          res.writeHead(404, { 'content-type': 'text/plain' });
          res.end('not found');
        }
      })
      .then((handle) => {
        host = handle;
        resolve();
      }, reject);
  });
  await started;
}

export async function stopHostServer(): Promise<void> {
  if (!started) return;
  await started.catch(() => {}); // a failed start must not wedge the stop
  const handle = host;
  host = null;
  started = null;
  await handle?.close();
}
