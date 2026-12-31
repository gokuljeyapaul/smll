// Turns downloaded CC BY models into small, web-ready ones: nose to -z, true size, wheels on their own hubs.
import { NodeIO, Document } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { dedup, flatten, join, prune, simplify, weld, textureCompress, metalRough, quantize, unpartition, dequantize } from '@gltf-transform/functions';
import { MeshoptSimplifier } from 'meshoptimizer';
import { meshopt } from '@gltf-transform/functions'; import { MeshoptEncoder } from 'meshoptimizer';
import sharp from 'sharp'; import { mkdirSync, statSync } from 'node:fs';
const SRC = '../assets/glb/', OUT = process.env.OUT ?? 'out/'; mkdirSync(OUT, { recursive: true });
export const LIST = { // id: [file, nose axis, length m, triangle budget, texture size, wheels?, extra]
  sedan: ['000b76f2b0', '-z', 4.79, 28000, 1024, 1], taxi: ['d4c035d585', '-z', 5.38, 60000, 768, 1], hatch: ['92766c632e', '+z', 4.02, 9000, 1024, 1], modern: ['1f216b6075', '-x', 4.2, 9000, 512, 1],
  classic: ['19c74156ac', '-z', 3.75, 10000, 1024, 1], ambulance: ['fcc1aed562', '-z', 6.6, 22000, 1024, 1], pickup: ['d5d938791b', '+z', 3.4, 14000, 1024, 1], lorry: ['2819f02722', '+x', 16.2, 9000, 1024, 1],
  cab: ['d4c035d585', '-z', 5.38, 26000, 768, 0], bus: ['1533810cfb', '+x', 10.8, 9100, 2048, 1],
  trike: ['c6dbd5f262', '+x', 3.1, 12000, 512, 0], safari: ['08c8a89f53', '+z', 4.6, 16000, 512, 1], moto: ['f623ab4092', '-x', 2.3, 9000, 512, 0], cow: ['99d333e3b4', '+z', 2.35, 4000, 1024, 0],
};
// Steering wheels: triangle counts and place of the shells that turn, [rough centre x, y, z].
const STEER = { taxi: [2476, 60], hatch: [240, 192] };
const io = new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({ 'meshopt.encoder': MeshoptEncoder }); await MeshoptSimplifier.ready; await MeshoptEncoder.ready;
const turn = { '-z': (x, z) => [x, z], '+z': (x, z) => [-x, -z], '-x': (x, z) => [-z, x], '+x': (x, z) => [z, -x] };
for (const id of process.argv.slice(2).length ? process.argv.slice(2) : Object.keys(LIST)) {
  const light = id.endsWith('_lo'), [file, nose, length, full, top, wheels] = LIST[id.replace('_lo', '')], budget = light ? { taxi_lo: 11000, sedan_lo: 6500, ambulance_lo: 7000, safari_lo: 7000, pickup_lo: 6000, classic_lo: 6000 }[id] : full, tex = light ? 512 : top, doc = await io.read(SRC + file + '.glb');
  await doc.transform(metalRough(), dequantize(), flatten());
  // Bake everything to plain triangles in one space.
  const parts = []; let lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9];
  for (const node of doc.getRoot().listNodes()) { const mesh = node.getMesh(); if (!mesh) continue; const M = node.getWorldMatrix(), flip = (M[0] * (M[5] * M[10] - M[6] * M[9]) - M[4] * (M[1] * M[10] - M[2] * M[9]) + M[8] * (M[1] * M[6] - M[2] * M[5])) < 0;
    for (const p of mesh.listPrimitives()) { if (p.getMode() !== 4) continue; const P = p.getAttribute('POSITION'), N = p.getAttribute('NORMAL'), U = p.getAttribute('TEXCOORD_0'), I = p.getIndices(), n = P.getCount(), pos = new Float32Array(n * 3), nor = new Float32Array(n * 3), uv = new Float32Array(n * 2), a = [0, 0, 0];
      for (let i = 0; i < n; i++) { P.getElement(i, a); let [x, y, z] = [0, 1, 2].map(k => M[k] * a[0] + M[4 + k] * a[1] + M[8 + k] * a[2] + M[12 + k]); [x, z] = turn[nose](x, z); pos.set([x, y, z], i * 3); [x, y, z].forEach((v, k) => { lo[k] = Math.min(lo[k], v); hi[k] = Math.max(hi[k], v); }); if (N) { N.getElement(i, a); let [u, v, w] = [0, 1, 2].map(k => M[k] * a[0] + M[4 + k] * a[1] + M[8 + k] * a[2]); [u, w] = turn[nose](u, w); const l = Math.hypot(u, v, w) || 1; nor.set([u / l, v / l, w / l], i * 3); } if (U) { U.getElement(i, a); uv.set([a[0], a[1]], i * 2); } }
      const ix = new Uint32Array(I ? I.getCount() : n); for (let i = 0; i < ix.length; i++) ix[i] = I ? I.getScalar(i) : i; if (flip) for (let i = 0; i < ix.length; i += 3) [ix[i], ix[i + 1]] = [ix[i + 1], ix[i]];
      parts.push({ pos, nor: N && nor, uv, ix, mat: p.getMaterial(), name: node.getName() }); } }
  // Ignore stray aerials when measuring: trust the length axis only.
  const k = length / (hi[2] - lo[2]), mid = [(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2]; for (const p of parts) for (let i = 0; i < p.pos.length; i++) p.pos[i] = (p.pos[i] - mid[i % 3]) * k;
  const W = (hi[0] - lo[0]) * k, H = (hi[1] - lo[1]) * k;
  // This file marks solid paint as see-through, which lets far wheels show through the cab.
  if (id === 'lorry') doc.getRoot().listMaterials().forEach(m => m.setAlphaMode('OPAQUE'));
  // Loose shells, joined where corners meet.
  const shells = [];
  for (const p of parts) { const n = p.pos.length / 3, root = new Int32Array(n).map((_, i) => i), find = i => { while (root[i] !== i) i = root[i] = root[root[i]]; return i; }, at = new Map(); for (let i = 0; i < n; i++) { const q = [0, 1, 2].map(j => Math.round(p.pos[i * 3 + j] * 2000)).join(); at.has(q) ? root[find(i)] = find(at.get(q)) : at.set(q, i); } for (let i = 0; i < p.ix.length; i += 3) { root[find(p.ix[i])] = find(p.ix[i + 1]); root[find(p.ix[i + 1])] = find(p.ix[i + 2]); }
    const g = new Map(); for (let i = 0; i < p.ix.length; i += 3) { const r = find(p.ix[i]); g.has(r) ? g.get(r).push(i) : g.set(r, [i]); } for (const tris of g.values()) { const a = [1e9, 1e9, 1e9], b = [-1e9, -1e9, -1e9]; for (const t of tris) for (let j = 0; j < 3; j++) for (let q = 0; q < 3; q++) { const v = p.pos[p.ix[t + j] * 3 + q]; a[q] = Math.min(a[q], v); b[q] = Math.max(b[q], v); } shells.push({ p, tris, a, b, to: 'body' }); } }
  const hubs = [];
  if (wheels) { const round = shells.filter(s => { const dy = s.b[1] - s.a[1], dz = s.b[2] - s.a[2], cx = Math.abs(s.a[0] + s.b[0]) / 2; return dy > 0.45 && dy < 1.15 && Math.abs(dy - dz) < 0.12 * dy && s.a[1] < 0.12 && s.b[0] - s.a[0] < 0.75 && cx > W * 0.22; });
    for (const s of round) { const c = [0, 1, 2].map(q => (s.a[q] + s.b[q]) / 2), r = (s.b[1] - s.a[1]) / 2, h = hubs.find(h => Math.abs(h.c[2] - c[2]) < r && h.c[0] * c[0] > 0); if (!h) hubs.push({ c, r }); else if (r > h.r) { h.c = c; h.r = r; } }
    for (const s of shells) { const h = hubs.find(h => [s.a, s.b].every(q => Math.hypot(q[1] - h.c[1], q[2] - h.c[2]) < h.r * 1.45 && Math.abs(q[1] - h.c[1]) < h.r * 1.03 && Math.abs(q[2] - h.c[2]) < h.r * 1.03) && s.a[0] * h.c[0] > 0 && Math.abs((s.a[0] + s.b[0]) / 2) > W * 0.2); if (h) s.to = h; } }
  if (STEER[id]) for (const s of shells) if (STEER[id].includes(s.tris.length) && Math.abs((s.a[0] + s.b[0]) / 2 + 0.375) < 0.03 && s.a[2] > -0.6 && s.b[2] < -0.38 && s.a[1] > 0.55) s.to = 'steer';
  // The big vehicles have no inside, so they borrow this one's dashboard and doors.
  if (id === 'cab') { for (let i = shells.length; i--;) { const h = shells[i], v = (t, q) => (h.p.pos[h.p.ix[t] * 3 + q] + h.p.pos[h.p.ix[t + 1] * 3 + q] + h.p.pos[h.p.ix[t + 2] * 3 + q]) / 3; if (!/lambert[345]SG/.test(h.p.mat.getName())) { shells.splice(i, 1); continue; } h.whole = h.tris.length; h.tris = h.tris.filter(t => v(t, 2) > -1.4 && v(t, 2) < 0.35 && v(t, 1) < (Math.abs(v(t, 0)) > 0.6 ? 0.98 : 1.17) && v(t, 1) > 0.25 && !(/lambert3SG/.test(h.p.mat.getName()) && (v(t, 1) > 1.02 || Math.abs(v(t, 0)) > 0.65))); if (!h.tris.length) shells.splice(i, 1); } for (const s of shells) s.to = [2476, 60].includes(s.tris.length) && s.a[2] > -0.6 && s.b[2] < -0.38 && s.a[1] > 0.55 ? 'steer' : 'body'; }
  const st = shells.filter(s => s.to === 'steer'), pivot = st.length && [0, 1, 2].map(q => { const big = st.reduce((a, b) => b.b[0] - b.a[0] > a.b[0] - a.a[0] ? b : a); return (big.a[q] + big.b[q]) / 2; });
  if (id === 'lorry') for (const s of shells) { const z = (s.a[2] + s.b[2]) / 2; s.trail = (s.to.c ? s.to.c[2] : z) > -length / 2 + 6.4 || s.b[2] > 0; }
  const root = doc.getRoot(), scene = root.listScenes()[0]; root.listNodes().forEach(n => n.dispose()); root.listMeshes().forEach(m => m.dispose()); root.listAnimations().forEach(m => m.dispose()); root.listSkins().forEach(m => m.dispose()); root.listCameras().forEach(m => m.dispose());
  const buffer = root.listBuffers()[0] ?? doc.createBuffer(), hubName = h => `wheel_${h.c[2] < 0 ? 'f' : 'r'}${h.c[0] < 0 ? 'l' : 'r'}_${hubs.indexOf(h)}`;
  const nodes = new Map(); const nodeFor = s => { const key = (s.trail ? 'trailer/' : '') + (s.to.c ? hubName(s.to) : s.to); if (!nodes.has(key)) { const n = doc.createNode(key).setMesh(doc.createMesh(key)); if (s.to.c) n.setTranslation(s.to.c); if (s.to === 'steer') n.setTranslation(pivot); scene.addChild(n); nodes.set(key, { n, by: new Map() }); } return nodes.get(key); };
  for (const s of shells) { const n = nodeFor(s), m = s.p.mat; if (!n.by.has(m)) n.by.set(m, []); n.by.get(m).push(s); }
  let tris = 0;
  for (const [, { n, by }] of nodes) for (const [m, list] of by) { const at = n.getTranslation(), pos = [], nor = [], uv = [], ix = []; for (const s of list) { const map = new Map(); for (const t of s.tris) for (let j = 0; j < 3; j++) { const v = s.p.ix[t + j]; if (!map.has(v)) { map.set(v, pos.length / 3); for (let q = 0; q < 3; q++) pos.push(s.p.pos[v * 3 + q] - at[q]); nor.push(...(s.p.nor ? s.p.nor.subarray(v * 3, v * 3 + 3) : [0, 1, 0])); uv.push(s.p.uv[v * 2], s.p.uv[v * 2 + 1]); } ix.push(map.get(v)); } }
      const acc = (a, t) => doc.createAccessor().setType(t).setArray(a).setBuffer(buffer); const prim = doc.createPrimitive().setAttribute('POSITION', acc(new Float32Array(pos), 'VEC3')).setAttribute('NORMAL', acc(new Float32Array(nor), 'VEC3')).setIndices(acc(new Uint32Array(ix), 'SCALAR')).setMaterial(m); if (m && root.listTextures().length) prim.setAttribute('TEXCOORD_0', acc(new Float32Array(uv), 'VEC2')); n.getMesh().addPrimitive(prim); tris += ix.length / 3; }
  const t = [weld(), prune({ keepAttributes: false }), dedup()]; if (tris > budget) t.push(simplify({ simplifier: MeshoptSimplifier, ratio: budget / tris, error: light ? 0.02 : 0.004 }));
  t.push(textureCompress({ encoder: sharp, targetFormat: 'webp', resize: [tex, tex], quality: 82 }), prune(), meshopt({ encoder: MeshoptEncoder, level: 'medium', quantizePosition: 14, quantizeTexcoord: 13 }), unpartition());
  await doc.transform(...t); await io.write(OUT + id + '.glb', doc);
  console.log(id, (statSync(OUT + id + '.glb').size / 1e6).toFixed(2) + ' MB', Math.round(tris), 'tris', `W ${W.toFixed(2)} H ${H.toFixed(2)}`, 'hubs', hubs.map(h => h.c.map(x => +x.toFixed(2)).join() + ' r' + h.r.toFixed(2)).join(' | '), 'mats', root.listMaterials().map(m => m.getName() + (m.getAlphaMode() !== 'OPAQUE' ? '*' : '')).slice(0, 16).join());
}
