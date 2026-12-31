// The two places every shift happens in: a town of blocks, and a road over the mountain.
// Pure layout: positions, footprints, lanes and heights. Nothing here draws, so tests can drive it.
import { RAD, VEHICLES } from './core.js';
import { PROPS, ZONES } from './level.js';
import { fillet, survey, along, project, Traffic } from './lanes.js';
import { rng } from './fracture.js';

export const HALF = 6, LANE = 1.9, WALK = 3;           // road half width, lane middle, pavement
export const BUILDINGS = {                                // footprint and height of each 3D model
  brick: [15.1, 15.3, 15], villa: [9.2, 9.6, 9], corner: [12.7, 8.6, 9.5], loft: [14.6, 14.9, 17], old: [8.9, 7.5, 12], office: [29.6, 29.1, 22], glass: [24.1, 24.2, 24], block: [51.6, 26.3, 20],
  tower: [28.5, 29.6, 44], slab: [27.2, 25.6, 30], shed: [22.2, 30.6, 9], plant: [7.5, 12, 10],
};
// What drives around: model, footprint and wheelbase.
export const CARS = { sedan: [1.76, 4.79, 2.6], hatch: [1.66, 4.02, 2.42], modern: [1.78, 4.2, 2.6], classic: [1.62, 3.75, 2.48], taxi: [1.88, 5.38, 3.04], safari: [1.94, 4.6, 2.95], pickup: [1.5, 3.4, 2], bus: [2.52, 10.8, 5.34], ambulance: [2.28, 6.6, 4], tractor: [2.5, 6.35, 3.47], trailer: [2.5, 12.7, 7] };
const USUAL = ['sedan', 'hatch', 'modern', 'classic', 'hatch', 'modern', 'sedan', 'safari', 'pickup', 'taxi'];
const PAINT = ['#b9bdc0', '#2b3036', '#8a1f1b', '#26456b', '#e4e2dc', '#5a6a58', '#7b6a4e', '#38424c', '#a33d22', '#d9d6cc'];

const rect = (x, z, w, l, r = 0) => [x, z, w / 2, l / 2, r * RAD, 1];
class Build {
  constructor(seed) { this.r = rng(seed); this.things = []; this.obstacles = []; this.zones = []; this.traffic = new Traffic(); this.moving = []; this.trees = []; this.lamps = []; this.buildings = []; this.roads = []; this.walks = []; this.stops = []; this.greens = []; }
  pick(a) { return a[Math.floor(this.r() * a.length)]; }
  put(t, x, z, w, l, r = 0, o = {}) { this.things.push({ t, x, z, r, w, l, ...o }); this.obstacles.push(rect(x, z, w, l, r)); }
  car(model, x, z, r, c) { const [w, l] = CARS[model]; this.put('car', x, z, w, l, r, { model, c }); }
  cruise(lane, model, at, speed, c, tow) {
    const n = this.traffic.add(lane, { speed, at, wheelbase: CARS[model][2] }); this.moving.push({ t: 'car', model, c });
    if (tow) { this.traffic.add(lane, { speed, at: at - tow[1], wheelbase: CARS[tow[0]][2], tow: n, towGap: tow[1] }); this.moving.push({ t: 'car', model: tow[0], c }); }
  }
  finish(extra) {
    const first = this.obstacles.length;
    for (const [i, m] of this.moving.entries()) { const { lane, row } = this.traffic.list[i], p = along(lane, row(0)[5]), [w, l] = m.t === 'cow' ? PROPS.cow : CARS[m.model]; this.things.push({ ...m, mover: true, x: p.x, z: p.z, r: p.h / RAD, w, l }); this.obstacles.push([p.x, p.z, w / 2, l / 2, p.h, 1]); }
    return { things: this.things, obstacles: this.obstacles, zones: this.zones, movers: this.traffic.movers(first), lanes: this.traffic.lanes, trees: this.trees, lamps: this.lamps, buildings: this.buildings, roads: this.roads, walks: this.walks, greens: this.greens, stops: this.stops, ...extra };
  }
}

