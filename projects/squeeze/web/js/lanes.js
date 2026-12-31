// Lanes: smooth paths that traffic, the sat-nav and the test driver all follow.
const hyp = Math.hypot;

// Round the corners of a line. `radius(i, turn)` gives the bend for corner i; turn > 0 is to the right.
export function fillet(p, closed, radius) {
  const n = p.length, out = [];
  for (let i = 0; i < n; i++) {
    if (!closed && (i === 0 || i === n - 1)) { out.push(p[i]); continue; }
    const a = p[(i + n - 1) % n], b = p[i], c = p[(i + 1) % n], la = hyp(b[0] - a[0], b[1] - a[1]), lc = hyp(c[0] - b[0], c[1] - b[1]);
    const u = [(b[0] - a[0]) / la, (b[1] - a[1]) / la], v = [(c[0] - b[0]) / lc, (c[1] - b[1]) / lc], cross = u[0] * v[1] - u[1] * v[0], turn = Math.atan2(cross, u[0] * v[0] + u[1] * v[1]);
    if (Math.abs(turn) < 0.02) { out.push(b); continue; }
    const half = Math.tan(Math.abs(turn) / 2), cut = Math.min(radius(i, turn) * half, la * 0.49, lc * 0.49), r = cut / half, s = Math.sign(turn), steps = Math.max(3, Math.ceil(Math.abs(turn) * r / 1.6));
    const from = [b[0] - u[0] * cut, b[1] - u[1] * cut], o = [from[0] - u[1] * r * s, from[1] + u[0] * r * s];
    for (let k = 0; k <= steps; k++) { const t = turn * k / steps, dx = from[0] - o[0], dz = from[1] - o[1]; out.push([o[0] + dx * Math.cos(t) - dz * Math.sin(t), o[1] + dx * Math.sin(t) + dz * Math.cos(t)]); }
  }
  return out;
}

// Even spacing, distance from the start, and a safe speed from how hard each place bends.
export function survey(p, closed, top, gap = 3) {
  const q = closed ? [...p, p[0]] : p, at = [0]; for (let i = 1; i < q.length; i++) at.push(at[i - 1] + hyp(q[i][0] - q[i - 1][0], q[i][1] - q[i - 1][1]));
  const length = at.at(-1), n = Math.max(2, Math.round(length / gap)), pts = []; let k = 0;
  for (let i = 0; i <= n; i++) { const d = length * i / n; while (k < q.length - 2 && at[k + 1] < d) k++; const t = (d - at[k]) / Math.max(1e-6, at[k + 1] - at[k]); pts.push([q[k][0] + (q[k + 1][0] - q[k][0]) * t, q[k][1] + (q[k + 1][1] - q[k][1]) * t, d, top]); }
  const m = pts.length - 1, get = i => closed ? pts[((i % m) + m) % m] : pts[Math.max(0, Math.min(m, i))];
  for (let i = 0; i <= m; i++) { const a = get(i - 1), b = get(i), c = get(i + 1), h1 = Math.atan2(b[0] - a[0], b[1] - a[1]), h2 = Math.atan2(c[0] - b[0], c[1] - b[1]), bend = a === b || b === c ? 0 : Math.abs(Math.atan2(Math.sin(h2 - h1), Math.cos(h2 - h1))) / (length / n); pts[i][3] = Math.min(top, Math.sqrt(2.3 / Math.max(bend, 1e-4))); }
  // Brake in time: never faster than what still allows the next slow place.
  for (let pass = 0; pass < 2; pass++) for (let i = m - 1; i >= 0; i--) pts[i][3] = Math.min(pts[i][3], Math.sqrt(pts[i + 1][3] ** 2 + 2 * 1.9 * length / n), closed && i === 0 ? Infinity : Infinity);
  if (closed) { pts[m][3] = pts[0][3]; for (let i = m - 1; i >= 0; i--) pts[i][3] = Math.min(pts[i][3], Math.sqrt(pts[i + 1][3] ** 2 + 2 * 1.9 * length / n)); }
  return { pts, length, closed };
}

export const along = (lane, d) => {
  const { pts, length, closed } = lane; if (closed) d = ((d % length) + length) % length; else d = Math.max(0, Math.min(length, d));
  const step = length / (pts.length - 1), i = Math.min(pts.length - 2, Math.floor(d / step)), t = d / step - i, a = pts[i], b = pts[i + 1];
  return { x: a[0] + (b[0] - a[0]) * t, z: a[1] + (b[1] - a[1]) * t, h: Math.atan2(a[0] - b[0], a[1] - b[1]), limit: Math.min(a[3], b[3]) };
};

// Closest place on a lane; `hint` keeps the search local, so a road that doubles back is not confused.
export function project(lane, x, z, hint = null, reach = 40) {
  const { pts, length } = lane, step = length / (pts.length - 1); let lo = 0, hi = pts.length - 2, best = { d: 0, off: Infinity };
  if (hint !== null) { lo = Math.max(0, Math.floor((hint - reach) / step)); hi = Math.min(hi, Math.ceil((hint + reach) / step)); }
  for (let i = lo; i <= hi; i++) { const a = pts[i], b = pts[i + 1], dx = b[0] - a[0], dz = b[1] - a[1], t = Math.max(0, Math.min(1, ((x - a[0]) * dx + (z - a[1]) * dz) / (dx * dx + dz * dz))), off = hyp(a[0] + dx * t - x, a[1] + dz * t - z); if (off < best.off) best = { d: a[2] + step * t, off }; }
  return best;
}

// Collects lanes and the vehicles on them in the flat layout the core reads.
export class Traffic {
  constructor() { this.lanes = []; this.list = []; }
  lane(survey) { const first = this.lanes.length / 4; for (const p of survey.pts) this.lanes.push(...p); return { ...survey, first, count: survey.pts.length }; }
  add(lane, { speed, at, wheelbase, foot = 0, tow = 0, towGap = 0, rejoin = 0 }) { this.list.push({ lane, row: o => [lane.first, lane.count, lane.closed ? 1 : 0, lane.length, speed, at, wheelbase, o, tow, towGap, foot, 0, speed * 0.6, 0, rejoin, 0] }); return this.list.length; }
  movers(firstObstacle) { return this.list.map((m, i) => m.row(firstObstacle + i)); }
}
