// Road manners. Twelve points on the licence, and what each bad habit costs.
import { X, Z, H, V, STEER } from './core.js';
import { along, project } from './lanes.js';

export const LICENCE = 12;
// `after` is how long it may go on before it counts, `again` how long until it counts again.
export const OFFENCES = {
  speed: { points: 2, fine: 40, after: 1.6, again: 5 }, race: { points: 4, fine: 100, after: 0.8, again: 5 },
  side: { points: 3, fine: 60, after: 3, again: 5 }, walk: { points: 3, fine: 80, after: 0.5, again: 4 },
  weave: { points: 2, fine: 40, after: 0, again: 6 }, scuff: { points: 1, fine: 20, after: 0, again: 4 }, crash: { points: 3, fine: 90, after: 0, again: 0 },
};

export class Law {
  constructor(world, siren) { this.w = world; this.siren = siren; this.points = LICENCE; this.offences = []; this.held = {}; this.turns = []; this.lean = 0; this.t = 0; if (world.map === 'town') { this.xs = world.roads.filter(r => r.along === 'z'); this.zs = world.roads.filter(r => r.along === 'x'); } }
  book(kind) { const o = OFFENCES[kind], last = this.offences.findLast(p => p.kind === kind); if (last && this.t - last.t < o.again) return false; this.offences.push({ kind, t: this.t, points: o.points, fine: o.fine }); this.points = Math.max(0, this.points - o.points); return true; }
  // Metres to the right of the middle of the road, seen from the wheel; null at junctions and when turning across.
  side(x, z, h) {
    const w = this.w; let mx, mz, a;
    if (w.centre) { const p = project(w.centre, x, z, this.hint ?? null, 30); this.hint = p.off > 14 ? null : p.d; if (p.off > w.road[0].half + 1) return null; const q = along(w.centre, p.d); mx = q.x; mz = q.z; a = q.h; }
    else { const v = this.xs.find(r => Math.abs(x - r.x) < r.w / 2 + 0.5), u = this.zs?.find(r => Math.abs(z - r.z) < r.l / 2 + 0.5); if (!v === !u) return null; const near = v ? this.zs.some(r => Math.abs(z - r.z) < 13) : this.xs.some(r => Math.abs(x - r.x) < 13); if (near) return null; mx = v ? v.x : x; mz = v ? z : u.z; a = v ? 0 : Math.PI / 2; }
    const same = Math.cos(h - a); if (Math.abs(same) < 0.85) return null; const right = (x - mx) * Math.cos(a) - (z - mz) * Math.sin(a); return same > 0 ? right : -right;
  }
  // Watch one step of driving; returns the kinds of offence it just wrote down.
  watch(s, dt, wheelbase) {
    const v = s[V], kmh = v * 3.6, mid = (s[11] - s[12]) / 2, x = s[X] - Math.sin(s[H]) * mid, z = s[Z] - Math.cos(s[H]) * mid, out = [], L = this.w.limit, spare = this.siren ? 25 : 0; this.t += dt;
    const side = v > 2 ? this.side(x, z, s[H]) : null, on = { race: kmh > L + 28 + spare, speed: kmh > L + 7 + spare && kmh <= L + 28 + spare, side: !this.siren && side !== null && side < -0.5, walk: Math.abs(v) > 1 && !!this.w.walks?.some(a => x > a.l && x < a.r && z > a.t && z < a.b) };
    this.wrong = on.side; for (const k in on) { this.held[k] = on[k] ? (this.held[k] ?? 0) + dt : 0; if (this.held[k] > OFFENCES[k].after && this.book(k)) out.push(k); }
    // Weaving: the car thrown hard one way and then the other, again and again.
    const pull = v * v * Math.tan(s[STEER]) / wheelbase, to = pull > 2.4 ? 1 : pull < -2.4 ? -1 : 0; if (to && to !== this.lean) { this.lean = to; this.turns.push(this.t); this.turns = this.turns.filter(t => this.t - t < 5); if (this.turns.length >= 4) { this.turns = []; if (this.book('weave')) out.push('weave'); } }
    return out;
  }
  get fines() { return this.offences.reduce((n, o) => n + o.fine, 0); }
}
