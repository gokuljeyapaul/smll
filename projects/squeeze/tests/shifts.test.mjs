import test from 'node:test';
import assert from 'node:assert/strict';
import { loadCore, Sim, X, Z, V, SLOPE, VEHICLES } from '../web/js/core.js';
import { JOBS, daily, planShift, Shift } from '../web/js/shift.js';
import { Autopilot } from './autopilot.mjs';

const core = await loadCore(), DT = 1 / 120, only = process.env.JOB;
export function run(plan, pace, limit = 900) {
  const shift = new Shift(plan), w = shift.world, sim = new Sim(core, w.vehicle, w); sim.place(shift.start); const pilot = new Autopilot(shift, pace); let hits = [], top = 0, climbed = 0, still = 0;
  for (let i = 0; shift.time < limit && !shift.done; i++) {
    const [st, th, br] = pilot.drive(sim), v = sim.s[V]; shift.before(sim); const hit = sim.step(st, th, br, DT); shift.after(sim, DT); top = Math.max(top, Math.abs(sim.s[V])); climbed = Math.max(climbed, w.height?.(sim.s[X], sim.s[Z]) ?? 0);
    if (hit > 0) { hits.push(`${w.things[hit - 1].t}${w.things[hit - 1].mover ? ' (moving)' : ''} at ${(v * 3.6).toFixed(0)} km/h, ${shift.time.toFixed(0)} s, stop ${shift.n}, x ${sim.s[X].toFixed(0)} z ${sim.s[Z].toFixed(0)}`); if (hits.length > 3) break; sim.place(shift.crash(sim)); }
    still = Math.abs(sim.s[V]) < 0.05 && !shift.dwell ? still + DT : 0; if (still > 60) { hits.push(`stuck at ${shift.time.toFixed(0)} s, stop ${shift.n}, x ${sim.s[X].toFixed(1)} z ${sim.s[Z].toFixed(1)}`); break; }
  }
  sim.free(); return { shift, hits, top, climbed };
}

