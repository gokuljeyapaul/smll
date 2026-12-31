import test from 'node:test';
import assert from 'node:assert/strict';
import { loadCore, Sim, VEHICLES, X, Z, H, V, STEER, JOLT, RAD } from '../web/js/core.js';
import { Traffic, survey } from '../web/js/lanes.js';
import { SOURCE_SHA256 } from '../web/js/core-wasm.js';
import { sourceDigest } from '../scripts/source_digest.mjs';

const core = await loadCore();
const DT = 1 / 120;
const near = (a, b, tol, msg) => assert.ok(Math.abs(a - b) <= tol, `${msg ?? ''} expected ${b} ± ${tol}, got ${a}`);
const run = (sim, secs, steer, thr, brake = 0) => { let r = 0; for (let i = 0; i < secs / DT && r === 0; i++) r = sim.step(steer, thr, brake, DT); return r; };
const wall = (x, z, hx, hz, deg = 0, kind = 1) => [x, z, hx, hz, deg * RAD, kind];

test('committed WASM was built from the committed Blood source', () => assert.equal(SOURCE_SHA256, sourceDigest()));

test('throttle moves the car straight along its heading, and brakes stop it', () => {
  const sim = new Sim(core, VEHICLES.hatch, {});
  run(sim, 2, 0, 1);
  assert.ok(sim.s[Z] < -3, `should have driven toward -z, z=${sim.s[Z]}`);
  near(sim.s[X], 0, 1e-9);
  run(sim, 3, 0, 0, 1);
  assert.equal(sim.s[V], 0);
});

test('turning circle matches wheelbase / tan(steer)', () => {
  const v = VEHICLES.hatch, sim = new Sim(core, v, {});
  run(sim, 3, 1, 0);
  near(sim.s[STEER], v.lock * RAD, 1e-6, 'steer reaches lock');
  let x = [0, 0];
  for (let i = 0; i < 40 / DT; i++) { sim.step(1, sim.s[V] < 1 ? 0.5 : 0, 0, DT); x = [Math.min(x[0], sim.s[X]), Math.max(x[1], sim.s[X])]; }
  near(x[1] - x[0], 2 * v.wheelbase / Math.tan(v.lock * RAD), 0.05, 'circle diameter');
  assert.ok(sim.s[H] > 0, 'positive steer turns left');
});

test('driving into a wall is a crash that names the obstacle; creeping into it is a scuff', () => {
  const far = wall(50, 50, 1, 1);
  const fast = new Sim(core, VEHICLES.hatch, { obstacles: [far, wall(0, -10, 5, 0.2)] });
  assert.equal(run(fast, 10, 0, 1), 2);
  const slow = new Sim(core, VEHICLES.hatch, { obstacles: [far, wall(0, -4, 5, 0.2)] });
  let r = 0;
  for (let i = 0; i < 20 / DT && !r; i++) r = slow.step(0, slow.s[V] < 0.2 ? 0.3 : 0, 0, DT);
  assert.equal(r, -2);
  assert.equal(slow.s[V], 0);
  assert.equal(run(slow, 1, 0, -1), 0, 'can back away after a scuff');
});

test('collision respects rotation: a diagonal post line is missed until really touched', () => {
  // Axis-aligned bounds overlap here, the true oriented boxes do not.
  const sim = new Sim(core, VEHICLES.hatch, { obstacles: [wall(2.6, -1.3, 0.1, 2.2, -45)] });
  assert.equal(sim.step(0, 0, 0, DT), 0);
  const hit = new Sim(core, VEHICLES.hatch, { obstacles: [wall(1.4, -1.3, 0.1, 2.2, -45)] });
  assert.notEqual(hit.step(0, 0, 0, DT), 0);
});

test('parking sensors report true clearance front and rear', () => {
  const v = VEHICLES.hatch;
  const sim = new Sim(core, v, { obstacles: [wall(0, -(v.front + 1.1), 3, 0.1), wall(0, v.rear + 0.6, 3, 0.1)] });
  near(sim.gap(0), 1.0, 1e-6); near(sim.gap(1), 0.5, 1e-6);
});

test('parked means all four corners are inside the bay', () => {
  const v = VEHICLES.hatch, sim = new Sim(core, v, {});
  const mid = -(v.front - v.rear) / 2;
  assert.equal(sim.cornersIn([0, mid, 1.25, 2.5, 0]), 4);
  assert.equal(sim.cornersIn([0.6, mid, 1.25, 2.5, 0]), 2);
  assert.equal(sim.cornersIn([20, mid, 1.25, 2.5, 0]), 0);
});

test('a wet patch lengthens braking', () => {
  // Compared as braking strength, because the wet car also gathers less speed first.
  const bite = zones => { const s = new Sim(core, VEHICLES.hatch, { zones }); run(s, 3, 0, 1); const z = s.s[Z], v = s.s[V]; run(s, 8, 0, 0, 1); return v * v / 2 / (z - s.s[Z]); };
  assert.ok(bite([]) > bite([[0, 0, 50, 200, 0, 3]]) * 1.8);
});

test('a speed breaker jolts at speed and is gentle at a crawl', () => {
  const jolt = target => { const s = new Sim(core, VEHICLES.hatch, { zones: [[0, -14, 4, 0.45, 0, 1]] }); let m = 0; for (let i = 0; i < 20 / DT; i++) { s.step(0, s.s[V] < target ? 1 : 0, 0, DT); m = Math.max(m, s.s[JOLT]); } return m; };
  assert.ok(jolt(6) > 1.25); const slow = jolt(1.5); assert.ok(slow > 0 && slow < 1.25, `slow ${slow}`);
});

test('traffic moves, and waits for you instead of driving through you', () => {
  const auto = wall(0, 0, 0.7, 1.4);
  const road = new Traffic(), lane = road.lane(survey([[-40, -1], [40, -1]])); road.add(lane, { speed: 4, at: 20, wheelbase: 1.8 }); const at = { lanes: road.lanes, movers: road.movers(0) };
  const clear = new Sim(core, VEHICLES.hatch, { obstacles: [auto], ...at, start: { x: 0, z: 40, r: 0 } });
  run(clear, 5, 0, 0); assert.ok(clear.obs[0] > -5 && clear.obs[0] < 3, `got to ${clear.obs[0]}`);
  const blocked = new Sim(core, VEHICLES.hatch, { obstacles: [auto], ...at });
  assert.equal(run(blocked, 20, 0, 0), 0, 'never touches a stationary car');
  assert.ok(blocked.obs[0] < -2 && blocked.obs[0] > -8);
});
