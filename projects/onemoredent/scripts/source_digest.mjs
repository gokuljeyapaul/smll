import { createHash } from 'node:crypto';
import { readdirSync, readFileSync } from 'node:fs';
const dir = new URL('../core/', import.meta.url);
export function sourceDigest() {
  const h = createHash('sha256');
  for (const f of readdirSync(dir).filter(f => f.endsWith('.blood')).sort()) h.update(f + '\0').update(readFileSync(new URL(f, dir)));
  return h.digest('hex');
}
