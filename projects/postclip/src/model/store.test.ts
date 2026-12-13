// @vitest-environment node
/**
 * OpfsModelStore promote (#186). The e2e suite proves the real OPFS backend
 * in Chromium; these tests pin HOW the verified temp becomes the cache entry,
 * with a small in-memory stand-in for the OPFS handles (stubs prove the call
 * pattern only, never real storage behaviour).
 *
 * Why it matters: promoting by copy writes the 397 MB model a second time
 * (a second writable, its own swap file and commit). On CI runners that step
 * intermittently never settled (PR #185). A move is a rename: no second copy.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { OpfsModelStore } from './store';

class FakeWritable {
  private parts: Uint8Array[] = [];
  constructor(private readonly file: FakeFileHandle) {}
  async write(data: Uint8Array | { bytes: Uint8Array }): Promise<void> {
    this.parts.push(data instanceof Uint8Array ? data : data.bytes);
  }
  async close(): Promise<void> {
    const total = this.parts.reduce((n, p) => n + p.length, 0);
    const out = new Uint8Array(total);
    let at = 0;
    for (const p of this.parts) {
      out.set(p, at);
      at += p.length;
    }
    this.file.bytes = out;
  }
}

class FakeFileHandle {
  bytes = new Uint8Array(0);
  writablesOpened = 0;
  moves: string[] = [];
  constructor(
    public name: string,
    private readonly dir: FakeDir,
  ) {}
  async createWritable(): Promise<FakeWritable> {
    this.writablesOpened += 1;
    return new FakeWritable(this);
  }
  async getFile(): Promise<{ size: number; bytes: Uint8Array; arrayBuffer: () => Promise<ArrayBuffer> }> {
    const bytes = this.bytes;
    return { size: bytes.length, bytes, arrayBuffer: async () => bytes.slice().buffer };
  }
  async move(destOrName: FakeDir | string, maybeName?: string): Promise<void> {
    const newName = typeof destOrName === 'string' ? destOrName : (maybeName ?? this.name);
    this.moves.push(newName);
    this.dir.files.delete(this.name);
    this.name = newName;
    this.dir.files.set(newName, this);
  }
}

class FakeDir {
  files = new Map<string, FakeFileHandle>();
  async getFileHandle(name: string, opts?: { create?: boolean }): Promise<FakeFileHandle> {
    let fh = this.files.get(name);
    if (!fh) {
      if (!opts?.create) throw new DOMException('not found', 'NotFoundError');
      fh = new FakeFileHandle(name, this);
      this.files.set(name, fh);
    }
    return fh;
  }
  async getDirectoryHandle(): Promise<FakeDir> {
    return this;
  }
  async removeEntry(name: string): Promise<void> {
    if (!this.files.delete(name)) throw new DOMException('not found', 'NotFoundError');
  }
}

function stubOpfs(withMove: boolean): FakeDir {
  const dir = new FakeDir();
  if (!withMove) {
    // a browser without FileSystemHandle.move(): the handles lack it
    const orig = dir.getFileHandle.bind(dir);
    dir.getFileHandle = async (name, opts) => {
      const fh = await orig(name, opts);
      (fh as unknown as { move?: unknown }).move = undefined;
      return fh;
    };
  }
  vi.stubGlobal('navigator', { storage: { getDirectory: async () => dir } });
  return dir;
}

const chunk = (n: number, fill: number) => new Uint8Array(n).fill(fill);

describe('OpfsModelStore.promoteTemp (#186)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('promotes the verified temp by MOVING it (no second 397 MB copy)', async () => {
    const dir = stubOpfs(true);
    const store = new OpfsModelStore();
    await store.appendTemp(chunk(1000, 1));
    await store.appendTemp(chunk(500, 2));
    await store.promoteTemp('model-abc.gguf');

    const dest = dir.files.get('model-abc.gguf');
    expect(dest, 'the cache entry exists').toBeDefined();
    expect(dest!.moves, 'the temp was renamed into place').toEqual(['model-abc.gguf']);
    expect(dest!.writablesOpened, 'exactly one writable: the streaming temp; no copy writable').toBe(1);
    expect(await store.size('model-abc.gguf')).toBe(1500);
    expect(dir.files.has('.partial-download'), 'no temp left behind').toBe(false);
  });

  it('falls back to the streaming copy where move() is unavailable', async () => {
    const dir = stubOpfs(false);
    const store = new OpfsModelStore();
    await store.appendTemp(chunk(800, 3));
    await store.promoteTemp('model-def.gguf');
    expect(await store.size('model-def.gguf')).toBe(800);
    expect(dir.files.has('.partial-download')).toBe(false);
  });
});
