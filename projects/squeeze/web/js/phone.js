// A phone clipped to the dashboard, running navigation: a tilted live map, the next turn, and when you get there.
import * as THREE from '../vendor/three.module.min.js';
import { X, Z, H } from './core.js';
import { COPY } from './copy.js';

const W = 420, T = 860, HORIZON = 205, FLAT = 640, FAR = 520;
const LIGHT = { sky: '#cfe3f3', land: '#eef0ea', block: '#e1e5dc', park: '#c4e3b4', road: '#ffffff', edge: '#c3cad3', wall: '#d3d6da', roof: '#eceef0', route: '#2d6df6', rim: '#1746b0', sheet: '#ffffff', ink: '#1d2230', soft: '#5b6270', good: '#137a43', bar: '#0b6b4a' };
const DARK = { sky: '#141c2c', land: '#202a3a', block: '#2a3649', park: '#25493c', road: '#5d6b85', edge: '#172030', wall: '#35425a', roof: '#44536e', route: '#5aa2ff', rim: '#1c4f9f', sheet: '#1b2331', ink: '#ffffff', soft: '#b4bccb', good: '#6fdc9f', bar: '#0b5a40' };
const ARROW = { left: 'M36 42V26a10 10 0 0 0-10-10H8M18 6 8 16l10 10', right: 'M12 42V26a10 10 0 0 1 10-10h18M30 6l10 10-10 10', hairleft: 'M38 44V20a12 12 0 0 0-24 0v18M4 28l10 10 10-10', hairright: 'M10 44V20a12 12 0 0 1 24 0v18M44 28 34 38 24 28', stop: 'M24 42V8M10 22 24 8l14 14' };

// A slab with round corners, its face at z = 0.
const slab = (w, h, r, deep) => { const s = new THREE.Shape(), a = w / 2, b = h / 2; s.moveTo(-a + r, -b); s.lineTo(a - r, -b); s.quadraticCurveTo(a, -b, a, -b + r); s.lineTo(a, b - r); s.quadraticCurveTo(a, b, a - r, b); s.lineTo(-a + r, b); s.quadraticCurveTo(-a, b, -a, b - r); s.lineTo(-a, -b + r); s.quadraticCurveTo(-a, -b, -a + r, -b); return new THREE.ExtrudeGeometry(s, { depth: deep, bevelSize: 0.0012, bevelThickness: 0.0012, bevelSegments: 2, curveSegments: 8 }).translate(0, 0, -deep); };

