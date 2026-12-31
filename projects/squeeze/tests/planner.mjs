// Hybrid A*: searches real car motions, with the game's own collision core, for a drive that
// finishes a level. Used to prove that every scenario in every pack can be beaten.
import { Sim, X, Z, H, STEER, RAD, MOVER } from '../web/js/core.js';
import { buildLevel, goalMet } from '../web/js/level.js';

const STEP = 0.3, CELL = 0.2, TURN = 3 * RAD, MARGIN = 0.08;

export function plan(core, level, { limit = 1500000, from = level.start } = {}) {
  const b = buildLevel(level), v = b.vehicle;
  const sim = new Sim(core, v, { obstacles: b.obstacles.slice(0, level.props.length), zones: [], start: b.start });
  const at = (x, z, h) => { const s = sim.s; s[X] = x; s[Z] = z; s[H] = h; };
  const clear = () => sim.gap(0) > MARGIN && sim.gap(1) > MARGIN;
  const g = level.goal, reach = distanceField(level, b);
  const heur = (x, z, h) => reach(x - Math.sin(h) * (v.front - v.rear) / 2, z - Math.cos(h) * (v.front - v.rear) / 2);
  const key = (x, z, h) => `${Math.round(x / CELL)},${Math.round(z / CELL)},${((Math.round(h / TURN) % 120) + 120) % 120}`;
  const bay = [b.bay[0], b.bay[1], b.bay[2] - 0.12, b.bay[3] - 0.12, b.bay[4]];
  const open = new Heap(), best = new Map();
  const start = { x: from.x, z: from.z, h: from.r * RAD, cost: 0, dir: 0, steer: 0, from: null };
  open.push(heur(start.x, start.z, start.h), start);
  let n = 0;
  try {
    while (open.size && n++ < limit) {
      const c = open.pop(), k = key(c.x, c.z, c.h);
      if (best.get(k) < c.cost) continue;
      at(c.x, c.z, c.h);
      if (goalMet(g, sim.cornersIn(bay), 0, c.h)) return { path: unwind(c), expanded: n, cost: c.cost };
      for (const dir of [1, -1]) for (const steer of [-0.97, -0.5, 0, 0.5, 0.97]) {
        const yaw = Math.tan(steer * v.lock * RAD) / v.wheelbase * dir * STEP / 2;
        let { x, z, h } = c, ok = true;
        for (let i = 0; i < 2 && ok; i++) {
          x -= Math.sin(h + yaw / 2) * dir * STEP / 2; z -= Math.cos(h + yaw / 2) * dir * STEP / 2; h += yaw;
          at(x, z, h); ok = clear();
        }
        if (!ok) continue;
        const cost = c.cost + STEP * (dir < 0 ? 1.2 : 1) + (c.dir && dir !== c.dir ? 1.5 : 0) + Math.abs(steer - c.steer) * 0.25;
        const nk = key(x, z, h);
        if (best.get(nk) <= cost) continue;
        best.set(nk, cost);
        open.push(cost + heur(x, z, h) * 1.3, { x, z, h, cost, dir, steer, from: c });
      }
    }
    return { path: null, expanded: n };
  } finally { sim.free(); }
}

// Merge equal steps into legs: [direction, wheel position, metres].
function unwind(c) {
  const steps = [];
  for (; c.from; c = c.from) steps.unshift(c);
  const legs = [];
  for (const s of steps) {
    const l = legs.at(-1);
    if (l && l[0] === s.dir && l[1] === s.steer) l[2] += STEP; else legs.push([s.dir, s.steer, STEP]);
  }
  return legs;
}

