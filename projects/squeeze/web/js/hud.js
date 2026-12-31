// Instrument cluster: speed and revs, a street radar with parking sensors, and a map of your dents.
import { X, Z, H, V, STEER, MOVER } from './core.js';
const TAU = Math.PI * 2, START = Math.PI * 0.78, SWEEP = Math.PI * 1.44;

export class Hud {
  constructor(gauge, radar) { this.g = this.fit(gauge); this.r = this.fit(radar); this.speed = this.revs = 0; }
  fit(c) { const d = Math.min(devicePixelRatio || 1, 2), s = 150; c.width = c.height = s * d; const g = c.getContext('2d'); g.scale(d, d); return g; }
  draw(sim, built, goal, dents, throttle, front, rear, dt, route = null) {
    this.top = built.map ? 100 : 40; this.wide = built.map ? 1.5 : 5.6; this.limit = built.limit ?? 20;
    const s = sim.s, k = 1 - Math.exp(-dt * 12); this.speed += (Math.abs(s[V]) * 3.6 - this.speed) * k; this.revs += (0.12 + Math.abs(throttle) * 0.5 + (Math.abs(s[V]) * 3.6 % 14) / 14 * 0.32 - this.revs) * k;
    this.dial(); this.scan(sim, built, goal, dents, front, rear, route);
  }
  dial() {
    const g = this.g, c = 75; g.clearRect(0, 0, 150, 150); g.lineCap = 'butt';
    const arc = (r, a, b, w, col) => { g.beginPath(); g.arc(c, c, r, a, b); g.lineWidth = w; g.strokeStyle = col; g.stroke(); };
    arc(66, START, START + SWEEP, 9, '#ffffff24'); arc(66, START, START + SWEEP * Math.min(1, this.speed / this.top), 9, this.speed > this.limit + 3 ? '#ff6a5c' : '#5aa2ff');
    arc(55, START, START + SWEEP, 3, '#ffffff24'); arc(55, START, START + SWEEP * Math.min(1, this.revs), 3, '#ffd34d');
    g.fillStyle = '#fff'; g.font = '600 13px Overpass, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
    for (let i = 0; i <= 4; i++) { const a = START + SWEEP * i / 4; g.fillText(i * this.top / 4, c + Math.cos(a) * 43, c + Math.sin(a) * 43); }
  }
  scan(sim, built, goal, dents, front, rear, route) {
    const g = this.r, s = sim.s, v = built.vehicle, c = 75, R = 70, k = this.wide, far = R / k + 2, mid = (v.front - v.rear) / 2, obs = sim.obs;
    g.clearRect(0, 0, 150, 150); g.save(); g.beginPath(); g.arc(c, c, R, 0, TAU); g.clip(); g.fillStyle = '#ffffff12'; g.fillRect(0, 0, 150, 150);
    g.strokeStyle = '#ffffff20'; g.lineWidth = 1; for (const r of [24, 47]) { g.beginPath(); g.arc(c, c, r, 0, TAU); g.stroke(); }
    // Turn the street around the car so ahead is always up.
    g.translate(c, c); g.scale(k, k); g.rotate(s[H]); g.translate(-(s[X] - Math.sin(s[H]) * mid), -(s[Z] - Math.cos(s[H]) * mid));
    const block = (x, z, hx, hz, a, col) => { g.save(); g.translate(x, z); g.rotate(-a); g.fillStyle = col; g.fillRect(-hx, -hz, hx * 2, hz * 2); g.restore(); };
    if (built.map === 'town') for (const r of built.roads) block(r.x, r.z, r.w / 2, r.l / 2, 0, '#ffffff1c');
    if (built.map === 'pass') { g.beginPath(); for (const p of built.road) g.lineTo(p.x, p.z); g.strokeStyle = '#ffffff30'; g.lineWidth = 10; g.stroke(); }
    if (route) { g.beginPath(); for (const p of route.pts) if (Math.hypot(p[0] - s[X], p[1] - s[Z]) < far * 1.6) g.lineTo(p[0], p[1]); g.strokeStyle = '#3f8cff'; g.lineWidth = 3; g.lineJoin = 'round'; g.stroke(); }
    const [bx, bz, bw, bl, ba] = built.bay; block(bx, bz, bw, bl, ba, '#3f8cff');
    const still = sim.nObs - sim.nMover; for (let i = 0; i < sim.nObs; i++) { const o = i * 6; if (Math.hypot(obs[o] - s[X], obs[o + 1] - s[Z]) - Math.min(Math.max(obs[o + 2], obs[o + 3]), 30) < far && !(built.map && i < still && ['lamp', 'tree', 'bench'].includes(built.things[i].t))) block(obs[o], obs[o + 1], obs[o + 2], obs[o + 3], obs[o + 4], i < still ? '#c9ccd4' : sim.movers[(i - still) * MOVER + 13] ? '#ff6a5c' : '#ffd34d'); }
    g.restore(); g.save(); g.translate(c, c);
    // Parking sensors, as arcs at both bumpers.
    if (!built.map || Math.abs(s[V]) < 3) for (const [gap, a] of [[front, -Math.PI / 2], [rear, Math.PI / 2]]) for (let i = 0; i < 3; i++) if (gap < [0.35, 0.8, 1.5][i]) { g.beginPath(); g.arc(0, 0, 21 + i * 5, a - 0.5, a + 0.5); g.lineWidth = 3.2; g.strokeStyle = gap < 0.35 ? '#ff6a5c' : '#ffd34d'; g.stroke(); }
    const w = v.halfW * k, l = (v.front + v.rear) / 2 * k; g.fillStyle = '#fff'; g.beginPath(); g.roundRect(-w, -l, w * 2, l * 2, 3); g.fill(); g.fillStyle = '#1d2230'; g.fillRect(-w * 0.72, -l * 0.42, w * 1.44, l * 0.24); g.fillRect(-w * 0.72, l * 0.62, w * 1.44, l * 0.14);
    for (const d of dents) { g.beginPath(); g.arc(d.x * w, d.z * l, 1.6 + d.k * 2.6, 0, TAU); g.fillStyle = '#e5382a'; g.fill(); }
    if (Math.abs(s[STEER]) > 0.02 && Math.abs(s[V]) > 0.05 && !built.map) { const T = v.wheelbase / Math.tan(s[STEER]) * k, dir = Math.sign(s[V]); g.setLineDash([3, 3]); g.strokeStyle = '#ffffffb0'; g.lineWidth = 1.5; g.beginPath(); const y0 = mid * k; for (let i = 0; i <= 12; i++) { const a = i / 12 * 48 / T * dir, x = -T + T * Math.cos(a), y = y0 - T * Math.sin(a); g[i ? 'lineTo' : 'moveTo'](x, y); } g.stroke(); }
    g.restore();
  }
}