export class Phone {
  constructor() {
    this.canvas = document.createElement('canvas'); this.canvas.width = W; this.canvas.height = T; this.g = this.canvas.getContext('2d'); this.paths = Object.fromEntries(Object.entries(ARROW).map(([k, d]) => [k, new Path2D(d)])); this.says = '';
    const map = this.map = new THREE.CanvasTexture(this.canvas); map.colorSpace = THREE.SRGBColorSpace; map.anisotropy = 4;
    const g = this.group = new THREE.Group(), dark = new THREE.MeshStandardMaterial({ color: '#15171b', roughness: 0.35, metalness: 0.4 }), h = 0.2, w = h * W / T; this.high = h;
    const body = new THREE.Mesh(slab(w + 0.006, h + 0.006, 0.013, 0.008), dark), screen = this.screen = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map, toneMapped: false, alphaTest: 0.5 })); screen.position.z = 0.0018;
    const clip = new THREE.Mesh(slab(0.05, 0.05, 0.008, 0.012), dark), stem = new THREE.Mesh(new THREE.CylinderGeometry(0.006, 0.009, 0.16, 12), dark); clip.position.z = -0.009; stem.position.set(0, -0.06, -0.045); stem.rotation.x = 0.5; g.add(body, screen, clip, stem);
  }
  // Where the phone sits depends on how much the windscreen shows: beside the wheel, always in sight.
  seat(eye, fov, aspect, low = false) { const far = 0.5, half = Math.tan(fov * Math.PI / 360) * far, [x, y, k] = aspect <= 1 ? [0.68, 0.08, 0.86] : low ? [0.42, -0.17, 1.12] : [0.75, -0.41, 0.86]; this.group.scale.setScalar(k); this.group.position.set(eye.x + half * aspect * x, eye.y + half * y - Math.tan(aspect > 1 ? 0.07 : 0.2) * far, eye.z - far); this.group.rotation.set(-0.1, aspect > 1 && !low ? -0.42 : -0.2, 0); }
  onScreen(cam, w, h) { this.screen.updateWorldMatrix(true, false); const p = this.screen.getWorldPosition(new THREE.Vector3()).project(cam); return { x: (p.x + 1) / 2 * w, y: (1 - p.y) / 2 * h }; }
  hit(cam, x, y, w, h) { const a = this.screen.geometry.parameters, inv = this.screen.matrixWorld.clone().invert(), ray = new THREE.Raycaster(); ray.setFromCamera(new THREE.Vector2(x / w * 2 - 1, 1 - y / h * 2), cam); const r = ray.ray.applyMatrix4(inv), t = -r.origin.z / r.direction.z; return t > 0 && Math.abs(r.origin.x + r.direction.x * t) < a.width * 0.6 && Math.abs(r.origin.y + r.direction.y * t) < a.height * 0.56; }
  // World metres to the tilted map: x across, y down the screen, up to height `up` above the ground.
  flat(x, z) { const dx = (x - this.x) * this.k, dz = (z - this.z) * this.k; return [dx * this.c - dz * this.n, dx * this.n + dz * this.c]; }
  lift([u, v], up = 0) { const f = FAR / (FAR - v); return [W / 2 + u * f, HORIZON + (FLAT - HORIZON) * f - up * this.k * 0.8 * f]; }
  // Cut a shape off just behind the car, then draw what is left.
  shape(pts, fill) {
    const q = pts.map(p => this.flat(...p)), out = [], cut = 190; for (let i = 0; i < q.length; i++) { const a = q[i], b = q[(i + 1) % q.length]; if (a[1] <= cut) out.push(a); if ((a[1] <= cut) !== (b[1] <= cut)) { const t = (cut - a[1]) / (b[1] - a[1]); out.push([a[0] + (b[0] - a[0]) * t, cut]); } }
    if (out.length < 3 || Math.min(...out.map(p => p[1])) > cut - 1) return; const g = this.g; g.beginPath(); for (const p of out) g.lineTo(...this.lift(p)); g.closePath(); g.fillStyle = fill; g.fill();
  }
  ribbon(pts, wide, fill) { const l = [], r = []; pts.forEach((p, i) => { const a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)], dx = b[0] - a[0], dz = b[1] - a[1], m = Math.hypot(dx, dz) || 1; l.push([p[0] - dz / m * wide, p[1] + dx / m * wide]); r.push([p[0] + dz / m * wide, p[1] - dx / m * wide]); }); for (let i = 0; i + 1 < pts.length; i++) this.shape([l[i], l[i + 1], r[i + 1], r[i]], fill); }
  draw({ built, s, route, at, next, target, night, place, onto, left, secs }) {
    const g = this.g, P = night ? DARK : LIGHT; this.x = s[X]; this.z = s[Z]; this.k = 4.6; this.c = Math.cos(s[H]); this.n = Math.sin(s[H]); g.clearRect(0, 0, W, T); g.save(); g.beginPath(); g.roundRect(0, 0, W, T, 48); g.clip(); g.fillStyle = P.land; g.fillRect(0, 0, W, T);
    const close = (x, z, r = 0) => Math.hypot(x - s[X], z - s[Z]) < 330 + r;
    if (built.blocks) {
      for (const r of built.roads) this.shape([[r.x - r.w / 2, r.z - r.l / 2], [r.x + r.w / 2, r.z - r.l / 2], [r.x + r.w / 2, r.z + r.l / 2], [r.x - r.w / 2, r.z + r.l / 2]], P.edge);
      for (const r of built.roads) this.shape([[r.x - r.w / 2 + 0.7, r.z - r.l / 2 + 0.7], [r.x + r.w / 2 - 0.7, r.z - r.l / 2 + 0.7], [r.x + r.w / 2 - 0.7, r.z + r.l / 2 - 0.7], [r.x - r.w / 2 + 0.7, r.z + r.l / 2 - 0.7]], P.road);
      for (const a of built.blocks) this.shape([[a.l, a.t], [a.r, a.t], [a.r, a.b], [a.l, a.b]], a.kind === 'park' ? P.park : P.block);
    } else { const near = built.road.filter((p, i) => i % 2 === 0 && close(p.x, p.z)).map(p => [p.x, p.z]); let run = []; const runs = [run]; near.forEach((p, i) => { if (i && Math.hypot(p[0] - near[i - 1][0], p[1] - near[i - 1][1]) > 30) runs.push(run = []); run.push(p); }); for (const q of runs) this.ribbon(q, 6, P.edge); for (const q of runs) this.ribbon(q, 5.2, P.road); }
    if (route) { const pts = [[s[X], s[Z]]]; for (const p of route.pts) if (p[2] > at + 1 && p[2] < at + 380 && Math.hypot(p[0] - pts.at(-1)[0], p[1] - pts.at(-1)[1]) > 3) pts.push([p[0], p[1]]); this.ribbon(pts, 2.9, P.rim); this.ribbon(pts, 2.1, P.route); }
    // Buildings stand up from the map, far ones first.
    const rows = built.things.filter(t => t.t === 'building' && close(t.x, t.z)).map(t => ({ t, d: this.flat(t.x, t.z)[1] })).filter(o => o.d < 40).sort((a, b) => a.d - b.d); g.globalAlpha = 0.93;
    for (const { t } of rows) { const q = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([a, b]) => this.flat(t.x + a * t.w / 2, t.z + b * t.l / 2)); if (q.some(p => p[1] > 185)) continue; const lo = q.map(p => this.lift(p)), hi = q.map(p => this.lift(p, Math.min(t.h ?? 8, 26) * 0.55)); g.fillStyle = P.wall; for (let i = 0; i < 4; i++) { const j = (i + 1) % 4; g.beginPath(); g.lineTo(...lo[i]); g.lineTo(...lo[j]); g.lineTo(...hi[j]); g.lineTo(...hi[i]); g.fill(); } g.fillStyle = P.roof; g.beginPath(); for (const p of hi) g.lineTo(...p); g.fill(); }
    g.globalAlpha = 1; const haze = g.createLinearGradient(0, HORIZON - 40, 0, HORIZON + 110); haze.addColorStop(0, P.sky); haze.addColorStop(1, P.sky + '00'); g.fillStyle = haze; g.fillRect(0, 0, W, HORIZON + 110);
    if (target) { const q = this.flat(target.x, target.z); if (q[1] < 150) { const [x, y] = this.lift(q); if (x > 10 && x < W - 10) { g.beginPath(); g.moveTo(x, y); g.bezierCurveTo(x - 8, y - 18, x - 22, y - 26, x - 22, y - 44); g.arc(x, y - 44, 22, Math.PI, 0); g.bezierCurveTo(x + 22, y - 26, x + 8, y - 18, x, y); g.fillStyle = '#d93025'; g.fill(); g.lineWidth = 3; g.strokeStyle = '#fff'; g.stroke(); g.beginPath(); g.arc(x, y - 44, 8, 0, 7); g.fillStyle = '#fff'; g.fill(); } } }
    g.save(); g.translate(W / 2, FLAT); g.scale(1, 0.82); g.beginPath(); g.arc(0, 0, 36, 0, 7); g.fillStyle = P.route + '40'; g.fill(); g.beginPath(); g.moveTo(0, -30); g.lineTo(22, 22); g.lineTo(0, 11); g.lineTo(-22, 22); g.closePath(); g.lineWidth = 9; g.lineJoin = 'round'; g.strokeStyle = '#fff'; g.stroke(); g.fillStyle = P.route; g.fill(); g.restore();
    // The next turn.
    const font = (w, px) => { g.font = `${w} ${px}px Overpass, sans-serif`; }, fit = (t, w, px, room) => { do font(w, px); while (g.measureText(t).width > room && (px -= 2) > 14); }; g.textBaseline = 'alphabetic'; g.textAlign = 'left';
    const kind = (next.hairpin ? 'hair' : '') + next.side, dist = COPY.near(next.d); g.fillStyle = P.bar; g.beginPath(); g.roundRect(12, 40, W - 24, 154, 24); g.fill(); g.save(); g.translate(28, 66); g.scale(2, 2); g.strokeStyle = '#fff'; g.lineWidth = 6; g.lineCap = g.lineJoin = 'round'; g.stroke(this.paths[kind]); g.restore();
    g.fillStyle = '#fff'; font(800, 62); g.fillText(dist ? COPY.far(dist) : COPY.phone.now, 144, 118); fit(onto, 600, 31, W - 168); g.fillText(onto, 144, 168); this.says = COPY.phone.say(COPY.nav[kind](dist), onto);
    // When you get there.
    g.fillStyle = P.sheet; g.beginPath(); g.roundRect(0, 716, W, 170, 28); g.fill(); const when = new Date(Date.now() + secs * 1000), clock = d => `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`; g.fillStyle = P.good; font(800, 50); const min = COPY.phone.min(Math.max(1, Math.round(secs / 60))); g.fillText(min, 26, 776); const x = 26 + g.measureText(min).width + 18; g.fillStyle = P.soft; fit(`${COPY.far(left)} · ${clock(when)}`, 600, 30, W - x - 20); g.fillText(`${COPY.far(left)} · ${clock(when)}`, x, 774); g.fillStyle = P.ink; fit(place, 600, 28, W - 52); g.fillText(place, 26, 822);
    g.fillStyle = P.ink; font(600, 22); g.fillText(clock(new Date()), 26, 27); g.restore(); this.map.needsUpdate = true;
  }
}