if (!only) {
  test('there are at least six different jobs, each with its own vehicle', () => {
    const ids = Object.keys(JOBS); assert.ok(ids.length >= 6, `found ${ids.length} jobs`);
    assert.equal(new Set(ids.map(j => JOBS[j].vehicle)).size, ids.length); for (const j of ids) assert.ok(VEHICLES[JOBS[j].vehicle], j);
  });
  test('every day is a different driver, and the same day is the same for everyone', () => {
    const days = Array.from({ length: 400 }, (_, i) => daily(new Date(2027, 0, 1 + i)));
    for (let i = 1; i < days.length; i++) assert.notEqual(days[i].job, days[i - 1].job, `day ${i}`);
    assert.equal(new Set(days.map(d => d.job)).size, Object.keys(JOBS).length); assert.deepEqual(daily(new Date(2027, 0, 9, 23)), daily(new Date(2027, 0, 9, 1)));
    assert.ok(new Set(days.slice(0, 60).map(d => [d.job, d.map, d.weather, d.stops.join()].join())).size > 45, 'shifts repeat');
  });
  test('hills hold you back going up and push you going down', () => {
    const speed = slope => { const sim = new Sim(core, VEHICLES.lorry, {}); for (let i = 0; i < 1200; i++) { sim.s[SLOPE] = slope; sim.step(0, 0.7, 0, DT); } const v = sim.s[V]; sim.free(); return v; };
    const [up, flat, down] = [0.08, 0, -0.08].map(speed); assert.ok(up < flat - 1 && down > flat + 1, `up ${up}, flat ${flat}, down ${down}`);
  });
  test('a crash costs time and care, and puts you back on the road', () => {
    const shift = new Shift(planShift('taxi', 3)), sim = new Sim(core, shift.world.vehicle, shift.world); sim.place(shift.start); for (let i = 0; i < 240; i++) { shift.before(sim); sim.step(0, 0.4, 0, DT); shift.after(sim, DT); }
    const t = shift.time, c = shift.care, back = shift.crash(sim); sim.place(back); assert.ok(shift.time > t && shift.care < c); assert.equal(shift.dents, 1); assert.equal(sim.step(0, 0, 1, DT), 0, 'clear of everything'); sim.free();
  });
}
if (!only) {
  // Drive one way for a while and see what the law makes of it. `wild` turns the careful pilot's wishes into something else.
  const drive = (plan, secs, wild) => { const shift = new Shift(plan), w = shift.world, sim = new Sim(core, w.vehicle, w), pilot = new Autopilot(shift); sim.place(shift.start); for (let i = 0; i < secs / DT && !shift.done; i++) { const c = wild(pilot.drive(sim), sim, shift, i * DT); shift.before(sim); const hit = sim.step(...c, DT); shift.after(sim, DT); if (hit > 0) sim.place(shift.crash(sim)); } sim.free(); return shift; };
  const kinds = s => new Set(s.offences.map(o => o.kind)), plan = { ...planShift('taxi', 3), map: 'town', busy: 0, works: 0, cows: false, twist: 'none' };
  const put = (shift, sim, x, z, r, v) => { sim.place({ x, z, r }); sim.s[V] = v; shift.before(sim); };
  test('the law notices speeding, the wrong side of the road and driving on the pavement, but not a second of either', () => {
    const hold = (secs, set) => { const shift = new Shift(plan), w = shift.world, sim = new Sim(core, w.vehicle, w), road = w.roads.find(r => r.along === 'z'), walk = w.walks[0]; for (let i = 0; i < secs / DT; i++) { set(shift, sim, road, walk, w); shift.after(sim, DT); } sim.free(); return shift; };
    const mid = w => (w.walks[0].t + w.walks[0].b) / 2, right = (v, d = 3) => (shift, sim, road, walk, w) => put(shift, sim, road.x + d, mid(w), 0, v);
    assert.equal(hold(8, right(12)).points, 12, 'inside the limit on the right side'); assert.ok(kinds(hold(4, right(20))).has('speed')); assert.equal(hold(1, right(20)).points, 12);
    assert.ok(kinds(hold(5, right(8, -3))).has('side')); assert.equal(hold(1.5, right(8, -3)).points, 12, 'passing something is fine');
    assert.ok(kinds(hold(2, (shift, sim, road, walk) => put(shift, sim, walk.l + 1.5, (walk.t + walk.b) / 2, 0, 5))).has('walk'));
  });
  test('weaving about costs points, and driving like a film star loses the licence and the pay', () => {
    assert.ok(kinds(drive(plan, 40, ([st, th], sim, shift, t) => [sim.s[V] > 8 ? Math.sign(Math.sin(t * 4.5)) * 0.35 : st, 0.8, 0])).has('weave'));
    const wild = drive(plan, 240, ([st]) => [st, 1, 0]); assert.equal(wild.points, 0); assert.ok(wild.banned && wild.done); assert.equal(wild.result().pay, 0); assert.equal(wild.result().got, 0);
  });
}
// scripts/test.sh runs each job by itself and the rules by themselves, side by side.
if (only || !process.env.ONLY_RULES) for (const job of Object.keys(JOBS)) if (!only || only.split(',').includes(job)) for (const seed of { taxi: [2, 4, 5], ambulance: [1, 4, 5] }[job] ?? [1, 2, 3]) test(`${job}, shift ${seed}: can be finished on time without a dent`, t => {
  const plan = planShift(job, seed), { shift, hits, top, climbed } = run(plan, 1); t.diagnostic(`${job} ${seed}: ${plan.map}, ${plan.weather}, ${plan.twist}: ${shift.n}/${plan.stops.length} stops, ${shift.time.toFixed(0)} s of ${shift.limit} s, care ${shift.care.toFixed(0)}, top ${(top * 3.6).toFixed(0)} km/h, climbed ${climbed.toFixed(0)} m`);
  assert.deepEqual(hits, []); assert.ok(shift.done, 'finished'); assert.ok(shift.time <= shift.limit, `took ${shift.time.toFixed(0)} s of ${shift.limit} s`); assert.ok(shift.care >= 70, `care ${shift.care}`); assert.equal(shift.points, 12, 'a clean licence: ' + JSON.stringify(shift.offences));
});
if (!only) test('the sat-nav takes you to any place on the map, then back to the job', () => {
  for (const plan of [{ ...planShift('commuter', 1), busy: 0, cows: false, works: 0, twist: 'none' }, { ...planShift('lorry', 2), busy: 0, cows: false, twist: 'none' }]) {
    const shift = new Shift(plan), w = shift.world, sim = new Sim(core, w.vehicle, w); sim.place(shift.start); const job = shift.stop, places = shift.places(sim); assert.ok(places.length >= (w.map === 'town' ? 12 : 3), `${w.map}: ${places.length}`);
    for (const q of places) { shift.visit(q, sim); assert.equal(shift.target, q); assert.ok(shift.left > 5 && shift.left < 1500); const end = shift.route.pts.at(-1); assert.ok(Math.hypot(end[0] - q.x, end[1] - q.z) < 6, `route to ${q.id} ends at the place`); }
    const q = places.find(p => p !== job); shift.visit(q, sim); const mid = (w.vehicle.front - w.vehicle.rear) / 2; sim.place({ x: q.x + Math.sin(q.r * Math.PI / 180) * mid, z: q.z + Math.cos(q.r * Math.PI / 180) * mid, r: q.r }); shift.events = []; shift.before(sim); shift.after(sim, DT);
    assert.ok(shift.events.includes('arrived')); assert.equal(shift.target, job); assert.equal(shift.n, 0, 'the job is still to do'); sim.free();
  }
});
