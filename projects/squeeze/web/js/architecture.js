// Procedural buildings. A seed picks the style, then rules place every sill, balcony and tank.
// Pure layout: returns boxes to draw. Nothing below head height leaves the plot, so what you see
// at street level is exactly what you can hit.
import { rng } from './fracture.js';

const SHOPS = [['Dent & Paint Works', '#c9362b', '#ffffff'], ['Hot Tea, Hotter Takes', '#f4f1e6', '#1f5a37'], ['Tyres & Tubes', '#1d4fa0', '#ffffff'], ['Bumper Bazaar', '#f2b61f', '#27221a'], ['Mirror Mart', '#1f6f6a', '#ffffff'], ['Slow & Steady Driving School', '#f4f1e6', '#8a2430'], ['Second Gear Books', '#6a3d5c', '#fff3dc'], ['Parallel Pharmacy', '#ffffff', '#1f7446']];
const TRIM = ['#f4ead6', '#e9dcc6', '#fbf5e8', '#d8cbb6'], SHUTTER = ['#8d9296', '#6f7f86', '#9a7f5c', '#5d6f63'], CLOTH = ['#c9362b', '#1d4fa0', '#e0a02c', '#2f7a5a', '#8a4a6b'];
const tint = (hex, k) => '#' + [1, 3, 5].map(i => Math.max(0, Math.min(255, Math.round(parseInt(hex.slice(i, i + 2), 16) * k))).toString(16).padStart(2, '0')).join('');

export function planBuilding(p, seed) {
  const r = rng(seed + 11), pick = a => a[Math.floor(r() * a.length)], parts = [], windows = [], wall = p.c ?? pick(['#e2a37f', '#9db8c4', '#e9d18f', '#c7a0ab', '#a9b88f']), trim = pick(TRIM), shutter = pick(SHUTTER);
  const ground = 3.3, floors = Math.max(1, Math.round((p.h - ground) / 3)), fh = (p.h - ground) / floors, rail = r() < 0.5, arched = r() < 0.4, cloth = pick(CLOTH), shop = SHOPS[Math.floor(r() * SHOPS.length)];
  const add = (k, x, y, z, w, h, l, c) => parts.push({ k, x, y, z, w, h, l, c });
  add('wall', 0, p.h / 2, 0, p.w - 0.1, p.h, p.l - 0.1, wall);
  add('plinth', 0, 0.2, 0, p.w, 0.4, p.l, tint(wall, 0.62));
  for (let f = 0; f <= floors; f++) add('band', 0, ground + f * fh - 0.04, 0, p.w + 0.24, f === floors ? 0.3 : 0.16, p.l + 0.24, trim);
  for (const x of [-1, 1]) for (const z of [-1, 1]) add('pilaster', x * (p.w / 2 - 0.2), p.h / 2, z * (p.l / 2 - 0.2), 0.46, p.h, 0.46, trim);
  // Four faces. `u` runs along the face and `out` leaves it.
  [[p.w, p.l, 0, 1], [p.w, p.l, 0, -1], [p.l, p.w, 1, 1], [p.l, p.w, 1, -1]].forEach(([wide, deep, turn, s]) => {
    const at = (k, u, y, out, w, h, d, c, list = parts) => { const o = s * (deep / 2 + out), q = { k, y, h, c }; list.push(turn ? { ...q, x: o, z: u, w: d, l: w } : { ...q, x: u, z: o, w, l: d }); };
    const n = Math.max(1, Math.floor((wide - 0.9) / 2.5)), step = (wide - 0.9) / n;
    for (let i = 0; i < n; i++) {
      const u = (i - (n - 1) / 2) * step, open = r() < 0.28;
      if (open) at('window', u, 1.35, -0.02, step * 0.74, 2.1, 0.06, '#ffd9a0', windows);
      else { at('shutter', u, 1.42, 0, step * 0.78, 2.25, 0.08, shutter); for (let y = 0.5; y < 2.5; y += 0.28) at('rib', u, y, 0.04, step * 0.78, 0.035, 0.04, tint(shutter, 0.72)); }
      at('jamb', u - step * 0.44, 1.5, 0.02, step * 0.1, 3, 0.14, trim);
      if (r() < 0.45) at('awning', u, 2.72, 0.5, step * 0.9, 0.07, 1.05, i % 2 ? cloth : '#f4ead6');
    }
    for (let f = 0; f < floors; f++) for (let i = 0; i < n; i++) {
      const u = (i - (n - 1) / 2) * step, y = ground + f * fh + fh * 0.5, w = Math.min(1.35, step * 0.6), h = fh * 0.5, balcony = r() < (rail ? 0.34 : 0.14);
      at('window', u, y, -0.02, w, h, 0.08, r() < 0.42 ? '#ffd9a0' : '#1b2430', windows);
      at('frame', u, y, 0.03, 0.05, h, 0.05, trim); at('head', u, y + h / 2 + 0.07, 0.05, w + 0.3, arched ? 0.2 : 0.12, 0.2, trim); at('sill', u, y - h / 2 - 0.05, 0.07, w + 0.3, 0.09, 0.26, trim);
      for (const e of [-1, 1]) at('reveal', u + e * (w / 2 + 0.05), y, 0.03, 0.1, h, 0.1, trim);
      if (balcony) {
        at('slab', u, y - h / 2 - 0.18, 0.45, w + 0.7, 0.14, 0.95, trim); at('rail', u, y - h / 2 + 0.72, 0.88, w + 0.7, 0.05, 0.05, '#3c4146');
        for (let k = -3; k <= 3; k++) at('bar', u + k * (w + 0.6) / 6.2, y - h / 2 + 0.3, 0.88, 0.03, 0.85, 0.03, '#3c4146');
        if (r() < 0.5) at('washing', u, y - h / 2 + 0.42, 0.93, w * 0.6, 0.6, 0.02, pick(CLOTH));
      } else if (r() < 0.24) { at('cooler', u + w * 0.2, y - h / 2 - 0.34, 0.24, 0.8, 0.5, 0.42, '#d9dad6'); at('fan', u + w * 0.2, y - h / 2 - 0.34, 0.46, 0.38, 0.38, 0.03, '#5b6166'); }
    }
    at('pipe', wide / 2 - 0.62, p.h / 2, 0.05, 0.1, p.h, 0.1, tint(wall, 0.8));
    at('parapet', 0, p.h + 0.45, -0.1, wide, 0.7, 0.18, wall);
  });
  const tx = (r() - 0.5) * p.w * 0.5, tz = (r() - 0.5) * p.l * 0.4;
  add('stair', -tx * 0.8, p.h + 1.1, tz, 2.4, 2.1, 2.2, wall); add('stand', tx, p.h + 0.5, tz, 1.3, 1, 1.3, '#8b8378'); add('tank', tx, p.h + 1.6, tz, 1.15, 1.2, 1.15, '#22262a');
  if (r() < 0.5) add('dish', tx * 0.3, p.h + 1.2, -tz, 0.8, 0.8, 0.08, '#dfe2e4');
  return { parts, windows, sign: { name: shop[0], bg: shop[1], fg: shop[2], y: 3.02, h: 0.62 } };
}
