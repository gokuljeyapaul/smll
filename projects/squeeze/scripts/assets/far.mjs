// Far-away traffic: the same parts at about a tenth of the triangles, geometry only; the near model lends its materials.
import { NodeIO } from '@gltf-transform/core'; import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { weld, simplify, prune, dedup, reorder, quantize, meshopt } from '@gltf-transform/functions'; import { MeshoptSimplifier, MeshoptDecoder, MeshoptEncoder } from 'meshoptimizer'; import { mkdirSync, statSync } from 'fs';
await Promise.all([MeshoptSimplifier.ready, MeshoptDecoder.ready, MeshoptEncoder.ready]); const io = new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({ 'meshopt.decoder': MeshoptDecoder, 'meshopt.encoder': MeshoptEncoder });
const [from, to] = process.argv.slice(2); mkdirSync(to, { recursive: true });
await Promise.all(['sedan_lo', 'classic_lo', 'taxi_lo', 'safari_lo', 'pickup_lo', 'ambulance_lo', 'bus', 'moto', 'trike', 'hatch'].map(async n => {
  const d = await io.read(`${from}/${n}.glb`); const count = () => d.getRoot().listNodes().reduce((s, o) => s + (o.getMesh()?.listPrimitives().reduce((a, p) => a + p.getIndices().getCount() / 3, 0) ?? 0), 0), was = count();
  for (const m of d.getRoot().listMaterials()) { m.setBaseColorTexture(null).setNormalTexture(null).setMetallicRoughnessTexture(null).setOcclusionTexture(null).setEmissiveTexture(null); }
  await d.transform(weld(), prune({ keepAttributes: true }));
  for (const mesh of d.getRoot().listMeshes()) for (const p of mesh.listPrimitives()) { const pos = p.getAttribute('POSITION'), ix = p.getIndices(), src = new Uint32Array(ix.getArray()), P = new Float32Array(pos.getCount() * 3), v = []; for (let i = 0; i < pos.getCount(); i++) { pos.getElement(i, v); P.set(v, i * 3); } const want = Math.min(src.length, Math.max(24, Math.floor(src.length / 3 * Math.min(1, 1700 / was)) * 3)); let [out] = MeshoptSimplifier.simplify(src, P, 3, want, 0.12, ['Prune']); if (out.length > want * 1.6) [out] = MeshoptSimplifier.simplifySloppy(src, P, 3, null, want, 0.3); if (out.length) ix.setArray(out); }
  await d.transform(prune({ keepAttributes: true }), reorder({ encoder: MeshoptEncoder }), meshopt({ encoder: MeshoptEncoder, level: 'medium' })); const f = `${to}/${n.replace('_lo', '')}_far.glb`; await io.write(f, d); console.log(n, was, '→', count(), (statSync(f).size / 1024 | 0) + 'k');
}));