/* ---------- Town ---------- */
const XS = [0, 66, 140, 204, 282], ZS = [0, 74, 140, 216];
const KINDS = ['row', 'office', 'park', 'row', 'tower', 'row', 'yard', 'office', 'row', 'park', 'row', 'tower'];

export function town({ seed = 1, busy = 1, works = 0, cows = false, big = false } = {}) {
  const b = new Build(seed * 7919 + 5), W = XS.length, D = ZS.length, x0 = XS[0], x1 = XS.at(-1), z0 = ZS[0], z1 = ZS.at(-1);
  for (const x of XS) b.roads.push({ x, z: (z0 + z1) / 2, w: HALF * 2, l: z1 - z0 + HALF * 2, along: 'z' });
  for (const z of ZS) b.roads.push({ x: (x0 + x1) / 2, z, w: x1 - x0 + HALF * 2, l: HALF * 2, along: 'x' });

  const blocks = [];
  for (let j = 0; j < D - 1; j++) for (let i = 0; i < W - 1; i++) {
    const a = { i, j, n: blocks.length, kind: KINDS[blocks.length], l: XS[i] + HALF, r: XS[i + 1] - HALF, t: ZS[j] + HALF, b: ZS[j + 1] - HALF }; a.x = (a.l + a.r) / 2; a.z = (a.t + a.b) / 2; blocks.push(a);
    b.walks.push(a); b.zones.push([a.x, a.z, (a.r - a.l) / 2, (a.b - a.t) / 2, 0, ZONES.walk]);
    // Four places to pull in, one on each side, always on the right-hand side of the road.
    const sides = { n: [a.x, a.t - 1.3, -90], s: [a.x, a.b + 1.3, 90], w: [a.l - 1.3, a.z, 0], e: [a.r + 1.3, a.z, 180] };
    for (const [side, [x, z, r]] of Object.entries(sides)) b.stops.push({ id: `${a.n}${side}`, block: a.n, side, x, z, r, kind: a.kind });
    fill(b, a);
  }
  // Parked cars along the kerbs, leaving corners and pull-ins clear.
  for (const a of blocks) for (const [side, len] of [['n', a.r - a.l], ['s', a.r - a.l], ['w', a.b - a.t], ['e', a.b - a.t]]) for (let u = -len / 2 + (big ? 17 : 11); u < len / 2 - (big ? 17 : 11); u += 6.1) {
    if (Math.abs(u) < (big ? 19 : 14) || b.r() > 0.46) continue;
    const m = b.pick(['sedan', 'hatch', 'modern', 'classic', 'pickup', 'safari']), jig = (b.r() - 0.5) * 3, c = b.pick(PAINT), off = 0.98;
    if (side === 'n') b.car(m, a.x + u, a.t - off, -90 + jig, c); if (side === 's') b.car(m, a.x + u, a.b + off, 90 + jig, c); if (side === 'w') b.car(m, a.l - off, a.z + u, jig, c); if (side === 'e') b.car(m, a.r + off, a.z + u, 180 + jig, c);
  }
  // The edge of town: a wall you can hit, with trees behind it.
  const pad = HALF + WALK, ex = x1 - x0 + pad * 2, ez = z1 - z0 + pad * 2, cx = (x0 + x1) / 2, cz = (z0 + z1) / 2;
  for (const s of [-1, 1]) { b.put('stone', cx, cz + s * (ez / 2 + 0.3), ex + 1.2, 0.6, 0, { h: 1.1 }); b.put('stone', cx + s * (ex / 2 + 0.3), cz, 0.6, ez, 0, { h: 1.1 }); }
  b.ring = { cx, cz, ex, ez };
  for (let k = 0; k < 150; k++) { const s = Math.floor(b.r() * 4), u = b.r() - 0.5, o = 5 + b.r() * 42; b.trees.push(s < 2 ? { x: cx + u * (ex + 90), z: cz + (s ? 1 : -1) * (ez / 2 + o) } : { x: cx + (s === 2 ? 1 : -1) * (ex / 2 + o), z: cz + u * (ez + 90) }); }

  // Roadworks squeeze both lanes between cones, over loose gravel.
  for (let k = 0; k < works; k++) { const x = XS[1 + (Math.floor(b.r() * 3) + k) % 3], j = b.r() < 0.5 ? 0 : 2, z = (ZS[j] + ZS[j + 1]) / 2 + (b.r() < 0.5 ? 18.5 : -18.5);
    for (const s of [-1, 1]) for (let c = 0; c < 4; c++) b.put('cone', x + s * 3.6, z - 2.4 + c * 1.6, 0.36, 0.36); b.zones.push([x, z, 3, 3.6, 0, ZONES.gravel]); }

  // Traffic goes round and round its own block, always turning right, so it never crosses oncoming cars.
  for (const a of blocks) { const p = [[a.l - HALF + LANE, a.b + HALF - LANE], [a.l - HALF + LANE, a.t - HALF + LANE], [a.r + HALF - LANE, a.t - HALF + LANE], [a.r + HALF - LANE, a.b + HALF - LANE]], lane = b.traffic.lane(survey(fillet(p, true, () => 7.5), true, 11.5)), n = Math.round(lane.length / (busy > 1.4 ? 34 : 62) * Math.min(busy, 1.4));
    for (let k = 0; k < n; k++) { const m = k === 1 && a.n % 4 === 2 ? 'bus' : b.pick(USUAL); b.cruise(lane, m, (k + 0.3 + b.r() * 0.3) / n * lane.length, 7.5 + b.r() * 4, b.pick(PAINT)); } }
  const o = HALF - LANE, ring = b.traffic.lane(survey(fillet([[x0 - o + 1.7, z0 - o + 1.7], [x0 - o + 1.7, z1 + o - 1.7], [x1 + o - 1.7, z1 + o - 1.7], [x1 + o - 1.7, z0 - o + 1.7]], true, () => 11), true, 12.5)), n = Math.round(9 * busy);
  for (let k = 0; k < n; k++) b.cruise(ring, b.pick([...USUAL, 'ambulance', 'bus']), (k + b.r() * 0.4) / n * ring.length, 9 + b.r() * 3, b.pick(PAINT));
  if (cows) { const x = (XS[1] + XS[2]) / 2 + 8, z = ZS[1], lane = b.traffic.lane(survey([[x, z - 6.8], [x, z + 6.8], [x + 0.5, z + 6.8], [x + 0.5, z - 6.8]], true, 5, 1)); b.traffic.add(lane, { speed: 0.55, at: 9, wheelbase: 1.1, foot: 1 }); b.moving.push({ t: 'cow' }); }
  return b.finish({ map: 'town', blocks, ring: b.ring, height: null, limit: 50 });
}

