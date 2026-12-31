// Tiny static server for local play and tests: node scripts/serve.mjs [port]
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';
const root = fileURLToPath(new URL('../web/', import.meta.url));
const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json' };
export function serve(port = 0) {
  return new Promise(done => { const s = createServer(async (q, r) => {
    const p = normalize(decodeURIComponent(new URL(q.url, 'http://x').pathname)).replace(/\/$/, '/index.html');
    try { const b = await readFile(join(root, p)); r.writeHead(200, { 'content-type': types[extname(p)] ?? 'application/octet-stream' }).end(b); } catch { r.writeHead(404).end('not found'); }
  }).listen(port, '127.0.0.1', () => done(s)); });
}
if (process.argv[1] === fileURLToPath(import.meta.url)) { const s = await serve(+process.argv[2] || 4173); console.log(`http://127.0.0.1:${s.address().port}/`); }
