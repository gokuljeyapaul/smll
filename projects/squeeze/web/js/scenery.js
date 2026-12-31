// Builds what you see of the town and the mountain from the plain layouts in world.js.
import * as THREE from '../vendor/three.module.min.js';
import { mat, canvasTexture } from './kit.js';
import { HALF, WALK } from './world.js';
import { scatter, patches, at } from './assets.js';
import { RAD } from './core.js';
import { rng } from './fracture.js';

// Ground-plane meshes with their texture laid out in metres.
const flat = (shape, y) => { const g = new THREE.ShapeGeometry(shape, 6).rotateX(Math.PI / 2); const i = g.index.array; for (let k = 0; k < i.length; k += 3) [i[k], i[k + 1]] = [i[k + 1], i[k]]; g.translate(0, y, 0); metres(g); g.computeVertexNormals(); return g; };
export function metres(g, size = 1) { const p = g.attributes.position, uv = new Float32Array(p.count * 2); for (let i = 0; i < p.count; i++) { uv[i * 2] = p.getX(i) / size; uv[i * 2 + 1] = p.getZ(i) / size; } g.setAttribute('uv', new THREE.BufferAttribute(uv, 2)); return g; }
export function join(list) { const o = new THREE.BufferGeometry(); for (const [k, n] of [['position', 3], ['normal', 3], ['uv', 2]]) { const parts = list.map(g => (g.index ? g.toNonIndexed() : g).attributes[k].array), a = new Float32Array(parts.reduce((s, x) => s + x.length, 0)); let i = 0; for (const x of parts) { a.set(x, i); i += x.length; } o.setAttribute(k, new THREE.BufferAttribute(a, n)); } return o; }
const rounded = (l, t, r, b, k) => { const s = new THREE.Shape(); s.moveTo(l + k, t); s.lineTo(r - k, t); s.quadraticCurveTo(r, t, r, t + k); s.lineTo(r, b - k); s.quadraticCurveTo(r, b, r - k, b); s.lineTo(l + k, b); s.quadraticCurveTo(l, b, l, b - k); s.lineTo(l, t + k); s.quadraticCurveTo(l, t, l + k, t); return s; };
const quad = (x, z, w, l, r = 0, y = 0.012) => new THREE.PlaneGeometry(w, l).rotateX(-Math.PI / 2).rotateY(r).translate(x, y, z);

export const scaled = (maps, size) => { const o = {}; for (const k in maps) { o[k] = maps[k].clone(); o[k].repeat.set(1 / size, 1 / size); o[k].needsUpdate = true; } return o; };
const add = (scene, g, m, cast = false) => { const o = new THREE.Mesh(g, m); o.receiveShadow = true; o.castShadow = cast; scene.add(o); return o; };
const paint = () => new THREE.MeshStandardMaterial({ color: '#e6e3d8', roughness: 0.75, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });

export function drawTown(scene, w, art, wet, night) {
  const { models: M, surfaces: S } = art, { cx, cz, ex, ez } = w.ring, corners = [];
  add(scene, metres(new THREE.PlaneGeometry(ex + 1, ez + 1).rotateX(-Math.PI / 2).translate(cx, 0, cz)), wet.material({ ...scaled(S.road, 5), color: '#8b8c90', roughness: 0.95, normalScale: new THREE.Vector2(0.7, 0.7) }));
  add(scene, metres(new THREE.PlaneGeometry(1400, 1400).rotateX(-Math.PI / 2).translate(cx, -0.08, cz)), new THREE.MeshStandardMaterial({ ...scaled(S.grass, 7), color: '#a9b27f', roughness: 1 }));
  // Pavements with a stone kerb and rounded corners.
  const tops = [], kerbs = [], grass = [], lines = [];
  for (const a of w.walks) { corners.push([a.l, a.t], [a.r, a.t], [a.l, a.b], [a.r, a.b]); tops.push(flat(rounded(a.l + 0.18, a.t + 0.18, a.r - 0.18, a.b - 0.18, 2.6), 0.13)); const outer = rounded(a.l, a.t, a.r, a.b, 2.8), g = new THREE.ExtrudeGeometry(outer, { depth: 0.124, bevelEnabled: false, curveSegments: 6 }).rotateX(Math.PI / 2).translate(0, 0.124, 0); g.computeVertexNormals(); kerbs.push(metres(g)); }
  // The outer pavement runs along the town wall.
  const { cx: X, cz: Z } = w.ring, hx = ex / 2, hz = ez / 2; for (const [x, z, a, b] of [[X, Z - hz + WALK / 2, ex, WALK], [X, Z + hz - WALK / 2, ex, WALK], [X - hx + WALK / 2, Z, WALK, ez - WALK * 2], [X + hx - WALK / 2, Z, WALK, ez - WALK * 2]]) { tops.push(metres(new THREE.PlaneGeometry(a, b).rotateX(-Math.PI / 2).translate(x, 0.13, z))); kerbs.push(metres(new THREE.BoxGeometry(a + 0.3, 0.124, b + 0.3).translate(x, 0.062, z))); }
  add(scene, join(tops), new THREE.MeshStandardMaterial({ ...scaled(S.pavement, 3), color: '#c9c5bd', roughness: 1 }));
  add(scene, join(kerbs), new THREE.MeshStandardMaterial({ ...scaled(S.road, 2), color: '#cfcdc6', roughness: 0.9 }));
  for (const g of w.greens) grass.push(metres(new THREE.BoxGeometry(g.w, 0.1, g.l).translate(g.x, 0.12, g.z)));
  if (grass.length) add(scene, join(grass), new THREE.MeshStandardMaterial({ ...scaled(S.grass, 4), color: '#c3cf98', roughness: 1 }));

  // Markings: centre dashes, bay lines, stop lines and zebras, never across a junction.
  const xs = w.roads.filter(r => r.along === 'z').map(r => r.x), zs = w.roads.filter(r => r.along === 'x').map(r => r.z), J = HALF + 3.4;
  const strip = (x, z, along, wide, long) => lines.push(along === 'z' ? quad(x, z, wide, long) : quad(x, z, long, wide));
  const run = (along, fixed, stops) => { for (let i = 0; i < stops.length - 1; i++) { const a = stops[i] + J, b = stops[i + 1] - J, n = Math.floor((b - a) / 5), P = u => along === 'z' ? [fixed, u] : [u, fixed]; for (let k = 0; k <= n; k++) strip(...P(a + (b - a) * (k + 0.5) / (n + 1)), along, 0.13, 2.6);
    for (const s of [-1, 1]) for (let u = a + 4.5; u < b - 4; u += 6.1) { const [x, z] = P(u); lines.push(along === 'z' ? quad(x + s * (HALF - 1), z, 1.9, 0.09) : quad(x, z + s * (HALF - 1), 0.09, 1.9)); }
    for (const [u, s] of [[stops[i] + HALF + 3, -1], [stops[i + 1] - HALF - 3, 1]]) { const [x, z] = P(u), wide = HALF - 1.9, o = s * (wide / 2 + 0.1); lines.push(along === 'z' ? quad(x - o, z, wide, 0.32) : quad(x, z + o, 0.32, wide));
      const zu = u + s * 1.5; for (let k = -4; k <= 4; k++) { const [zx, zz] = P(zu); lines.push(along === 'z' ? quad(zx + k * 1.2, zz, 0.6, 2.1) : quad(zx, zz + k * 1.2, 2.1, 0.6)); } } } };
  for (const x of xs) run('z', x, zs); for (const z of zs) run('x', z, xs);
  add(scene, join(lines), paint());

  // Buildings, trees, lamps.
  const by = new Map(); for (const b of w.buildings) { if (!by.has(b.m)) by.set(b.m, []); by.get(b.m).push(at(b.x, 0.12, b.z, b.r * RAD)); }
  for (const [m, list] of by) scene.add(patches(M['b_' + m], list));
  if (night) for (const [m] of by) for (const p of M['b_' + m].parts) { p.material.emissiveMap = p.material.map; p.material.emissive.set('#ffcf8a'); p.material.emissiveIntensity = 0.1; } else for (const [m] of by) for (const p of M['b_' + m].parts) p.material.emissiveIntensity = 0;
  const r = rng(77), kinds = ['t_birch', 't_ash', 't_beech'], groups = kinds.map(() => []); for (const t of w.trees) groups[Math.floor(r() * 3)].push(at(t.x, 0.1, t.z, r() * 6.3, (t.street ? 0.62 : 0.85) + r() * 0.4)); kinds.forEach((k, i) => scene.add(patches(leafy(M[k]), groups[i])));
  scene.add(patches(M.s_lamp, w.lamps.map(l => at(l.x, 0.12, l.z, (l.r - 90) * RAD)))); const bench = w.things.filter(t => t.t === 'bench'); if (bench.length) scene.add(scatter(M.s_bench, bench.map(b => at(b.x, 0.16, b.z, b.r * RAD))));
  scene.add(patches(M.s_hydrant, w.walks.map(a => at(a.l + 0.9, 0.12, a.t + 9)), 90, { shadow: false }));
  const walls = w.things.filter(t => t.t === 'stone'); add(scene, join(walls.map(t => wallBox(t.w, t.h, t.l).translate(t.x, t.h / 2 + 0.1, t.z))), new THREE.MeshStandardMaterial({ ...scaled(S.stone, 2.4), roughness: 1 }), true);
  hills(scene, cx, cz, S, night);
}
// A wall whose stones keep their size on every face.
function wallBox(w, h, l) { const g = new THREE.BoxGeometry(w, h, l).toNonIndexed(), p = g.attributes.position, n = g.attributes.normal, uv = g.attributes.uv; for (let i = 0; i < p.count; i++) { const a = Math.abs(n.getX(i)) > 0.5 ? p.getZ(i) : p.getX(i), b = Math.abs(n.getY(i)) > 0.5 ? p.getZ(i) : p.getY(i); uv.setXY(i, a, b); } return g; }
// Trees between the camera and the car thin out, so following a tall vehicle never means looking at leaves.
export const NEAR = { value: 0 };
const thin = s => { s.uniforms.uNear = NEAR; s.fragmentShader = s.fragmentShader.replace('#include <common>', '#include <common>\nuniform float uNear;').replace('#include <clipping_planes_fragment>', `#include <clipping_planes_fragment>
  if (vViewPosition.z < uNear && fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) >= smoothstep(uNear * 0.7, uNear, vViewPosition.z)) discard;`); };