function fill(b, a) {
  const L = a.l + WALK, R = a.r - WALK, T = a.t + WALK, B = a.b - WALK, w = R - L, d = B - T;
  const house = (m, x, z, r = 0) => { const [bw, bl, h] = BUILDINGS[m], turned = r % 180 !== 0; b.buildings.push({ m, x, z, r }); b.put('building', x, z, turned ? bl : bw, turned ? bw : bl, 0, { h, m }); };
  const lamp = (x, z, r) => { b.lamps.push({ x, z, r }); b.put('lamp', x, z, 0.3, 0.3); }, tree = (x, z) => { b.trees.push({ x, z, street: true }); b.put('tree', x, z, 0.45, 0.45); };
  for (const s of [-1, 1]) for (const u of [-0.32, 0.32]) { lamp(a.x + u * w, a.z + s * (d / 2 + WALK - 0.7), s < 0 ? 180 : 0); lamp(a.x + s * (w / 2 + WALK - 0.7), a.z + u * d, s < 0 ? -90 : 90); }
  for (const s of [-1, 1]) for (const u of [-0.17, 0.17]) { tree(a.x + u * w * 1.3, a.z + s * (d / 2 + WALK - 1)); tree(a.x + s * (w / 2 + WALK - 1), a.z + u * d * 1.3); }
  if (a.kind === 'row') {
    for (const s of [-1, 1]) { let x = L; const names = ['brick', 'villa', 'old', 'loft', 'corner', 'villa', 'old']; while (x < R - 8.9) { const fit = names.filter(m => BUILDINGS[m][0] <= R - x), m = b.pick(fit), [bw, bl] = BUILDINGS[m]; house(m, x + bw / 2, s < 0 ? T + bl / 2 : B - bl / 2, s < 0 ? 180 : 0); x += bw + (b.r() < 0.3 ? 2.6 : 0.3); } }
    b.greens.push({ x: a.x, z: a.z, w: w - 1, l: Math.max(4, d - 31) }); for (let k = 0; k < 4; k++) b.trees.push({ x: a.x + (b.r() - 0.5) * w * 0.8, z: a.z + (b.r() - 0.5) * Math.max(2, d - 34) });
  } else if (a.kind === 'office' || a.kind === 'tower') {
    const wide = w > 62, m = a.kind === 'tower' ? 'tower' : wide ? 'block' : 'office', [bw, bl] = BUILDINGS[m]; house(m, L + bw / 2 + 1, a.z);
    const left = R - (L + bw + 3); for (const [n, s] of [['glass', 0], ['slab', 0], ['loft', -1], ['loft', 1]]) { const [gw, gl] = BUILDINGS[n]; if (left >= gw && !(n === 'slab' && b.buildings.at(-1).m === 'glass') && !(s && ['glass', 'slab'].includes(b.buildings.at(-1).m))) house(n, R - gw / 2, a.z + s * (d / 2 - gl / 2)); }
    b.greens.push({ x: a.x, z: T + 3.5, w: w - 2, l: 6 }, { x: a.x, z: B - 3.5, w: w - 2, l: 6 });
  } else if (a.kind === 'park') {
    b.greens.push({ x: a.x, z: a.z, w: w, l: d }); for (let k = 0; k < 26; k++) { const x = L + 3 + b.r() * (w - 6), z = T + 3 + b.r() * (d - 6); b.trees.push({ x, z }); b.obstacles.push(rect(x, z, 0.5, 0.5)); b.things.push({ t: 'tree', x, z, r: 0, w: 0.5, l: 0.5 }); }
    for (const s of [-1, 1]) b.things.push({ t: 'bench', x: a.x + s * 8, z: a.z + s * (d / 2 + 0.2), r: s < 0 ? 180 : 0, w: 3.1, l: 0.7 }), b.obstacles.push(rect(a.x + s * 8, a.z + s * (d / 2 + 0.2), 3.1, 0.7));
  } else { house('shed', L + 11.5, a.z, 0); house('plant', R - 5, T + 8); house('plant', R - 5, B - 8); b.greens.push({ x: a.x + 8, z: a.z, w: 14, l: d - 6 }); }
}

