// A careful test driver. It sees what a player sees (the route, the road ahead, the traffic) and
// uses the same wheel and pedals, so if it can finish a shift, the shift can be finished.
import { X, Z, H, V, STEER, SLOPE, RAD, MOVER } from '../web/js/core.js';
import { along, project } from '../web/js/lanes.js';

export class Autopilot {
  constructor(shift, pace = 1) { this.shift = shift; this.pace = pace; this.at = null; this.held = 0; }
  drive(sim) {
    const s = sim.s, v = this.shift.world.vehicle, route = this.shift.route, stop = this.shift.stop; if (this.shift.dwell > 0 || !stop) return [0, 0, 1];
    if (this.route !== route) { this.route = route; this.at = null; }
    const p = project(route, s[X], s[Z], this.at, 14); this.at = p.d; const speed = s[V];
    // Aim at a point on the route ahead. Long vehicles aim wider so the back wheels clear the corner.
    const long = v.wheelbase > 3.2, look = 2.6 + v.wheelbase * 0.75 + speed * 0.42, wide = d => { const q = along(route, d); if (!this.shift.job.siren || d < 12 || d > route.length - 24) return q; const o = this.shift.world.map === 'pass' ? 2 : 1.75; return { ...q, x: q.x - Math.cos(q.h) * o, z: q.z + Math.sin(q.h) * o }; }, t = wide(p.d + look), dx = t.x - s[X], dz = t.z - s[Z], sh = Math.sin(s[H]), ch = Math.cos(s[H]), side = -(dx * ch - dz * sh), ahead = -(dx * sh + dz * ch), l2 = side * side + ahead * ahead;
    let steer = Math.atan(2 * v.wheelbase * side / l2) / (v.lock * RAD);
    // Speed: the bends, the stop line, and whatever is in front.
    const left = Math.hypot(stop.x - s[X], stop.z - s[Z]), mid = (v.front - v.rear) / 2, rest = project(route, stop.x, stop.z, route.length, 20).d - p.d - mid;
    let want = Math.min(this.shift.world.limit / 3.6 * 0.92, along(route, p.d + 1.5 + speed * 1.4).limit * (long ? 0.72 : 0.92), along(route, p.d).limit * (long ? 0.72 : 0.95)) * this.pace;
    want = Math.min(want, Math.sqrt(Math.max(0, 2 * 1.5 * (rest - 0.1))) + (rest > 0.4 ? 0.35 : 0)); if (rest < 0.25) want = 0;
    const obs = sim.obs, half = v.halfW + 0.3; let gap = 60, lead = 0;
    for (let i = 0; i < sim.nObs; i++) { const o = i * 6, far = Math.hypot(obs[o] - s[X], obs[o + 1] - s[Z]); if (far > 46 + obs[o + 2] + obs[o + 3]) continue; const mover = i >= sim.nObs - sim.nMover;
      const ca = Math.cos(obs[o + 4]), sa = Math.sin(obs[o + 4]), pad = mover ? half : v.halfW + 0.08;
      for (let d = v.front; d < Math.min(gap, 46) + v.front; d += 0.7) { const q = wide(p.d + d); if (p.d + d > route.length) break; const ux = q.x - obs[o], uz = q.z - obs[o + 1]; if (Math.abs(ux * ca - uz * sa) < obs[o + 2] + pad && Math.abs(ux * sa + uz * ca) < obs[o + 3] + pad) { const g = Math.max(0, d - v.front - 0.5); if (g < gap) { gap = g; lead = mover ? Math.max(0, sim.movers[(i - sim.nObs + sim.nMover) * MOVER + 12] * Math.cos(obs[o + 4] - s[H])) : 0; } break; } } }
    this.why = { gap: +gap.toFixed(1), lead: +lead.toFixed(1), rest: +rest.toFixed(1), off: +p.off.toFixed(1) };
    if (gap < 50) want = Math.min(want, Math.max(0, lead * 0.9 + (gap - 2.2) * 0.42)); if (gap < 1.2) want = 0;
    // Look where the body will really go for the next couple of seconds, and give way to anyone there.
    // Pulling out from the kerb: wait for a gap in the lane first, but not for ever.
    if (p.d < 3 && speed < 0.4) { this.patience = (this.patience ?? 0) + 1; const pushy = this.patience > 1900; for (let i = sim.nObs - sim.nMover; i < sim.nObs && !pushy; i++) { const o = i * 6, dx2 = obs[o] - s[X], dz2 = obs[o + 1] - s[Z], on = -(dx2 * sh + dz2 * ch), across = dx2 * ch - dz2 * sh; if (Math.cos(obs[o + 4] - s[H]) > 0.7 && Math.abs(across) < 4.2 && on > -13 - v.rear && on < v.front + 5) { this.stuck = 0; return [0, 0, 1]; } } } else if (p.d > 8) this.patience = 0;
    const bend = Math.tan(s[STEER]) / v.wheelbase; let x = s[X], z = s[Z], h = s[H], swing = 60; const near = []; for (let i = sim.nObs - sim.nMover; i < sim.nObs; i++) { const o = i * 6; if (Math.hypot(obs[o] - x, obs[o + 1] - z) < 24) near.push(i); }
    if (near.length && speed > 0.05) for (let d = 0.6; d < 2 + speed * 1.7 && swing === 60; d += 0.6) { x -= Math.sin(h) * 0.6; z -= Math.cos(h) * 0.6; h += bend * 0.6; for (const i of near) { const o = i * 6, m = (i - sim.nObs + sim.nMover) * MOVER, ahead = sim.movers[m + 12] * d / Math.max(speed, 1), ox = obs[o] - Math.sin(obs[o + 4]) * ahead, oz = obs[o + 1] - Math.cos(obs[o + 4]) * ahead; if (touch(x - Math.sin(h) * mid, z - Math.cos(h) * mid, v.halfW + 0.12, (v.front + v.rear) / 2 + 0.15, h, ox, oz, obs[o + 2], obs[o + 3], obs[o + 4])) { swing = d; break; } } }
    if (swing < 60) want = Math.min(want, Math.max(0, (swing - 1.2) * 0.5));
    const climb = 9.81 * s[SLOPE] / v.accel, err = want - speed; let th = 0, br = 0;
    if (want < 0.05 && speed < 0.4) br = 1; else if (err > -0.15) th = Math.min(1, Math.max(0, err * 0.7 + climb + 0.12)); else br = Math.min(1, -err * 0.28);
    // Nudged something? Do what anyone does: back off a little and go again.
this.stuck = Math.abs(speed) < 0.06 && !this.back ? (this.stuck ?? 0) + (th > 0.2 ? 4 : 1) : 0; if (this.stuck > 640) { this.back = 190; this.stuck = 0; } if (this.back > 0) { this.back--; return [Math.max(-1, Math.min(1, -steer)), sim.gap(1) > 0.4 ? -0.6 : 0, 0]; }
    if (speed < -0.02) { th = Math.max(th, 0.5); }
    return [Math.max(-1, Math.min(1, steer)), th, br];
  }
}

function touch(x, z, hx, hz, h, ox, oz, ow, ol, oh) {
  const ax = (dx, dz, a, w, l, b, w2, l2) => { const c = Math.cos(a), n = Math.sin(a), k = Math.abs(Math.cos(a - b)), q = Math.abs(Math.sin(a - b)); return Math.abs(dx * c - dz * n) < w + w2 * k + l2 * q && Math.abs(dx * n + dz * c) < l + w2 * q + l2 * k; };
  return ax(ox - x, oz - z, h, hx, hz, oh, ow, ol) && ax(x - ox, z - oz, oh, ow, ol, h, hx, hz);
}
