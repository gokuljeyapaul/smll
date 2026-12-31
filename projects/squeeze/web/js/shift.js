// Who you are today: jobs, the daily shift, and how each job is judged.
import { X, Z, H, V, STEER, SLOPE, JOLT, RAD, MOVER, OBS, VEHICLES } from './core.js';
import { buildWorld } from './world.js';
import { along, project } from './lanes.js';
import { rng } from './fracture.js';
import { Law, LICENCE } from './law.js';

// `fuss` is how easily the job is upset by rough driving, `pace` the average speed (m/s) the clock allows.
export const JOBS = {
  taxi: { vehicle: 'taxi', maps: ['town', 'town', 'pass'], stops: 4, fuss: 1, pace: 4.9, pay: 46 },
  lorry: { vehicle: 'lorry', maps: ['pass'], stops: 1, fuss: 1.2, pace: 5.6, pay: 180 },
  commuter: { vehicle: 'hatch', maps: ['town'], stops: 1, fuss: 1, pace: 4.3, pay: 0, busy: 1.7, far: true },
  courier: { vehicle: 'van', maps: ['town'], stops: 5, fuss: 0.7, pace: 4.8, pay: 72 },
  bus: { vehicle: 'bus', maps: ['town'], stops: 4, fuss: 1.3, pace: 2.8, pay: 95, big: true, busy: 0.7 },
  ambulance: { vehicle: 'ambulance', maps: ['town', 'pass'], stops: 2, fuss: 0.5, pace: 4.1, pay: 120, siren: true },
};
export const WEATHER = ['clear', 'dusk', 'rain', 'night', 'mist', 'storm'];
export const TWISTS = ['none', 'works', 'cows', 'jam'];
const ORDER = Object.keys(JOBS);

export function planShift(job, seed) {
  const j = JOBS[job], r = rng(seed * 6101 + ORDER.indexOf(job) * 977 + 13), pick = a => a[Math.floor(r() * a.length)]; r(); r();
  const map = pick(j.maps), weather = job === 'commuter' ? pick(['clear', 'mist', 'rain', 'clear']) : pick(WEATHER), twist = pick(map === 'pass' ? ['none', 'cows', 'jam'] : j.big ? ['none', 'cows', 'none'] : TWISTS), stops = []; let start, down = false;
  if (map === 'pass') { down = job === 'taxi' && r() < 0.5; start = 'bottom'; if (job === 'taxi') stops.push('low', 'top'); else if (job === 'ambulance') stops.push(pick(['mid', 'high']), 'top'); else stops.push('top'); }
  else {
    // Blocks are numbered left to right, top to bottom: 4 across, 3 down. Never the same block twice running.
    const blocks = Array.from({ length: 12 }, (_, i) => i); let last = Math.floor(r() * 12); start = `${last}${pick(['n', 's', 'e', 'w'])}`;
    for (let k = 0; k < j.stops; k++) { const at = b => [b % 4, Math.floor(b / 4)], far = b => Math.abs(at(b)[0] - at(last)[0]) + Math.abs(at(b)[1] - at(last)[1]), fit = blocks.filter(b => b !== last && (j.far ? far(b) >= 4 : far(b) >= 1 && far(b) <= 3)), b = pick(fit.length ? fit : blocks.filter(b => far(b) >= 3)); last = b; stops.push(`${b}${pick(['n', 's', 'e', 'w'])}`); }
  }
  return { job, seed, map, weather, twist, start, stops, down, vehicle: j.vehicle, big: !!j.big, busy: (j.busy ?? 1) * (twist === 'jam' ? 1.45 : 1), works: twist === 'works' && !j.big ? 3 : 0, cows: twist === 'cows', story: Math.floor(r() * 1000) };
}

// The same shift for everyone on the same date, and never the same job two days running. Six days use up
// all six jobs; if a new six would open with the job the last one closed with, its first two change places.
export function daily(date = new Date()) {
  const day = Math.round(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 864e5), n = ORDER.length, six = Math.floor(day / n);
  const order = w => { const a = [...ORDER], r = rng(w * 31 + 7); for (let i = a.length - 1; i > 0; i--) { const k = Math.floor(r() * (i + 1)); [a[i], a[k]] = [a[k], a[i]]; } return a; }, now = order(six);
  if (now[0] === order(six - 1).at(-1)) [now[0], now[1]] = [now[1], now[0]]; return planShift(now[day % n], day % 100000);
}

