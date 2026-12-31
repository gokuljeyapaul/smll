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
    const days = Array.from({ length: 60 }, (_, i) => daily(new Date(2027, 0, 1 + i)));
    for (let i = 1; i < days.length; i++) assert.notEqual(days[i].job, days[i - 1].job, `day ${i}`);
    assert.equal(new Set(days.map(d => d.job)).size, Object.keys(JOBS).length); assert.deepEqual(daily(new Date(2027, 0, 9, 23)), daily(new Date(2027, 0, 9, 1)));
    assert.ok(new Set(days.map(d => [d.job, d.map, d.weather, d.stops.join()].join())).size > 50, 'shifts repeat');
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
for (const job of Object.keys(JOBS)) if (!only || only.split(',').includes(job)) for (const seed of { taxi: [2, 4, 5], ambulance: [1, 4, 5] }[job] ?? [1, 2, 3]) test(`${job}, shift ${seed}: can be finished on time without a dent`, t => {
  const plan = planShift(job, seed), { shift, hits, top, climbed } = run(plan, 1); t.diagnostic(`${job} ${seed}: ${plan.map}, ${plan.weather}, ${plan.twist}: ${shift.n}/${plan.stops.length} stops, ${shift.time.toFixed(0)} s of ${shift.limit} s, care ${shift.care.toFixed(0)}, top ${(top * 3.6).toFixed(0)} km/h, climbed ${climbed.toFixed(0)} m`);
  assert.deepEqual(hits, []); assert.ok(shift.done, 'finished'); assert.ok(shift.time <= shift.limit, `took ${shift.time.toFixed(0)} s of ${shift.limit} s`); assert.ok(shift.care >= 70, `care ${shift.care}`);
});