// Walking distance to the goal around obstacles, so the search is not lured into dead ends.
function distanceField(level, b) {
  const R = 0.5, xs = [level.start.x, level.goal.x], zs = [level.start.z, level.goal.z];
  const x0 = Math.min(...xs) - 14, z0 = Math.min(...zs) - 14, W = Math.ceil((Math.max(...xs) + 14 - x0) / R), D = Math.ceil((Math.max(...zs) + 14 - z0) / R);
  const d = new Float64Array(W * D).fill(Infinity), grow = b.vehicle.halfW * 0.8;
  const solid = (x, z) => b.obstacles.slice(0, level.props.length).some(([ox, oz, hx, hz, a]) => {
    const dx = x - ox, dz = z - oz, u = dx * Math.cos(a) - dz * Math.sin(a), w = dx * Math.sin(a) + dz * Math.cos(a);
    return Math.abs(u) < hx + grow && Math.abs(w) < hz + grow;
  });
  const blocked = Uint8Array.from(d, (_, i) => solid(x0 + (i % W) * R, z0 + Math.floor(i / W) * R));
  const idx = (x, z) => Math.min(D - 1, Math.max(0, Math.round((z - z0) / R))) * W + Math.min(W - 1, Math.max(0, Math.round((x - x0) / R)));
  const q = new Heap(), s = idx(level.goal.x, level.goal.z);
  d[s] = 0; q.push(0, s);
  while (q.size) {
    const i = q.pop(), x = i % W, z = Math.floor(i / W);
    for (let a = -1; a <= 1; a++) for (let c = -1; c <= 1; c++) {
      const nx = x + a, nz = z + c, j = nz * W + nx;
      if ((!a && !c) || nx < 0 || nz < 0 || nx >= W || nz >= D || blocked[j]) continue;
      const e = d[i] + R * Math.hypot(a, c);
      if (e < d[j]) { d[j] = e; q.push(e, j); }
    }
  }
  return (x, z) => { const v = d[idx(x, z)]; return v === Infinity ? 200 : v; };
}

class Heap {
  a = [];
  get size() { return this.a.length; }
  push(p, v) { const a = this.a; let i = a.length; a.push([p, v]); while (i) { const j = (i - 1) >> 1; if (a[j][0] <= p) break; a[i] = a[j]; i = j; } a[i] = [p, v]; }
  pop() {
    const a = this.a, top = a[0][1], last = a.pop();
    if (a.length) { let i = 0; for (;;) { let j = 2 * i + 1; if (j >= a.length) break; if (j + 1 < a.length && a[j + 1][0] < a[j][0]) j++; if (a[j][0] >= last[0]) break; a[i] = a[j]; i = j; } a[i] = last; }
    return top;
  }
}

// Drives planned legs through the ordinary controls: set the wheel while stopped, roll, brake.
export class Autopilot {
  get finished() { return this.i >= this.legs.length; }
  constructor(legs) { this.legs = legs; this.i = 0; this.done = 0; }
  control(sim, dt) {
    const s = sim.s, v = s[3], leg = this.legs[this.i];
    if (!leg) return [this.legs.at(-1)[1], 0, 1];
    const [dir, steer, dist] = leg;
    // Give way like a person would: wait for anything moving that is close in the direction of travel.
    const lead = dir > 0 ? s[11] : -s[12], cx = s[0] - Math.sin(s[2]) * lead, cz = s[1] - Math.cos(s[2]) * lead;
    const near = Array.from({ length: sim.nMover }, (_, i) => sim.movers[i * MOVER + 7] * 6)
      .some(o => Math.hypot(sim.obs[o] - cx, sim.obs[o + 1] - cz) < sim.obs[o + 3] + 2.4);
    if (near) { this.done += Math.abs(v) * dt; return [s[STEER] / (sim.vehicle.lock * RAD), 0, 1]; }
    this.done += Math.abs(v) * dt;
    const left = dist - this.done, grip = Math.min(4, s[9] * 9.81 * 0.9), stopAt = v * v / (2 * grip) + Math.abs(v) * dt;
    if (left <= stopAt + 0.004) {
      if (v === 0 || left < -0.05) { this.i++; this.done = 0; }
      return [steer, 0, 1];
    }
    if (Math.abs(s[STEER] - steer * sim.vehicle.lock * RAD) > 0.004) return [steer, 0, 1];
    return [steer, Math.abs(v) < 1.4 ? dir * 0.7 : 0, 0];
  }
}
