// Hard-surface vehicles: bevelled shells cut from real side profiles (wheel arches, window
// openings), pulled in at the ends and the roof, then dressed with panel gaps, lamps and alloys.
import * as THREE from '../vendor/three.module.min.js';
import { mat, box, bake, glow } from './kit.js';

export const paint = c => mat(c, { roughness: 0.42, metalness: 0.35, clearcoat: 1, clearcoatRoughness: 0.06, physical: true });
const glass = () => mat('#141d24', { roughness: 0.04, metalness: 0.85, envMapIntensity: 1.6 });
const trim = () => mat('#1a1b1d', { roughness: 0.65 }), chrome = () => mat('#c9ccd0', { roughness: 0.18, metalness: 1 });

// Average normals across gentle joins and keep the sharp ones: rolled metal with crisp edges.
export function crease(g, degrees = 34) {
  g = g.index ? g.toNonIndexed() : g;
  const p = g.attributes.position, n = p.count, face = [], at = new Map(), out = new Float32Array(n * 3), a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3(), limit = Math.cos(degrees * Math.PI / 180);
  for (let i = 0; i < n; i += 3) { a.fromBufferAttribute(p, i); b.fromBufferAttribute(p, i + 1).sub(a); c.fromBufferAttribute(p, i + 2).sub(a); const f = b.clone().cross(c); face.push(f.clone().normalize(), f); }
  const key = i => `${Math.round(p.getX(i) * 2e3)},${Math.round(p.getY(i) * 2e3)},${Math.round(p.getZ(i) * 2e3)}`;
  for (let i = 0; i < n; i++) { const k = key(i); at.has(k) ? at.get(k).push(i) : at.set(k, [i]); }
  for (let i = 0; i < n; i++) { const mine = face[(i / 3 | 0) * 2], s = new THREE.Vector3(); for (const j of at.get(key(i))) { const f = (j / 3 | 0) * 2; if (face[f].dot(mine) > limit) s.add(face[f + 1]); } s.normalize().toArray(out, i * 3); }
  g.setAttribute('normal', new THREE.BufferAttribute(out, 3)); return g;
}
// Split long edges until the skin is fine enough to bend.
export function refine(g, max = 0.2, rounds = 5) {
  let v = Array.from((g.index ? g.toNonIndexed() : g).attributes.position.array);
  for (let r = 0; r < rounds; r++) {
    const o = []; let split = false;
    for (let i = 0; i < v.length; i += 9) {
      const p = [v.slice(i, i + 3), v.slice(i + 3, i + 6), v.slice(i + 6, i + 9)], m = p.map((a, k) => { const b = p[(k + 1) % 3]; return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) > max ? a.map((x, j) => (x + b[j]) / 2) : null; }), n = m.filter(Boolean).length;
      if (!n) { o.push(...p.flat()); continue; } split = true;
      if (n === 3) o.push(...p[0], ...m[0], ...m[2], ...m[0], ...p[1], ...m[1], ...m[2], ...m[1], ...p[2], ...m[0], ...m[1], ...m[2]);
      else { const k = n === 1 ? m.findIndex(Boolean) : (m.findIndex(x => !x) + 1) % 3, [A, B, C] = [p[k], p[(k + 1) % 3], p[(k + 2) % 3]], M = m[k], N = m[(k + 1) % 3]; if (n === 1) o.push(...A, ...M, ...C, ...M, ...B, ...C); else o.push(...M, ...B, ...N, ...A, ...M, ...N, ...A, ...N, ...C); }
    }
    v = o; if (!split) break;
  }
  const out = new THREE.BufferGeometry(); out.setAttribute('position', new THREE.Float32BufferAttribute(v, 3)); out.setAttribute('uv', new THREE.Float32BufferAttribute(new Float32Array(v.length / 3 * 2), 2)); return out;
}