export class Shift {
  constructor(plan) {
    this.plan = plan; this.job = JOBS[plan.job]; this.world = buildWorld(plan); const w = this.world, find = id => w.stops.find(s => s.id === id), v = w.vehicle, mid = (v.front - v.rear) / 2;
    // Stops mark where the middle of the vehicle should end up; the start puts the rear axle there.
    this.stops = plan.stops.map(find); const s = find(plan.start); this.start = { x: s.x + Math.sin(s.r * RAD) * mid, z: s.z + Math.cos(s.r * RAD) * mid, r: s.r }; this.bay = { w: v.halfW * 2 + 1.5, l: v.front + v.rear + 3.4 };
    this.n = 0; this.time = 0; this.care = 100; this.dents = 0; this.dwell = 0; this.done = false; this.v0 = 0; this.push = 0; this.late = false; this.events = []; this.law = new Law(w, !!this.job.siren); this.banned = false;
    let from = { x: this.start.x, z: this.start.z, h: s.r * RAD }, total = 0; for (const q of this.stops) { total += w.route(from, q).length; from = { x: q.x, z: q.z, h: q.r * RAD }; }
    this.length = total; this.limit = Math.ceil((total / this.job.pace / (plan.map === 'pass' ? 1 : plan.twist === 'jam' ? 0.65 : plan.busy > 1.3 ? 0.85 : 1) + this.stops.length * 9 + 14) / 5) * 5;
    this.guide({ x: this.start.x, z: this.start.z, h: s.r * RAD });
  }
  get points() { return this.law.points; }
  get offences() { return this.law.offences; }
  // Something for the licence. With no points left, the blue lights are for you.
  caught(kinds) { for (const k of kinds) this.events.push('offence:' + k); if (!this.points && !this.done) { this.banned = this.done = true; this.events.push('banned'); } }
  // The moment of impact goes on the licence; getting back on the road comes after.
  hit() { this.struck = true; this.law.book('crash'); this.caught(['crash']); }
  scuff() { if (this.law.book('scuff')) this.caught(['scuff']); }
  get stop() { return this.stops[this.n]; }
  // The sat-nav goes to the next stop of the job, or anywhere you choose; the job waits, the clock does not.
  get target() { return this.side ?? this.stop; }
  places(sim) { const s = sim.s, w = this.world, here = w.lane ? project(w.lane, s[X], s[Z]).d : 0; return w.stops.filter(q => w.lane ? q.at > here + 15 && q.at <= this.stop.at : Math.hypot(q.x - s[X], q.z - s[Z]) > 14); }
  visit(q, sim) { this.side = q && q !== this.stop ? q : null; this.guide({ x: sim.s[X], z: sim.s[Z], h: sim.s[H] }); }
  guide(from) { this.route = this.stop ? this.world.route(from, this.target) : null; this.at = 0; this.lost = 0; }
  // What the road does to the car this instant, before the physics step.
  before(sim) {
    const s = sim.s, w = this.world, L = s[10]; if (w.height) { const f = w.height(s[X] - Math.sin(s[H]) * L, s[Z] - Math.cos(s[H]) * L), b = w.height(s[X], s[Z]); s[SLOPE] = (f - b) / L; }
    // Traffic that has been stuck behind your bumper moves over to let you out.
    if (sim.nMover && !this.job.siren) { const m = sim.movers; for (let i = 0; i < sim.nMover; i++) { const k = i * MOVER; if (m[k + 10] || m[k + 8]) continue; const q = m[k + 7] * OBS, h = sim.obs[q + 4], right = (s[X] - sim.obs[q]) * Math.cos(h) - (s[Z] - sim.obs[q + 1]) * Math.sin(h);
      if (m[k + 11] && m[k + 12] < 0.05) m[k + 15] = right > 1 ? Math.max(-0.9, m[k + 15] - 0.0022) : Math.min(1.1, m[k + 15] + 0.0022); else if (m[k + 15]) m[k + 15] -= Math.sign(m[k + 15]) * Math.min(Math.abs(m[k + 15]), m[k + 12] * 0.0012); } }
    if (this.job.siren && sim.nMover) { const m = sim.movers, o = sim.obs; for (let i = 0; i < sim.nMover; i++) { const k = i * MOVER, q = m[k + 7] * OBS; if (m[k + 10]) continue; const near = Math.hypot(o[q] - s[X], o[q + 1] - s[Z]) < 48; this.wants ??= Array.from({ length: sim.nMover }, (_, j) => m[j * MOVER + 4]); m[k + 15] += ((near ? 0.8 : 0) - m[k + 15]) * 0.012; m[k + 4] = near ? Math.min(this.wants[i], 2.6) : this.wants[i]; } }
  }
  after(sim, dt) {
    const s = sim.s, v = s[V]; this.time += dt; if (this.done) return;
    this.caught(this.law.watch(s, dt, s[10])); if (this.done) return;
    // Rough driving: hard braking, fast corners, kerbs and potholes.
    this.push += ((v - this.v0) / dt - this.push) * Math.min(1, dt * 9); this.v0 = v; const swing = Math.abs(v * v * Math.tan(s[STEER]) / s[10]), rough = Math.max(0, Math.abs(this.push) - 4.4) * 1.6 + Math.max(0, swing - 4.2) * 2.2;
    this.lose((rough + (s[JOLT] > 1.6 ? 30 : 0)) * dt * this.job.fuss); this.rough = rough;
    if (!this.late && this.time > this.limit) { this.late = true; this.events.push('late'); }
    const q = this.target, mid = (s[11] - s[12]) / 2, cx = s[X] - Math.sin(s[H]) * mid, cz = s[Z] - Math.cos(s[H]) * mid, dx = cx - q.x, dz = cz - q.z, c = Math.cos(q.r * RAD), n = Math.sin(q.r * RAD), side = dx * c - dz * n, on = dx * n + dz * c, turn = Math.abs(Math.atan2(Math.sin(s[H] - q.r * RAD), Math.cos(s[H] - q.r * RAD)));
    this.inside = Math.abs(side) < 1.5 && Math.abs(on) < 2.6 && turn < 0.5; this.away = Math.hypot(dx, dz);
    if (this.dwell > 0) { this.dwell -= dt; if (this.dwell <= 0) { this.dwell = 0; this.n++; if (this.n >= this.stops.length) { this.done = true; this.events.push('done'); } else { this.guide({ x: s[X], z: s[Z], h: s[H] }); this.events.push('go'); } } return; }
    if (this.side && this.inside && Math.abs(v) < 0.25) { this.visit(null, sim); this.events.push('arrived'); return; }
    if (this.inside && Math.abs(v) < 0.25) { this.dwell = 2.2; this.events.push('stop'); return; }
    const p = project(this.route, s[X], s[Z], this.at, 30); this.at = p.d; this.off = p.off;
    // Took another road? The sat-nav does not argue, it just finds another way.
    this.lost = p.off > 9 ? this.lost + dt : 0; if (this.lost > 1.2 && Math.abs(v) > 0.5) { this.guide({ x: s[X], z: s[Z], h: s[H] }); this.events.push('reroute'); }
  }
  lose(k) { this.care = Math.max(0, this.care - k); }
  get next() { if (!this.route) return null; const t = this.route.turns.find(t => t.d > this.at + 1), left = this.route.length - this.at; return t ? { ...t, d: t.d - this.at } : { side: 'stop', d: Math.max(0, left) }; }
  get left() { return this.route ? Math.max(0, this.route.length - this.at) : 0; }
  // After a crash: back up the road to somewhere clear, with time and goodwill gone.
  crash(sim) {
    this.dents++; if (!this.struck) this.hit(); this.struck = false; this.time += 12; this.lose(18); this.v0 = this.push = 0; const lane = this.world.lane ?? this.route, s = sim.s, from = project(lane, s[X], s[Z], this.world.lane ? null : this.at, 40).d;
    for (let back = 9; back < 140; back += 5) { const p = along(lane, from - back); if (from - back < 1) break; const q = { x: p.x, z: p.z, r: p.h / RAD }; if (this.clear(sim, q)) { this.at = this.world.lane ? 0 : from - back; return q; } }
    if (this.clear(sim, this.start)) { this.guide({ x: this.start.x, z: this.start.z, h: this.start.r * RAD }); return this.start; }
    const p = along(lane, 2); return { x: p.x, z: p.z, r: p.h / RAD };
  }
  clear(sim, q) { sim.place(q); if (Math.min(sim.gap(0), sim.gap(1)) < 0.35) return false; const o = sim.obs, first = sim.nObs - sim.nMover; for (let i = first; i < sim.nObs; i++) if (Math.hypot(o[i * OBS] - q.x, o[i * OBS + 1] - q.z) < 11) return false; const v = this.world.vehicle; return !v.tow || sim.e.omd_step(sim.pS, 32, sim.pO, sim.nObs * OBS, sim.pZ, sim.nZone * OBS, 0, 0, 1, 1 / 120) === 0; }
  result() { const marks = this.banned ? [false, false, false] : [!this.late, this.care >= 70, this.points === LICENCE], got = marks.filter(Boolean).length, fines = this.law.fines; return { marks, got, fines, pay: this.banned ? 0 : Math.max(0, Math.round(this.job.pay * [0.4, 0.7, 1, 1.35][got]) - fines) }; }
}
export { VEHICLES };
