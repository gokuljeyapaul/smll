// The mathematics behind the looks: limbs, fracture, traffic and debris.
import test from 'node:test';
import assert from 'node:assert/strict';
import { loadCore, Sim, Debris, VEHICLES, MOVER, DEBRIS } from '../web/js/core.js';
import { Traffic, survey } from '../web/js/lanes.js';
import { solveLimb } from '../web/js/ik.js';
import { shatter, volume } from '../web/js/fracture.js';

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

const auto = [0, 0, 0.68, 1.35, 0, 1];
// A straight 120 m lane with cars at the given distances and speeds.
const flow = list => { const t = new Traffic(), lane = t.lane(survey([[-60, 0], [60, 0]])); for (const [at, speed] of list) t.add(lane, { speed, at, wheelbase: 1.8 }); return { obstacles: list.map(() => auto), lanes: t.lanes, movers: t.movers(0) }; };

test('traffic follows the car in front: a fast vehicle closes up, then holds a gap', () => {
  const sim = new Sim(core, VEHICLES.hatch, { ...flow([[36, 2], [6, 9]]), start: { x: 0, z: 50, r: 0 } });
  let least = 99;
  for (let i = 0; i < 18 / DT; i++) { sim.step(0, 0, 0, DT); least = Math.min(least, Math.abs(sim.obs[0] - sim.obs[6]) - 2.7); }
  assert.ok(least > 0.6, `closest ${least.toFixed(2)} m`);
  assert.ok(Math.abs(sim.movers[MOVER + 12] - 2) < 0.4, `follower settles to the leader's speed, got ${sim.movers[MOVER + 12]}`);
});

test('a queue forms behind your stopped car and clears when you leave, with no vehicle ever touching', () => {
  const n = 5, sim = new Sim(core, VEHICLES.hatch, { ...flow(Array.from({ length: n }, (_, i) => [2.4 + i * 9, 6])), start: { x: 0, z: 1, r: 0 } });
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