// Shortest way through the grid. Turning round in the road is not a way.
export function routeTown(from, stop) {
  const near = (list, v) => list.reduce((b, x, i) => Math.abs(x - v) < Math.abs(list[b] - v) ? i : b, 0), key = n => n.join();
  // Where you are: which road, which way, and so which junction comes next.
  const place = (x, z, h) => { const i = near(XS, x), j = near(ZS, z), onX = Math.abs(ZS[j] - z) <= Math.abs(XS[i] - x), dx = -Math.sin(h), dz = -Math.cos(h);
    if (onX) { const e = Math.abs(dx) < 0.3 ? 1 : Math.sign(dx), next = e > 0 ? XS.findIndex(v => v > x + 3) : XS.findLastIndex(v => v < x - 3); return { d: [e, 0], node: [next < 0 ? (e > 0 ? XS.length - 1 : 0) : next, j] }; }
    const e = Math.abs(dz) < 0.3 ? 1 : Math.sign(dz), next = e > 0 ? ZS.findIndex(v => v > z + 3) : ZS.findLastIndex(v => v < z - 3); return { d: [0, e], node: [i, next < 0 ? (e > 0 ? ZS.length - 1 : 0) : next] }; };
  const a = place(from.x, from.z, from.h), end = place(stop.x, stop.z, stop.r * RAD), last = [end.node[0] - end.d[0], end.node[1] - end.d[1]], lane = (n, d) => [XS[n[0]] - d[1] * LANE, ZS[n[1]] + d[0] * LANE];
  const same = a.d[0] === end.d[0] && a.d[1] === end.d[1] && key(a.node) === key(end.node) && (stop.x - from.x) * a.d[0] + (stop.z - from.z) * a.d[1] > 6;
  const slot = lane(end.node, end.d), goal = end.d[0] ? [stop.x, slot[1]] : [slot[0], stop.z], me = [from.x, from.z]; let nodes = [];
  if (!same) {
    const open = [{ n: a.node, d: a.d, cost: 0, trail: [] }], done = new Set(); let found = null;
    while (open.length && !found) { open.sort((p, q) => p.cost - q.cost); const c = open.shift(), k = key(c.n) + key(c.d); if (done.has(k)) continue; done.add(k);
      if (key(c.n) === key(last) && !(c.d[0] === -end.d[0] && c.d[1] === -end.d[1])) { found = [...c.trail, [c.n, end.d]]; break; }
      for (const d of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { if (d[0] === -c.d[0] && d[1] === -c.d[1]) continue; const n = [c.n[0] + d[0], c.n[1] + d[1]]; if (!(n[0] >= 0 && n[1] >= 0 && n[0] < XS.length && n[1] < ZS.length)) continue;
        const len = Math.abs(XS[n[0]] - XS[c.n[0]]) + Math.abs(ZS[n[1]] - ZS[c.n[1]]); open.push({ n, d, cost: c.cost + len + (d[0] === c.d[0] && d[1] === c.d[1] ? 0 : 14), trail: [...c.trail, [c.n, d]] }); } }
    nodes = found ?? [];
  }
  const pts = [me], turns = []; let d = a.d;
  // Join your lane first, then follow lane middles from junction to junction.
  const own = d[0] ? [me[0] + d[0] * 9, ZS[near(ZS, me[1])] + d[0] * LANE] : [XS[near(XS, me[0])] - d[1] * LANE, me[1] + d[1] * 9]; pts.push(own);
  for (const [n, to] of nodes) { const p = lane(n, d), q = lane(n, to), cross = d[0] * to[1] - d[1] * to[0]; if (!cross) { d = to; continue; } pts.push(d[0] ? [q[0], p[1]] : [p[0], q[1]]); turns.push({ at: pts.length - 1, side: cross > 0 ? 'right' : 'left' }); d = to; }
  // Pull in to the kerb at the end.
  pts.push([goal[0] - d[0] * 15, goal[1] - d[1] * 15], [stop.x - d[0] * 4, stop.z - d[1] * 4], [stop.x + d[0] * 2, stop.z + d[1] * 2]);
  const ok = pts.filter((p, i) => i < 2 || i >= pts.length - 2 || !((p[0] - pts[i - 1][0]) * d[0] + (p[1] - pts[i - 1][1]) * d[1] < 0 && i === pts.length - 3)), lane2 = survey(fillet(ok, false, (i, t) => t > 0 ? 7.5 : 9), false, 12.5, 2);
  return { ...lane2, turns: turns.map(t => ({ side: t.side, d: project(lane2, ...pts[t.at]).d })) };
}

/* ---------- Mountain ---------- */
// Straights and bends from the valley to the top: [metres, degrees (right is +), climb per metre].
const PASS = [[90, 0, 0], [45, 38, 0.03], [80, 0, 0.055], [55, -52, 0.06], [95, 6, 0.07], [56, 172, 0.045], [60, -14, 0.07], [70, 16, 0.075], [56, -174, 0.045], [55, 18, 0.07], [75, -20, 0.075], [56, 176, 0.045], [60, 12, 0.075], [60, -16, 0.075], [56, -172, 0.045], [80, 14, 0.07], [60, -34, 0.06], [70, 30, 0.04], [90, -10, 0.01], [80, 0, 0]];
export const WIDE = 4.7;

export function pass({ seed = 1, busy = 1, cows = false, down = false } = {}) {
  const b = new Build(seed * 104729 + 3), mid = [], bend = []; let x = 0, z = 0, h = 0, y = 0; const DS = 2;
  for (const [len, deg, up] of PASS) { const n = Math.round(len / DS); for (let i = 0; i < n; i++) { mid.push([x, z, y]); const e = Math.abs(deg) > 90 ? 1 : 0; bend.push(e); h -= deg * RAD / n; x -= Math.sin(h) * DS; z -= Math.cos(h) * DS; const last = mid.length * DS; y += up * DS * Math.min(1, last / 60); } }
  mid.push([x, z, y]); bend.push(0);
  // Ease the slope changes, so the road has no kinks.
  for (let k = 0; k < 6; k++) for (let i = 1; i < mid.length - 1; i++) mid[i][2] = (mid[i - 1][2] + mid[i][2] * 2 + mid[i + 1][2]) / 4;
  const soft = bend.map((_, i) => { let s = 0; for (let k = -8; k <= 8; k++) s += bend[Math.max(0, Math.min(bend.length - 1, i + k))]; return s / 17; });
  const road = mid.map(([x, z, y], i) => { const a = mid[Math.max(0, i - 1)], c = mid[Math.min(mid.length - 1, i + 1)], l = Math.hypot(c[0] - a[0], c[1] - a[1]); return { x, z, y, nx: -(c[1] - a[1]) / l, nz: (c[0] - a[0]) / l, half: WIDE + soft[i] * 3.6, d: i * DS }; });
  const centre = { pts: road.map(p => [p.x, p.z, p.d, 20]), length: (road.length - 1) * DS, closed: false }, lanes = [1, -1].map(s => { const p = road.map(q => [q.x + q.nx * s * (2.25 + (q.half - WIDE) * 0.4), q.z + q.nz * s * (2.25 + (q.half - WIDE) * 0.4)]); return b.traffic.lane(survey(s > 0 ? p : p.reverse(), false, 14.5)); });

  // Height anywhere: near the road it is the road, further off the hillside blends between its legs.
  let hint = null;
  const roadAt = (px, pz) => { let p = project(centre, px, pz, hint, 30); if (hint === null || p.off > 14) p = project(centre, px, pz); hint = p.d; const i = Math.min(road.length - 2, Math.floor(p.d / DS)), t = p.d / DS - i; return { ...p, y: road[i].y + (road[i + 1].y - road[i].y) * t, half: road[i].half }; };
  const cells = road.filter((_, i) => i % 3 === 0), wave = (a, c) => Math.sin(a * 0.031 + 1.7) * Math.cos(c * 0.027) + 0.5 * Math.sin(a * 0.071 + c * 0.043) + 0.3 * Math.sin(c * 0.13 - a * 0.05);
  const ground = (px, pz) => { let s = 0, w = 0, best = Infinity; for (const q of cells) { const e = (q.x - px) ** 2 + (q.z - pz) ** 2, k = 1 / (e * e + 1); s += q.y * k; w += k; if (e < best) best = e; } const off = Math.sqrt(best), y = s / w, out = Math.max(0, off - 11); return y - (off < 9 ? 0.5 : 0) + Math.min(out / 22, 1) * wave(px, pz) * 5 + Math.min(out, 170) ** 1.25 * 0.16 * (0.55 + 0.45 * wave(px * 0.4, pz * 0.5)); };

  // Guard rail where the ground falls away, a stone wall where it rises.
  const guard = [];
  for (let i = 0; i < road.length - 2; i += 2) for (const s of [-1, 1]) { const a = road[i], c = road[i + 2], off = q => [q.x + q.nx * s * (q.half + 0.75), q.z + q.nz * s * (q.half + 0.75)], p = off(a), q = off(c), drop = ground(a.x + a.nx * s * 17, a.z + a.nz * s * 17) - a.y, l = Math.hypot(q[0] - p[0], q[1] - p[1]); if (l < 0.3) continue;
    const t = drop < 0.6 ? 'rail' : 'stone', w = t === 'rail' ? 0.3 : 0.55, r = Math.atan2(p[0] - q[0], p[1] - q[1]) / RAD; guard.push({ t, side: s, i }); b.put(t, (p[0] + q[0]) / 2, (p[1] + q[1]) / 2, w, l + 0.25, r, { h: 0.8, y: (a.y + c.y) / 2 }); }
  for (const [q, s] of [[road[0], 1], [road.at(-1), -1]]) b.put('stone', q.x + (s > 0 ? 0 : 0), q.z + s * 1.2, q.half * 2 + 2, 0.6, -Math.atan2(q.nz, q.nx) / RAD, { h: 0.9, y: q.y });
  for (let k = 0, made = 0; k < 2600 && made < 420; k++) { const q = road[Math.floor(b.r() * road.length)], s = b.r() < 0.5 ? -1 : 1, o = 11 + b.r() ** 1.6 * 85, tx = q.x + q.nx * s * o + (b.r() - 0.5) * 8, tz = q.z + q.nz * s * o + (b.r() - 0.5) * 8, p = project(centre, tx, tz); if (p.off < 10.5) continue; b.trees.push({ x: tx, z: tz, y: ground(tx, tz), pine: true }); made++; }

  // Traffic both ways, thickest coming towards you.
  lanes.forEach((lane, k) => { const facing = (k === 0) === down, n = Math.round((facing ? 9 : 4) * busy); for (let i = 0; i < n; i++) { const at = (i + 0.5 + b.r() * 0.2) / n * (lane.length - 60) + 20, m = b.pick([...USUAL, 'bus', 'lorry']); if (!facing && Math.abs(at - 40) < 60) continue; if (m === 'lorry') b.cruise(lane, 'tractor', at, 8.5, '#e0a11c', ['trailer', 6.68]); else b.cruise(lane, m, at, 9.5 + b.r() * 3, b.pick(PAINT)); } });
  if (cows) for (const d of [430, 760]) { const p = along(centre, d), nx = Math.cos(p.h), nz = -Math.sin(p.h), at = o => [p.x + nx * o, p.z + nz * o], lane = b.traffic.lane(survey([at(-3.6), at(3.6), [at(3.6)[0] + nz, at(3.6)[1] - nx], [at(-3.6)[0] + nz, at(-3.6)[1] - nx]], true, 4, 1)); b.traffic.add(lane, { speed: 0.4, at: 3, wheelbase: 1.1, foot: 1 }); b.moving.push({ t: 'cow' }); }
  const lane = lanes[down ? 1 : 0], spot = (id, at) => { const p = along(lane, at); return { id, x: p.x, z: p.z, r: p.h / RAD, at }; };
  b.stops.push(spot('bottom', 26), spot('low', lane.length * 0.3), spot('mid', lane.length * 0.52), spot('high', lane.length * 0.76), spot('top', lane.length - 40));
  return b.finish({ map: 'pass', road, centre, lane, ground, guard, roadAt, height: (px, pz) => roadAt(px, pz).y, limit: 60 });
}

export function routePass(world, from, stop) {
  const { lane } = world, a = project(lane, from.x, from.z).d, z = stop.at + 2, n = Math.max(3, Math.ceil((z - a) / 3)), pts = Array.from({ length: n + 1 }, (_, i) => { const d = a + (z - a) * i / n, p = along(lane, d); return [p.x, p.z]; });
  const s = survey(pts, false, 14.5, 3), turns = []; let dir = 0, start = 0;
  // Call out only the tight ones.
  for (let i = 4; i < s.pts.length - 4; i++) { const p = s.pts[i - 4], q = s.pts[i], r = s.pts[i + 4], c = (q[0] - p[0]) * (r[1] - q[1]) - (q[1] - p[1]) * (r[0] - q[0]), now = Math.abs(c) > 62 ? Math.sign(c) : 0; if (now !== dir) { if (now) turns.push({ side: now > 0 ? 'right' : 'left', d: q[2], hairpin: true }); dir = now; } }
  return { ...s, turns };
}

export function buildWorld(plan) {
  const w = plan.map === 'pass' ? pass(plan) : town(plan), vehicle = VEHICLES[plan.vehicle];
  return { ...w, vehicle, seed: plan.seed, street: (x, z) => w.map === 'pass' ? ['pass', 0] : (() => { const n = (l, v) => l.reduce((b, q, i) => Math.abs(q - v) < Math.abs(l[b] - v) ? i : b, 0), i = n(XS, x), j = n(ZS, z); return Math.abs(XS[i] - x) < Math.abs(ZS[j] - z) ? ['x', i] : ['z', j]; })(), route: (from, stop) => w.map === 'pass' ? routePass(w, from, stop) : routeTown(from, stop) };
}
