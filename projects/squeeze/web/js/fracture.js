// Voronoi fracture: cut a box into convex chunks, one around each of a set of random points.
export function rng(seed) { let s = (seed * 2654435761 >>> 0) || 1; return () => { s ^= s << 13; s ^= s >>> 17; s ^= s << 5; s >>>= 0; return s / 4294967296; }; }
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], mix = (a, b, t) => a.map((v, i) => v + (b[i] - v) * t);
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], minus = (a, b) => a.map((v, i) => v - b[i]);

function boxFaces([x, y, z]) {
  const p = (a, b, c) => [a * x, b * y, c * z];
  return [[p(1, -1, -1), p(1, 1, -1), p(1, 1, 1), p(1, -1, 1)], [p(-1, -1, 1), p(-1, 1, 1), p(-1, 1, -1), p(-1, -1, -1)], [p(-1, 1, -1), p(-1, 1, 1), p(1, 1, 1), p(1, 1, -1)],
    [p(-1, -1, 1), p(-1, -1, -1), p(1, -1, -1), p(1, -1, 1)], [p(-1, -1, 1), p(1, -1, 1), p(1, 1, 1), p(-1, 1, 1)], [p(1, -1, -1), p(-1, -1, -1), p(-1, 1, -1), p(1, 1, -1)]];
}
// Keep the part of a convex solid where dot(n, p) <= d, and close the hole.
function cut(faces, n, d) {
  const out = [], rim = [];
  for (const f of faces) {
    const g = [];
    f.forEach((a, i) => {
      const b = f[(i + 1) % f.length], da = dot(n, a) - d, db = dot(n, b) - d;
      if (da <= 0) g.push(a);
      if (da < 0 !== db < 0 && da !== 0 && db !== 0) { const c = mix(a, b, da / (da - db)); g.push(c); rim.push(c); } else if (da === 0) rim.push(a);
    });
    if (g.length > 2) out.push(g);
  }
  if (rim.length > 2) {
    const c = rim.reduce((s, p) => s.map((v, i) => v + p[i] / rim.length), [0, 0, 0]);
    const u = cross(n, Math.abs(n[0]) < 0.7 ? [1, 0, 0] : [0, 1, 0]), v = cross(n, u), ang = p => { const q = minus(p, c); return Math.atan2(dot(q, v), dot(q, u)); };
    const loop = rim.map(p => [ang(p), p]).sort((a, b) => a[0] - b[0]).map(x => x[1]).filter((p, i, a) => { const q = a[(i + 1) % a.length]; return Math.hypot(...minus(p, q)) > 1e-9; });
    if (loop.length > 2) out.push(loop);
  }
  return out;
}
// Cells crowd toward `focus` (in box units, -1 to 1), the way real cracks crowd the point of impact.
export function shatter(half, count, seed, focus = [0, 0, 0]) {
  const r = rng(seed), pts = Array.from({ length: count }, () => { const k = r() ** 0.6; return half.map((h, i) => { const t = r() * 2 - 1; return h * Math.max(-0.98, Math.min(0.98, focus[i] * (1 - k) + t * k)); }); });
  return pts.map((p, i) => {
    let f = boxFaces(half);
    for (let j = 0; j < pts.length && f.length; j++) if (j !== i) { const n = minus(pts[j], p); f = cut(f, n, dot(n, mix(p, pts[j], 0.5))); }
    return f;
  }).filter(f => f.length > 3 && volume(f) > 1e-9);
}
export function volume(faces) {
  let v = 0;
  for (const f of faces) for (let i = 1; i < f.length - 1; i++) v += dot(f[0], cross(f[i], f[i + 1])) / 6;
  return v;
}
export function centre(faces) { const p = faces.flat(); return p.reduce((s, q) => s.map((v, i) => v + q[i] / p.length), [0, 0, 0]); }
// Flat-shaded triangles around the chunk's own centre.
export function triangles(faces, c) {
  const pos = [], nor = [];
  for (const f of faces) { let n = [0, 0, 0]; for (let i = 1; i < f.length - 1; i++) n = n.map((v, k) => v + cross(minus(f[i], f[0]), minus(f[i + 1], f[0]))[k]); const l = Math.hypot(...n) || 1; for (let i = 1; i < f.length - 1; i++) for (const p of [f[0], f[i], f[i + 1]]) { pos.push(...minus(p, c)); nor.push(n[0] / l, n[1] / l, n[2] / l); } }
  return { pos, nor };
}
