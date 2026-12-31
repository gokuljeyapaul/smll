import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadCore, Sim, X, Z, V, H, RAD } from '../web/js/core.js';
import { buildLevel, goalMet } from '../web/js/level.js';
import { plan, Autopilot } from './planner.mjs';

const read = f => JSON.parse(readFileSync(new URL('../web/packs/' + f, import.meta.url)));
const core = await loadCore();
const packs = read('index.json').packs.map(read);
const DT = 1 / 120;

test('pack and level ids are unique', () => {
  const ids = packs.flatMap(p => [p.id, ...p.levels.map(l => `${p.id}/${l.id}`)]);
  assert.equal(new Set(ids).size, ids.length);
});

for (const p of packs) for (const level of p.levels) {
  test(`${p.id}/${level.id}: starts clear, not already won, and can be beaten without a scratch`, () => {
    const b = buildLevel(level), sim = new Sim(core, b.vehicle, b);
    assert.equal(sim.step(0, 0, 1, DT), 0, 'start position must be clear');
    assert.ok(!goalMet(level.goal, sim.cornersIn(b.bay), 0, sim.s[H]), 'must not start on the goal');
    const { path, expanded } = plan(core, level);
    assert.ok(path, `no route found after ${expanded} positions`);
    // Replay through the real controls with traffic running, trying a few departure times.
    let won = 0, last;
    for (let wait = 0; wait < 32 && !won; wait += 1) {
      sim.reset(b.start);
      let replans = 0, pilot = new Autopilot(path);
      for (let t = 0; t < 240; t += DT) {
        const [st, th, br] = t < wait ? [0, 0, 1] : pilot.control(sim, DT);
        const hit = sim.step(st, th, br, DT);
        if (hit) { last = `hit ${b.things[Math.abs(hit) - 1].t} on leg ${pilot.i}`; break; }
        if (goalMet(level.goal, sim.cornersIn(b.bay), sim.s[V], sim.s[H])) { won = t; break; }
        // Small wheel-slip errors add up over a long drive; look again from here, as a driver would.
        if (pilot.finished && sim.s[V] === 0 && replans++ < 3) {
          const again = plan(core, level, { from: { x: sim.s[X], z: sim.s[Z], r: sim.s[H] / RAD } }).path;
          if (again?.length) pilot = new Autopilot(again);
        }
      }
    }
    assert.ok(won, `route found but the drive failed: ${last ?? 'never settled in the bay'}`);
    console.log(`  ${level.id}: beaten in ${won.toFixed(0)} s, ${path.length} legs, ${path.filter((l, i) => i && l[0] !== path[i - 1][0]).length} direction changes, ${expanded} positions searched`);
    sim.free();
  });
}