function shell(shape, width, m, shape3, bevel = 0.045) {
  const g = new THREE.ExtrudeGeometry(shape, { depth: width - 2 * bevel, bevelEnabled: true, bevelSize: bevel, bevelThickness: bevel, bevelSegments: 3, bevelOffset: -bevel, curveSegments: 14 });
  g.translate(0, 0, -(width - 2 * bevel) / 2); g.rotateY(Math.PI / 2);
  const p = g.attributes.position; for (let i = 0; i < p.count; i++) { const [x, y, z] = shape3(p.getX(i), p.getY(i), -p.getZ(i)); p.setXYZ(i, x, y, -z); }
  g.clearGroups(); const mesh = new THREE.Mesh(crease(g), m); mesh.castShadow = mesh.receiveShadow = true; return mesh;
}
// Straight runs get extra points so the plan-view curve is smooth.
function line(s, pts) { let [a, b] = pts[0]; s.lineTo(a, b); for (const [x, y] of pts.slice(1)) { const n = Math.ceil(Math.hypot(x - a, y - b) / 0.22); for (let i = 1; i <= n; i++) s.lineTo(a + (x - a) * i / n, b + (y - b) * i / n); a = x; b = y; } }

let alloyGeo;
export function wheel(r = 0.31, w = 0.21) {
  const g = new THREE.Group(), tyre = new THREE.LatheGeometry([[0.64, -0.5], [0.9, -0.5], [0.985, -0.4], [1, -0.28], [1, 0.28], [0.985, 0.4], [0.9, 0.5], [0.64, 0.5]].map(([a, b]) => new THREE.Vector2(a * r, b * w)), 28).rotateZ(Math.PI / 2);
  g.add(new THREE.Mesh(tyre, mat('#17171a', { roughness: 0.92 })), new THREE.Mesh(new THREE.CylinderGeometry(r * 0.66, r * 0.66, w * 0.7, 24, 1, true).rotateZ(Math.PI / 2), mat('#5b5e63', { metalness: 0.8, roughness: 0.4, side: 2 })), new THREE.Mesh(new THREE.CylinderGeometry(r * 0.44, r * 0.44, 0.03, 20).rotateZ(Math.PI / 2), mat('#77706a', { metalness: 0.9, roughness: 0.35 })));
  if (!alloyGeo) {
    const s = new THREE.Shape(); s.absarc(0, 0, 0.66, 0, 7); for (let i = 0; i < 5; i++) { const a = i * Math.PI * 0.4 + 0.63, h = new THREE.Path(); h.absarc(0, 0, 0.56, a - 0.43, a + 0.43); h.absarc(0, 0, 0.21, a + 0.24, a - 0.24, true); h.closePath(); s.holes.push(h); }
    alloyGeo = new THREE.ExtrudeGeometry(s, { depth: 0.06, bevelEnabled: true, bevelSize: 0.02, bevelThickness: 0.03, bevelSegments: 2, curveSegments: 10 }).rotateY(Math.PI / 2);
  }
  for (const e of [1, -1]) { const a = new THREE.Mesh(alloyGeo.clone().scale(r * e, r, r * e), chrome()); a.position.x = e * w * 0.34; g.add(a); }
  g.children[0].castShadow = true; return bake(g);
}

const KINDS = {
  hatch: { belt: 0.92, sill: 0.24, bonnet: 0.98, tail: 0.08, rake: 0.78, back: 0.34, wheel: 0.31, tuck: 0.17, doors: 1 },
  suv: { belt: 1.08, sill: 0.34, bonnet: 1.12, tail: 0.05, rake: 0.72, back: 0.24, wheel: 0.37, tuck: 0.13, doors: 2, rails: true },
  van: { belt: 1.12, sill: 0.3, bonnet: 0.62, tail: 0.04, rake: 0.5, back: 0.1, wheel: 0.34, tuck: 0.08, doors: 1, cargo: true },
};
const cache = new Map();
export function vehicle(kind, color, { w, l, h, axleFront = l * 0.31, axleRear = l * 0.31 }, unique = false) {
  const id = [kind, color, w, l, h].join();
  let body = unique ? null : cache.get(id);
  const K = KINDS[kind], r = K.wheel;
  if (!body) { body = build(K, color, w, l, h, axleFront, axleRear); if (!unique) { body = bake(body); cache.set(id, body); } }
  const g = new THREE.Group(); g.add(unique ? bake(body, m => m.userData.skin) : body.clone()); g.userData.front = []; g.userData.wheels = [];
  const template = cache.get('w' + r) ?? wheel(r); cache.set('w' + r, template);
  for (const s of [-1, 1]) for (const front of [true, false]) { const hub = new THREE.Group(), spin = template.clone(); hub.add(spin); hub.position.set(s * (w / 2 - 0.13), r, front ? -axleFront : axleRear); g.add(hub); g.userData.wheels.push(spin); if (front) g.userData.front.push(hub); }
  return g;
}

