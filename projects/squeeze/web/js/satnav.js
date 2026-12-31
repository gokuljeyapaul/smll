// The sat-nav: one map drawer for the screen on the dashboard and the full map you can tap.
import { X, Z, H } from './core.js';

const DAY = { land: '#e4e8dc', block: '#d3d9c8', park: '#b9d3a4', road: '#ffffff', edge: '#b8bdb0', ink: '#1d2230' }, NIGHT = { land: '#1d2636', block: '#27324a', park: '#24453a', road: '#56627c', edge: '#141b28', ink: '#ffffff' };
export const BLUE = '#1c62c4', GO = '#c22f24';

export class SatNav {
  constructor(canvas) { this.c = canvas; this.g = canvas.getContext('2d'); }
  size() { const c = this.c, d = Math.min(devicePixelRatio || 1, 2), w = c.clientWidth, h = c.clientHeight; if (!w || !h) return false; if (c.width !== Math.round(w * d) || c.height !== Math.round(h * d)) { c.width = Math.round(w * d); c.height = Math.round(h * d); } this.g.setTransform(d, 0, 0, d, 0, 0); this.w = w; this.h = h; return true; }
  // Follow the car with the way ahead up, or fit the whole place in with north up.
  frame(built, s, whole) {
    if (!whole) { const k = 0.62; this.view = { k, a: s[H], x: s[X], z: s[Z], ox: this.w / 2, oy: this.h * 0.7 }; return; }
    const b = built.ring ? { l: built.ring.cx - built.ring.ex / 2, r: built.ring.cx + built.ring.ex / 2, t: built.ring.cz - built.ring.ez / 2, b: built.ring.cz + built.ring.ez / 2 } : built.road.reduce((b, p) => ({ l: Math.min(b.l, p.x), r: Math.max(b.r, p.x), t: Math.min(b.t, p.z), b: Math.max(b.b, p.z) }), { l: 1e9, r: -1e9, t: 1e9, b: -1e9 });
    // A tall screen turns the map on its side to use the room.
    const a = (this.w > this.h) === (b.r - b.l > b.b - b.t) ? 0 : Math.PI / 2, W = a ? b.b - b.t : b.r - b.l, D = a ? b.r - b.l : b.b - b.t; this.view = { k: Math.min((this.w - 56) / W, (this.h - 56) / D), a, x: (b.l + b.r) / 2, z: (b.t + b.b) / 2, ox: this.w / 2, oy: this.h / 2 };
  }
  to(x, z) { const v = this.view, c = Math.cos(v.a), n = Math.sin(v.a), dx = (x - v.x) * v.k, dz = (z - v.z) * v.k; return [v.ox + dx * c - dz * n, v.oy + dx * n + dz * c]; }
  from(px, py) { const v = this.view, c = Math.cos(v.a), n = Math.sin(v.a), dx = (px - v.ox) / v.k, dy = (py - v.oy) / v.k; return [v.x + dx * c + dy * n, v.z - dx * n + dy * c]; }
  draw({ built, s, route, at = 0, target, night, whole = false, names = null, places = [] }) {
    if (!this.size()) return; this.frame(built, s, whole); const g = this.g, k = this.view.k, P = night ? NIGHT : DAY, path = pts => { g.beginPath(); for (const [x, z] of pts) g.lineTo(...this.to(x, z)); };
    g.fillStyle = P.land; g.fillRect(0, 0, this.w, this.h); g.lineJoin = g.lineCap = 'round';
    if (built.blocks) {
      for (const a of built.blocks) { path([[a.l, a.t], [a.r, a.t], [a.r, a.b], [a.l, a.b]]); g.closePath(); g.fillStyle = a.kind === 'park' ? P.park : P.block; g.fill(); }
      for (const [w, col] of [[14, P.edge], [11, P.road]]) for (const r of built.roads) { const e = r.along === 'z' ? [[r.x, r.z - r.l / 2 + 6], [r.x, r.z + r.l / 2 - 6]] : [[r.x - r.w / 2 + 6, r.z], [r.x + r.w / 2 - 6, r.z]]; path(e); g.lineWidth = Math.max(w * k, w > 11 ? 6 : 4); g.strokeStyle = col; g.stroke(); }
    } else for (const [w, col] of [[13, P.edge], [10, P.road]]) { path(built.road.map(p => [p.x, p.z])); g.lineWidth = Math.max(w * k, w > 10 ? 8 : 5); g.strokeStyle = col; g.stroke(); }
    if (route) { path([[s[X], s[Z]], ...route.pts.filter(p => p[2] > at)]); g.lineWidth = Math.max(6 * k, 5); g.strokeStyle = night ? '#5aa2ff' : BLUE; g.stroke(); }
    if (whole) for (const q of places) { g.beginPath(); g.arc(...this.to(q.x, q.z), 3.5, 0, 7); g.fillStyle = night ? '#5aa2ff' : BLUE; g.fill(); }
    if (whole && names) { g.font = `600 ${this.w < 500 ? 12 : 15}px Overpass, sans-serif`; g.textAlign = 'center'; g.textBaseline = 'middle'; for (const n of names) { const [x, y] = this.to(n.x, n.z); g.lineWidth = 4; g.strokeStyle = P.land; n.text.split(' ').forEach((t, i, l) => { const o = y + (i - (l.length - 1) / 2) * 16, e = built.blocks ? x : x + 26; g.textAlign = built.blocks ? 'center' : 'left'; g.strokeText(t, e, o); g.fillStyle = P.ink; g.fillText(t, e, o); }); } }
    // Where you are going: a pin, held at the edge while it is out of sight.
    if (target) { let [x, y] = this.to(target.x, target.z); if (!whole) { x = Math.max(16, Math.min(this.w - 16, x)); y = Math.max(34, Math.min(this.h - 6, y)); } g.beginPath(); g.moveTo(x, y); g.bezierCurveTo(x - 4, y - 9, x - 11, y - 12, x - 11, y - 20); g.arc(x, y - 20, 11, Math.PI, 0); g.bezierCurveTo(x + 11, y - 12, x + 4, y - 9, x, y); g.fillStyle = GO; g.fill(); g.lineWidth = 2; g.strokeStyle = '#fff'; g.stroke(); g.beginPath(); g.arc(x, y - 20, 4, 0, 7); g.fillStyle = '#fff'; g.fill(); }
    const [cx, cy] = this.to(s[X], s[Z]); g.save(); g.translate(cx, cy); g.rotate(this.view.a - s[H]); g.beginPath(); g.moveTo(0, -12); g.lineTo(9, 9); g.lineTo(0, 4); g.lineTo(-9, 9); g.closePath(); g.fillStyle = '#ffd34d'; g.strokeStyle = '#1d2230'; g.lineWidth = 2.5; g.stroke(); g.fill(); g.restore();
  }
}