function leafy(kit) { for (const p of kit.parts) { p.material.onBeforeCompile = thin; p.material.needsUpdate = true; p.material.side = THREE.DoubleSide; if (p.material.alphaTest || p.material.transparent) { p.material.alphaTest = 0.4; p.material.transparent = false; } } return kit; }
// Far-off ridges, faded by the haze.
function hills(scene, cx, cz, S, night) {
  const N = 120, pos = [], ix = []; for (let k = 0; k < 3; k++) for (let i = 0; i <= N; i++) { const a = i / N * Math.PI * 2, d = 330 + k * 70, h = k === 0 ? -2 : (18 + 26 * k) * (0.55 + 0.45 * Math.sin(a * 5 + k) * Math.sin(a * 11 + 1.3 * k) + 0.18 * Math.sin(a * 29 + k)); pos.push(cx + Math.cos(a) * d, h, cz + Math.sin(a) * d); if (k && i) { const q = k * (N + 1) + i, p = q - N - 1; ix.push(p - 1, q - 1, p, p, q - 1, q); } }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(ix); g.computeVertexNormals(); const o = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ color: night ? '#1a2333' : '#6f8069', roughness: 1, side: 2 })); scene.add(o);
}

export function drawPass(scene, w, art, wet) {
  const { models: M, surfaces: S } = art, xs = w.road.map(p => p.x), zs = w.road.map(p => p.z), pad = 150, x0 = Math.min(...xs) - pad, x1 = Math.max(...xs) + pad, z0 = Math.min(...zs) - pad, z1 = Math.max(...zs) + pad, D = 5, nx = Math.ceil((x1 - x0) / D), nz = Math.ceil((z1 - z0) / D);
  const pos = new Float32Array((nx + 1) * (nz + 1) * 3), ix = []; for (let j = 0, k = 0; j <= nz; j++) for (let i = 0; i <= nx; i++, k += 3) { const x = x0 + i * D, z = z0 + j * D; pos[k] = x; pos[k + 1] = w.ground(x, z); pos[k + 2] = z; if (i && j) { const q = j * (nx + 1) + i, p = q - nx - 1; ix.push(p - 1, q - 1, p, p, q - 1, q); } }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setIndex(ix); metres(g); g.computeVertexNormals();
  const land = new THREE.MeshStandardMaterial({ ...scaled(S.hill, 14), roughness: 1, color: '#b9c08e' }), rock = S.rock.map; land.onBeforeCompile = s => { s.uniforms.uRock = { value: rock }; s.vertexShader = s.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vAt,vUp;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvAt=position; vUp=normal;');
    s.fragmentShader = s.fragmentShader.replace('#include <common>', '#include <common>\nvarying vec3 vAt,vUp; uniform sampler2D uRock;').replace('#include <map_fragment>', `#include <map_fragment>
      vec3 up=normalize(vUp); vec3 side=mix(texture2D(uRock,vAt.xy*.11).rgb,texture2D(uRock,vAt.zy*.11).rgb,smoothstep(.35,.65,abs(up.x)/(abs(up.x)+abs(up.z)+1e-4))); float bare=smoothstep(.9,.76,up.y+.05*(texture2D(uRock,vAt.xz*.03).g-.4)); diffuseColor.rgb=mix(diffuseColor.rgb*(.8+.5*texture2D(uRock,vAt.xz*.012).g),side*vec3(.92,.95,1.),bare);`); }; add(scene, g, land);

  // The road follows its middle line; verges tuck its edge into the hillside.
  const ribbon = (a, b, ya, yb, scale = 1, from = 0, to = w.road.length) => { const p = [], u = [], q = []; for (let i = from; i < to; i++) { const r = w.road[i], s = typeof a === 'function' ? a(r) : a, t = typeof b === 'function' ? b(r) : b; p.push(r.x + r.nx * s, r.y + ya, r.z + r.nz * s, r.x + r.nx * t, r.y + yb, r.z + r.nz * t); u.push(s / scale, r.d / scale, t / scale, r.d / scale); const n = (i - from) * 2; if (i > from) q.push(n - 2, n - 1, n, n, n - 1, n + 1); } const o = new THREE.BufferGeometry(); o.setAttribute('position', new THREE.Float32BufferAttribute(p, 3)); o.setAttribute('uv', new THREE.Float32BufferAttribute(u, 2)); o.setIndex(q.length && facing(p) ? q : q.reverse()); o.computeVertexNormals(); return o; };
  const facing = p => { const a = [p[3] - p[0], p[5] - p[2]], b = [p[6] - p[0], p[8] - p[2]]; return a[1] * b[0] - a[0] * b[1] > 0; };
  add(scene, ribbon(r => -r.half, r => r.half, 0, 0), wet.material({ ...scaled(S.road, 5), color: '#8f9093', roughness: 0.95 }));
  const verge = new THREE.MeshStandardMaterial({ ...scaled(S.rock, 3), color: '#b8b2a6', roughness: 1 }); for (const s of [-1, 1]) { add(scene, ribbon(r => s < 0 ? -r.half - 1.6 : r.half, r => s < 0 ? -r.half : r.half + 1.6, s < 0 ? -0.06 : 0.0, s < 0 ? 0.0 : -0.06), verge); add(scene, ribbon(r => s < 0 ? -r.half - 5.5 : r.half + 1.6, r => s < 0 ? -r.half - 1.6 : r.half + 5.5, s < 0 ? -1.7 : -0.06, s < 0 ? -0.06 : -1.7), verge); }
  const white = paint(); for (const s of [-1, 1]) add(scene, ribbon(r => s * (r.half - 0.38) - 0.07, r => s * (r.half - 0.38) + 0.07, 0.015, 0.015), white); for (let i = 2; i < w.road.length - 3; i += 5) add(scene, ribbon(-0.07, 0.07, 0.015, 0.015, 1, i, i + 2 + 1), white);

  const rails = [], posts = [], stones = []; for (const t of w.things) { if (t.t === 'rail') { const beam = railBeam(t.l + 0.1).rotateY(t.r * RAD).translate(t.x, t.y + 0.55, t.z); rails.push(beam); posts.push(new THREE.BoxGeometry(0.1, 0.9, 0.12).rotateY(t.r * RAD).translate(t.x, t.y + 0.35, t.z)); } if (t.t === 'stone') stones.push(wallBox(t.w, t.h + 0.7, t.l + 0.15).rotateY(t.r * RAD).translate(t.x, t.y + t.h / 2 - 0.35, t.z)); }
  add(scene, join(rails), new THREE.MeshStandardMaterial({ color: '#b9bfc4', metalness: 0.75, roughness: 0.42, side: 2 }), true); add(scene, join(posts), mat('#7d8387', { metalness: 0.6, roughness: 0.6 }), true); add(scene, join(stones), new THREE.MeshStandardMaterial({ ...scaled(S.stone, 2.4), roughness: 1 }), true);
  // Pines in patches, so whole patches out of view cost nothing.
  const cells = new Map(), r = rng(5); for (const t of w.trees) { const k = `${Math.floor(t.x / 90)},${Math.floor(t.z / 90)}`; if (!cells.has(k)) cells.set(k, []); cells.get(k).push(at(t.x, t.y - 0.3, t.z, r() * 6.3, 0.7 + r() * 0.7)); } const pine = leafy(M.t_pine); for (const list of cells.values()) scene.add(scatter(pine, list));
}
// The two-wave steel profile of a real crash barrier.
function railBeam(l) { const s = [[0, -0.16], [0.05, -0.12], [0.05, -0.05], [0, 0], [0.05, 0.05], [0.05, 0.12], [0, 0.16]], p = [], ix = [], uv = []; s.forEach(([x, y], i) => { p.push(x, y, -l / 2, x, y, l / 2); uv.push(0, 0, 0, 0); if (i) { const n = i * 2; ix.push(n - 2, n - 1, n, n, n - 1, n + 1); } }); const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(p, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setIndex(ix); g.computeVertexNormals(); return g; }

// The small hand-made streets get the same real buildings, sized to their plots.
export function drawPlots(scene, things, art, night) {
  const S = art.surfaces, names = Object.keys(SIZE).filter(m => art.models['b_' + m]); const by = new Map(), walls = [];
  things.forEach((t, i) => { if (t.t === 'wall' && t.h <= 2) walls.push(t); if (t.t !== 'building') return; const h = t.h ?? 9, turned = t.l > t.w * 1.25, w = turned ? t.l : t.w, l = turned ? t.w : t.l;
    const fit = names.map(m => { const [a, b, c] = SIZE[m], k = [w / a, h / c, l / b]; return { m, k, bad: Math.log(Math.max(...k) / Math.min(...k)) + Math.abs(Math.log(k[1])) * 0.6 + ((i * 7 + m.length) % 5) * 0.05 }; }).sort((a, b) => a.bad - b.bad)[0]; if (!by.has(fit.m)) by.set(fit.m, []); by.get(fit.m).push(at(t.x, 0, t.z, (t.r ?? 0) * RAD + (turned ? Math.PI / 2 : t.z < 0 ? 0 : Math.PI), fit.k)); });
  for (const [m, list] of by) { scene.add(scatter(art.models['b_' + m], list)); for (const p of art.models['b_' + m].parts) { p.material.emissiveMap = p.material.map; p.material.emissive.set('#ffcf8a'); p.material.emissiveIntensity = night ? 0.1 : 0; } }
  if (walls.length) add(scene, join(walls.map(t => wallBox(t.w, t.h, t.l).rotateY((t.r ?? 0) * RAD).translate(t.x, t.h / 2, t.z))), new THREE.MeshStandardMaterial({ ...scaled(S.stone, 2.4), roughness: 1 }), true);
}
const SIZE = { brick: [15.1, 15.3, 15], villa: [9.2, 9.6, 9], corner: [12.7, 8.6, 9.5], loft: [14.6, 14.9, 17], old: [8.9, 7.5, 12] };
