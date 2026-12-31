// Buildings, trees and street furniture: scaled to a true height, base at y=0, merged by material.
import { NodeIO } from '@gltf-transform/core'; import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { dedup, flatten, join, prune, weld, simplify, textureCompress, metalRough, quantize, unpartition, dequantize, meshopt, getBounds, transformMesh } from '@gltf-transform/functions';
import { MeshoptSimplifier, MeshoptEncoder } from 'meshoptimizer'; import sharp from 'sharp'; import { mkdirSync, statSync } from 'node:fs';
const OUT = process.env.OUT ?? 'out/'; mkdirSync(OUT, { recursive: true }); await MeshoptSimplifier.ready; await MeshoptEncoder.ready;
export const P = { // file, height m, triangle budget, texture
  b_brick: ['b3295edbc6', 15, 400, 1024], b_villa: ['c6ccc9af5b', 9, 1500, 1024], b_corner: ['ccee05071c', 9.5, 2500, 1024], b_loft: ['81ce14970c', 17, 2400, 1024], b_old: ['5a5defb868', 12, 2000, 512],
  b_office: ['be7583ca46', 22, 2100, 1024], b_glass: ['2dd3bdd5e0', 24, 2600, 1024], b_block: ['dcf171dca9', 20, 2700, 1024], b_tower: ['4d2c3f3450', 44, 1900, 1024], b_slab: ['1f341f8261', 30, 1500, 1024], b_shed: ['0c37b0f92c', 9, 1000, 1024], b_plant: ['08a4f422bc', 10, 2500, 1024], b_school: ['d34ac09a3c', 11, 6000, 1024],
  t_beech: ['0983d89335', 9, 2600, 512], t_birch: ['b2379f57cc', 8, 1800, 512], t_ash: ['736ac8cced', 8.5, 1700, 512], t_pine: ['d45218a3fa', 13, 1500, 512], t_maple: ['4b27adcf92', 8, 5000, 512],
  s_lamp: ['6881aa1e84', 5.2, 1500, 512], s_hydrant: ['d012d05e8b', 0.8, 900, 512], s_bench: ['2ee2bc8775', 0.9, 900, 512], s_light: ['2f720ea69c', 3, 900, 512] };
const io = new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({ 'meshopt.encoder': MeshoptEncoder });
for (const id of process.argv.slice(2).length ? process.argv.slice(2) : Object.keys(P)) { try {
  const [file, tall, budget, tex] = P[id], doc = await io.read('../assets/glb/' + file + '.glb'), root = doc.getRoot(), scene = root.getDefaultScene() ?? root.listScenes()[0];
  root.listAnimations().forEach(a => a.dispose()); await doc.transform(metalRough(), dequantize(), flatten());
  for (const n of root.listNodes()) { const m = n.getMesh(); if (!m) continue; const w = n.getWorldMatrix(); if (m.listParents().filter(p => p.propertyType === 'Node').length > 1) n.setMesh(m.clone()); transformMesh(n.getMesh(), w); n.setMatrix([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]); }
  const b = getBounds(scene), k = tall / (b.max[1] - b.min[1]), c = [(b.min[0] + b.max[0]) / 2, b.min[1], (b.min[2] + b.max[2]) / 2];
  for (const m of root.listMeshes()) transformMesh(m, [k,0,0,0,0,k,0,0,0,0,k,0,-c[0]*k,-c[1]*k,-c[2]*k,1]);
  let tris = 0; for (const m of root.listMeshes()) for (const p of m.listPrimitives()) tris += (p.getIndices()?.getCount() ?? p.getAttribute('POSITION').getCount()) / 3;
  const t = [dedup(), join({ keepNamed: false }), weld()]; if (tris > budget) t.push(simplify({ simplifier: MeshoptSimplifier, ratio: budget / tris, error: 0.01 }));
  t.push(prune(), textureCompress({ encoder: sharp, targetFormat: 'webp', resize: [tex, tex], quality: 80 }), prune(), meshopt({ encoder: MeshoptEncoder, level: 'medium', quantizePosition: 14, quantizeTexcoord: 13 }), unpartition());
  await doc.transform(...t); await io.write(OUT + id + '.glb', doc); console.log(id, (statSync(OUT + id + '.glb').size / 1e6).toFixed(2), Math.round(tris), 'W', ((b.max[0] - b.min[0]) * k).toFixed(1), 'L', ((b.max[2] - b.min[2]) * k).toFixed(1), root.listMaterials().length, 'mats', root.listTextures().length, 'tex');
} catch (e) { console.log(id, 'FAILED', e.message.slice(0, 120)); } }
