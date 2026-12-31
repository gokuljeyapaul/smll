// Turns a scenario from a pack into simulation buffers. Shared by the game and the pack tests.
import { RAD, VEHICLES } from './core.js';

// Footprints in metres [width, length, height]; null means the pack gives w and l.
export const PROPS = {
  wall: null, building: null, kerb: null,
  car: [1.76, 4.1, 1.5], suv: [1.9, 4.6, 1.8], auto: [1.36, 2.7, 1.75], bike: [0.6, 1.9, 1.1], cow: [0.75, 2.1, 1.5],
  pillar: [0.6, 0.6, 3], cone: [0.36, 0.36, 0.7], bin: [0.8, 0.8, 1.1], tree: [0.5, 0.5, 5], bollard: [0.24, 0.24, 0.9], lamp: [0.3, 0.3, 5.2], brazier: [0.7, 0.7, 0.8],
};
export const ZONES = { breaker: 1, pothole: 2, water: 3, gravel: 4 };

const box = (o, w, l) => [o.x, o.z, w / 2, l / 2, (o.r ?? 0) * RAD, 1];

// A lane of traffic becomes evenly spaced vehicles that join again at the start.
function lane(t) {
  const length = Math.hypot(t.path[1][0] - t.path[0][0], t.path[1][1] - t.path[0][1]), n = Math.max(1, Math.floor(length / t.every));
  return Array.from({ length: n }, (_, i) => { const kind = t.mix[i % t.mix.length]; return { t: kind, c: t.colors?.[i % t.colors.length], path: t.path, speed: t.speed * (0.85 + 0.3 * ((i * 7) % 5) / 4), from: (i + 0.5) / n, wrap: true }; });
}

export function buildLevel(level) {
  const vehicle = VEHICLES[level.vehicle];
  if (!vehicle) throw new Error(`${level.id}: unknown vehicle "${level.vehicle}"`);
  const movers = [...(level.movers ?? []), ...(level.traffic ?? []).flatMap(lane)];
  // Every obstacle keeps its prop, so a crash can say what was hit.
  const things = [...level.props, ...movers.map(m => ({ ...m, mover: true, x: m.path[0][0] + (m.path[1][0] - m.path[0][0]) * (m.from ?? 0), z: m.path[0][1] + (m.path[1][1] - m.path[0][1]) * (m.from ?? 0) }))];
  const obstacles = things.map(p => {
    if (!(p.t in PROPS)) throw new Error(`${level.id}: unknown prop "${p.t}"`);
    const [w, l] = PROPS[p.t] ?? [p.w, p.l];
    if (!(w > 0 && l > 0)) throw new Error(`${level.id}: ${p.t} at ${p.x},${p.z} needs w and l`);
    return box(p, w, l);
  });
  const zones = (level.zones ?? []).map(z => {
    if (!(z.t in ZONES)) throw new Error(`${level.id}: unknown zone "${z.t}"`);
    return [...box(z, z.w, z.l).slice(0, 5), ZONES[z.t]];
  });
  const g = level.goal;
  return {
    vehicle, things, start: level.start, obstacles, zones,
    movers: movers.map((m, i) => [...m.path[0], ...m.path[1], m.speed, m.from ?? 0, 1, level.props.length + i, m.wait ?? 0, 0, m.wrap ? 1 : 0, 0, m.speed, 0, 0, 0]),
    bay: [g.x, g.z, g.w / 2, g.l / 2, (g.r ?? 0) * RAD],
  };
}

// Off-angle from the bay in radians. "nose" bays insist on the direction, others take either.
export function skew(goal, heading) {
  const full = Math.atan2(Math.sin(heading - (goal.r ?? 0) * RAD), Math.cos(heading - (goal.r ?? 0) * RAD));
  return goal.nose || Math.abs(full) < Math.PI / 2 ? Math.abs(full) : Math.PI - Math.abs(full);
}

export function goalMet(goal, corners, speed, heading) {
  if (corners < 4) return false;
  if (goal.type === 'reach') return true;
  return Math.abs(speed) < 0.05 && skew(goal, heading) < 20 * RAD;
}
