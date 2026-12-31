// The mathematics behind the looks: limbs, fracture, buildings, traffic and debris.
import test from 'node:test';
import assert from 'node:assert/strict';
import { loadCore, Sim, Debris, VEHICLES, MOVER, DEBRIS } from '../web/js/core.js';
import { solveLimb } from '../web/js/ik.js';
import { shatter, volume } from '../web/js/fracture.js';
import { planBuilding } from '../web/js/architecture.js';

const core = await loadCore(), DT = 1 / 120;
const dist = (a, b) => Math.hypot(...a.map((v, i) => v - b[i]));

test('a two-bone limb reaches its target with fixed bone lengths, bending toward the pole', () => {
  for (const t of [[0.3, -0.2, -0.3], [0, -0.45, 0.1], [-0.2, 0.1, -0.4]]) {
    const { joint, end } = solveLimb([0, 0, 0], t, 0.3, 0.28, [0, -1, 0]);
    assert.ok(dist(end, t) < 1e-9); assert.ok(Math.abs(dist([0, 0, 0], joint) - 0.3) < 1e-9); assert.ok(Math.abs(dist(joint, t) - 0.28) < 1e-9);
  }
  const bent = solveLimb([0, 0, 0], [0, 0, -0.4], 0.3, 0.28, [0, -1, 0]); assert.ok(bent.joint[1] < -0.05, 'elbow drops');
  const far = solveLimb([0, 0, 0], [0, 0, -9], 0.3, 0.28, [0, -1, 0]); assert.ok(Math.abs(far.end[2] + 0.58) < 1e-3, 'out of reach: stretches, never snaps');
});

test('shattering a slab makes many separate chunks that add up to exactly the same volume', () => {
  const cells = shatter([0.8, 0.6, 0.15], 24, 7);
  assert.ok(cells.length >= 20, `${cells.length} chunks`);
  assert.ok(cells.every(c => volume(c) > 0));
  assert.ok(Math.abs(cells.reduce((s, c) => s + volume(c), 0) - 1.6 * 1.2 * 0.3) < 1e-6);
  assert.deepEqual(shatter([0.8, 0.6, 0.15], 24, 7), cells, 'same seed, same break');
});

test('buildings are generated from a seed, differ between seeds, and keep the pavement clear', () => {
  const p = { w: 12, l: 8, h: 9 }, a = planBuilding(p, 1);
  assert.deepEqual(planBuilding(p, 1), a); assert.notDeepEqual(planBuilding(p, 2), a);
  assert.ok(a.parts.length > 40 && a.windows.length > 10, `${a.parts.length} parts, ${a.windows.length} windows`);
  for (const q of [...a.parts, ...a.windows]) {
    const out = Math.max(Math.abs(q.x) + q.w / 2 - p.w / 2, Math.abs(q.z) + q.l / 2 - p.l / 2);
    assert.ok(out <= (q.y - q.h / 2 < 2.3 ? 0.16 : 1.3), `${q.k} sticks out ${out.toFixed(2)} m at height ${q.y}`);
  }
});

const auto = [0, 0, 0.68, 1.35, 0, 1];
const mover = (from, i, v = 6, x = -60, x2 = 60) => { const m = new Array(MOVER).fill(0); m.splice(0, 13, x, 0, x2, 0, v, from, 1, i, 0, 0, 1, 0, v); return m; };

test('traffic follows the car in front: a fast vehicle closes up, then holds a gap', () => {
  const sim = new Sim(core, VEHICLES.hatch, { obstacles: [auto, auto], movers: [mover(0.3, 0, 2), mover(0.05, 1, 9)], start: { x: 0, z: 50, r: 0 } });
  let least = 99;
  for (let i = 0; i < 18 / DT; i++) { sim.step(0, 0, 0, DT); least = Math.min(least, Math.abs(sim.obs[0] - sim.obs[6]) - 2.7); }
  assert.ok(least > 0.6, `closest ${least.toFixed(2)} m`);
  assert.ok(Math.abs(sim.movers[MOVER + 12] - 2) < 0.4, `follower settles to the leader's speed, got ${sim.movers[MOVER + 12]}`);
});

test('a queue forms behind your stopped car and clears when you leave, with no vehicle ever touching', () => {
  const n = 5, sim = new Sim(core, VEHICLES.hatch, { obstacles: Array(n).fill(auto), movers: Array.from({ length: n }, (_, i) => mover(0.02 + i * 0.075, i)), start: { x: 0, z: 1, r: 0 } });
  const xs = () => Array.from({ length: n }, (_, i) => sim.obs[i * 6]).sort((a, b) => a - b), speeds = () => Array.from({ length: n }, (_, i) => sim.movers[i * MOVER + 12]);
  for (let i = 0; i < 40 / DT; i++) { assert.equal(sim.step(0, 0, 1, DT), 0); if (i % 60 === 0) xs().forEach((x, j, a) => j && a[j] - a[j - 1] < 60 && assert.ok(a[j] - a[j - 1] > 2.75)); }
  assert.ok(speeds().every(v => v < 0.05), 'everyone waits'); assert.ok(xs().at(-1) < -2);
  sim.s[1] = 60; for (let i = 0; i < 12 / DT; i++) sim.step(0, 0, 1, DT);
  assert.ok(speeds().some(v => v > 4), 'and moves off again');
});

test('debris falls, bounces, never sinks into the road, and comes to rest', () => {
  const d = new Debris(core, 2);
  d.set(0, { p: [0, 2, 0], v: [3, 1, -2], w: [4, 9, 2], r: 0.1 }); d.set(1, { p: [1, 0.5, 0], v: [0, 0, 0], w: [0, 0, 0], r: 0.05 });
  let peak = 0;
  for (let i = 0; i < 12 / DT; i++) { d.step(DT); assert.ok(d.a[1] >= 0.1 - 1e-6); if (i > 100) peak = Math.max(peak, d.a[1]); }
  assert.ok(peak < 2 && d.a[0] > 0.8, 'travelled'); assert.equal(d.a[15], 1); assert.equal(d.a[DEBRIS + 15], 1);
  assert.ok(Math.abs(Math.hypot(...d.a.slice(3, 7)) - 1) < 1e-6, 'rotation stays a rotation');
});