function build(K, color, w, l, h, af, ar) {
  const g = new THREE.Group(), f = l / 2, { belt, sill, wheel: r } = K, arch = r + 0.07, cowl = f - K.bonnet, half = w / 2;
  // Plan view: rounded nose and tail. Section: the flank leans in above the shoulder.
  const plan = z => 1 - 0.13 * Math.pow(Math.min(1, Math.abs(z) / f), 7), lean = y => y > belt - 0.16 ? 1 - (y - belt + 0.16) * 0.12 : 1 - Math.max(0, 0.42 - y) * 0.14;
  const skin = (x, y, z) => [x * plan(z) * lean(y), y, z];
  const s = new THREE.Shape(); s.moveTo(-f + 0.1, sill);
  line(s, [[-f + 0.1, sill], [-ar - arch, sill]]); s.absarc(-ar, r, arch, Math.PI + Math.asin((r - sill) / arch), -Math.asin((r - sill) / arch), true);
  line(s, [[-ar + arch, sill], [af - arch, sill]]); s.absarc(af, r, arch, Math.PI + Math.asin((r - sill) / arch), -Math.asin((r - sill) / arch), true);
  const nose = belt * 0.74;
  line(s, [[af + arch, sill], [f - 0.12, sill], [f - 0.02, sill + 0.13], [f, sill + 0.3], [f - 0.05, nose], [f - 0.17, nose + 0.09], [(f + cowl) / 2, belt - 0.05], [cowl, belt + 0.02], [-f + K.back, belt + 0.02], [-f + 0.07, belt - 0.06], [-f + 0.01, belt * 0.62], [-f, sill + 0.18], [-f + 0.1, sill]]);
  const lower = shell(s, w, paint(color), skin); lower.userData.skin = true; g.add(lower);
  g.add(box(w - 0.5, belt - sill - 0.14, l - 1.5, trim(), 0, (belt + sill) / 2 - 0.04, 0));

  // Greenhouse: a painted frame with real window openings, glass set just inside it.
  const top = h - 0.02, wb = -f + K.back + 0.02, wf = cowl + 0.03, rb = wb + (K.cargo ? 0.06 : 0.2 + (h - belt) * 0.25), rf = wf - K.rake * (h - belt) / 0.6;
  const up = (x, y, z) => [x * plan(z) * lean(belt) * (1 - K.tuck * Math.max(0, y - belt) / (h - belt)), y, z];
  const hull = new THREE.Shape(); hull.moveTo(wb, belt - 0.04); line(hull, [[wb, belt - 0.04], [rb, top - 0.07], [rb + 0.12, top - 0.015], [(rb + rf) / 2, top], [rf - 0.1, top - 0.015], [rf + 0.04, top - 0.07], [wf, belt - 0.04], [wb, belt - 0.04]]);
  const slope = (y, a, b) => a + (b - a) * (y - belt) / (top - 0.07 - belt), lo = belt + 0.05, hi = top - 0.13, front = y => slope(y, wf, rf) - 0.13, rear = y => slope(y, wb, rb) + 0.14;
  const posts = K.cargo ? [[front(lo) - 0.95, front(hi) - 0.72]] : K.doors === 2 ? [[(wf + wb) / 2 + 0.15, (wf + wb) / 2 + 0.1], [wb + 0.75, wb + 0.8]] : [[(wf + wb) / 2 + 0.02, (wf + wb) / 2 - 0.03]];
  const edges = [[front(lo), front(hi)], ...posts, ...(K.cargo ? [] : [[rear(lo), rear(hi)]])];
  for (let i = 0; i < edges.length - 1; i++) { const a = edges[i], b = edges[i + 1], gap = i ? 0.05 : 0, q = new THREE.Path(), e = i < edges.length - 2 || K.cargo ? 0.05 : 0; q.moveTo(a[0] - gap, lo); q.lineTo(a[1] - gap, hi); q.lineTo(b[1] + e, hi); q.lineTo(b[0] + e, lo); q.closePath(); hull.holes.push(q); }
  const frame = shell(hull, w - 0.1, paint(color), up, 0.03); frame.userData.skin = true; g.add(frame);
  const inner = new THREE.Shape(); inner.moveTo(wb + 0.05, belt - 0.02); line(inner, [[wb + 0.05, belt - 0.02], [rb + 0.06, top - 0.09], [rf - 0.02, top - 0.09], [wf - 0.05, belt - 0.02], [wb + 0.05, belt - 0.02]]);
  g.add(shell(inner, w - 0.15, glass(), up, 0.01));
  // Windscreen and rear screen lie on the slopes.
  const screen = (z0, z1, sgn, inset) => { const y0 = belt + 0.05, y1 = top - 0.1, a0 = up(half - inset, y0, z0)[0], a1 = up(half - inset, y1, z1)[0], q = new THREE.BufferGeometry(), o = 0.012 * sgn, P = [[-a0, y0, -z0 - o], [a0, y0, -z0 - o], [a1, y1, -z1 - o], [-a1, y1, -z1 - o]]; q.setAttribute('position', new THREE.Float32BufferAttribute((sgn > 0 ? [2, 1, 0, 3, 2, 0] : [0, 1, 2, 0, 2, 3]).flatMap(i => P[i]), 3)); q.setAttribute('uv', new THREE.Float32BufferAttribute(new Float32Array(12), 2)); q.computeVertexNormals(); g.add(new THREE.Mesh(q, glass())); };
  screen(slope(belt + 0.05, wf, rf), slope(top - 0.1, wf, rf), 1, 0.12); if (!K.cargo) screen(slope(belt + 0.05, wb, rb), slope(top - 0.1, wb, rb), -1, 0.14);

  for (const e of [-1, 1]) {
    const x = y => e * (half * lean(y) + 0.002), cuts = K.doors === 2 ? [wf - 0.22, (wf + wb) / 2 + 0.12, wb + 0.72] : [wf - 0.18, (wf + wb) / 2 - 0.02];
    for (const z of cuts) g.add(box(0.012, belt - sill - 0.16, 0.014, trim(), x(0.7), (belt + sill) / 2 + 0.05, -z));
    g.add(box(0.012, 0.014, cuts[0] - cuts.at(-1), trim(), x(0.5), sill + 0.13, -(cuts[0] + cuts.at(-1)) / 2));
    for (const z of cuts.slice(1)) g.add(box(0.035, 0.035, 0.17, chrome(), x(belt - 0.13), belt - 0.13, -(z + 0.17)));
    g.add(box(0.02, 0.07, af + ar - 2 * arch - 0.1, trim(), x(0.45), 0.52, -(af - ar) / 2), box(0.05, 0.09, af + ar - 2 * arch, trim(), e * (half - 0.03), sill + 0.02, -(af - ar) / 2));
    const lip = new THREE.TorusGeometry(arch + 0.005, 0.022, 6, 22, Math.PI * 1.04).rotateY(Math.PI / 2); for (const z of [af, -ar]) { const t = new THREE.Mesh(lip, K.rails ? trim() : paint(color)); t.position.set(e * (half - 0.012), r, -z); t.rotation.x = 0.06; g.add(t); }
    // Lamps: a dark housing, a reflector and a lit core.
    const fx = e * (half * plan(f - 0.1) - 0.25), ly = nose - 0.06;
    g.add(box(0.4, 0.17, 0.1, trim(), fx, ly, -f + 0.05), box(0.36, 0.13, 0.03, mat('#dfe6ea', { roughness: 0.05, metalness: 0.7 }), fx, ly, -f - 0.003), box(0.14, 0.09, 0.02, glow('#fff3d2', 1.4), fx - e * 0.06, ly, -f - 0.02), box(0.08, 0.1, 0.02, glow('#ff9a2e', 0.5), fx + e * 0.13, ly, -f - 0.018));
    g.add(box(0.17, 0.09, 0.03, glow('#fff3d2', 0.5), e * (half - 0.36), sill + 0.14, -f + 0.03));
    const tall = K.cargo || K.rails, ty = tall ? belt - 0.2 : belt - 0.24; g.add(box(tall ? 0.15 : 0.32, tall ? 0.36 : 0.18, 0.05, trim(), e * (half * plan(f - 0.1) - (tall ? 0.12 : 0.21)), ty, f - 0.03), box(tall ? 0.11 : 0.28, tall ? 0.2 : 0.09, 0.03, glow('#e0261c', 0.9), e * (half * plan(f - 0.1) - (tall ? 0.12 : 0.21)), ty + 0.04, f + 0.0));
    const mx = e * (half + 0.07), mz = -(wf - 0.36); g.add(box(0.14, 0.03, 0.05, trim(), e * (half - 0.0), belt + 0.06, mz), box(0.1, 0.15, 0.2, paint(color), mx, belt + 0.13, mz), box(0.08, 0.12, 0.01, chrome(), mx, belt + 0.13, mz + 0.103));
    if (K.rails) g.add(box(0.035, 0.035, rf - rb - 0.2, chrome(), e * (half * 0.78), top + 0.055, -(rf + rb) / 2), box(0.035, 0.06, 0.05, trim(), e * (half * 0.78), top + 0.02, -rf + 0.25), box(0.035, 0.06, 0.05, trim(), e * (half * 0.78), top + 0.02, -rb - 0.25));
  }
  const gw = w * 0.46; for (let i = 0; i < 4; i++) g.add(box(gw, 0.018, 0.03, i ? trim() : chrome(), 0, nose - 0.02 - i * 0.045, -f - 0.004)); g.add(box(gw, 0.19, 0.02, mat('#0b0c0d'), 0, nose - 0.09, -f + 0.005), box(w * 0.62, 0.13, 0.05, trim(), 0, sill + 0.13, -f + 0.018), box(w * 0.74, 0.16, 0.05, trim(), 0, sill + 0.12, f - 0.03));
  const plate = mat('#f6f4ea', { roughness: 0.5 }); g.add(box(0.5, 0.12, 0.02, plate, 0, sill + 0.24, -f - 0.015), box(0.5, 0.12, 0.02, plate, 0, belt * 0.62, f + 0.012));
  const pipe = new THREE.Mesh(new THREE.CylinderGeometry(0.032, 0.032, 0.16, 12).rotateX(Math.PI / 2), chrome()); pipe.position.set(half * 0.55, sill - 0.01, f - 0.04); g.add(pipe);
  for (const e of [-1, 1]) { const wp = box(0.5, 0.012, 0.018, trim(), e * 0.3 - 0.08, belt + 0.085, -slope(belt + 0.085, wf, rf) - 0.018); wp.rotation.z = 0.06; g.add(wp); }
  const mast = new THREE.Mesh(new THREE.CylinderGeometry(0.005, 0.009, 0.38, 6), trim()); mast.position.set(0, top + 0.16, -rb - 0.2); mast.rotation.x = 0.5; g.add(mast);
  if (K.cargo) g.add(box(0.012, h - sill - 0.35, 0.014, trim(), 0, (h + sill) / 2, f - 0.012), box(0.04, 0.16, 0.03, chrome(), 0.1, belt - 0.1, f));
  return g;
}

// Push the skin in around a point (in the mesh's own space). Dents stay until the next street.
export function dent(mesh, at, dir, depth, radius) {
  const p = mesh.geometry.attributes.position; let hit = false;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), y = p.getY(i), z = p.getZ(i), d = Math.hypot(x - at[0], (y - at[1]) * 0.8, z - at[2]); if (d > radius) continue; hit = true;
    const k = (1 - (d / radius) ** 2) ** 2 * depth * (0.72 + 0.4 * Math.sin(x * 23 + y * 31) * Math.sin(z * 27)); p.setXYZ(i, x + dir[0] * k, y - k * 0.12, z + dir[2] * k);
  }
  if (hit) { p.needsUpdate = true; mesh.geometry.setAttribute('normal', crease(mesh.geometry, 28).attributes.normal); mesh.geometry.computeBoundingSphere(); }
}
