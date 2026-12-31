// Low-poly street furniture, built in code: no model files to download.
import * as THREE from '../vendor/three.module.min.js';

const mats = new Map();
export function mat(color, o = {}) {
  const k = color + JSON.stringify(o);
  if (!mats.has(k)) mats.set(k, new THREE.MeshStandardMaterial({ color, roughness: 0.85, ...o }));
  return mats.get(k);
}
const paint = c => mat(c, { roughness: 0.32, metalness: 0.25 });
const glass = () => mat('#1c2a33', { roughness: 0.08, metalness: 0.6 });
const dark = () => mat('#1d1d1f', { roughness: 0.7 });

export function box(w, h, l, m, x = 0, y = 0, z = 0) {
  const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, l), m);
  b.position.set(x, y, z); b.castShadow = b.receiveShadow = true;
  return b;
}
function group(...kids) { const g = new THREE.Group(); g.add(...kids); return g; }

// Extrude a side profile (points are [metres ahead, height]) across the vehicle's width.
function slab(points, width, m, bevel = 0.05) {
  const s = new THREE.Shape(points.map(p => new THREE.Vector2(...p)));
  const g = new THREE.ExtrudeGeometry(s, { depth: width - 2 * bevel, bevelEnabled: true, bevelSize: bevel, bevelThickness: bevel, bevelSegments: 3, bevelOffset: -bevel });
  g.translate(0, 0, -(width - 2 * bevel) / 2); g.rotateY(Math.PI / 2);
  const mesh = new THREE.Mesh(g, m); mesh.castShadow = mesh.receiveShadow = true;
  return mesh;
}
function wheel(r = 0.31, w = 0.2) {
  const g = new THREE.Group();
  const t = new THREE.Mesh(new THREE.CylinderGeometry(r, r, w, 20).rotateZ(Math.PI / 2), dark());
  const hub = new THREE.Mesh(new THREE.CylinderGeometry(r * 0.58, r * 0.58, w + 0.02, 7).rotateZ(Math.PI / 2), mat('#b9bcc0', { metalness: 0.7, roughness: 0.35 }));
  t.castShadow = true; g.add(t, hub);
  return g;
}

// Body centred on its footprint, facing -z. Returns the front wheels so they can steer.
export function vehicle(kind, color, { w, l, h, axleFront = l * 0.31, axleRear = l * 0.31 }) {
  const f = l / 2, g = new THREE.Group(), tall = kind !== 'hatch';
  const belt = tall ? 1.02 : 0.86, van = kind === 'van', nose = van ? 0.72 : tall ? 1.25 : 1.05;
  g.add(slab([[-f, 0.34], [-f, belt * 0.95], [-f + 0.12, belt], [f - nose, belt], [f - 0.15, belt * 0.82], [f, belt * 0.62], [f, 0.3], [f - 0.2, 0.22], [-f + 0.2, 0.24]], w, paint(color)));
  const back = van || tall ? -f + 0.14 : -f + 0.28, screen = f - nose + 0.05;
  g.add(slab([[back - 0.08, belt - 0.03], [back + 0.12, h - 0.06], [screen - (van ? 0.45 : 0.72), h - 0.06], [screen, belt - 0.03]], w - 0.14, glass(), 0.09));
  g.add(slab([[back + 0.08, h - 0.09], [back + 0.14, h], [screen - (van ? 0.5 : 0.8), h], [screen - (van ? 0.42 : 0.7), h - 0.09]], w - 0.18, paint(color), 0.04));
  for (const z of van ? [back + 0.9, screen - 1.15] : [(back + screen) / 2 - 0.25]) g.add(box(w - 0.11, h - belt - 0.08, 0.1, paint(color), 0, (h + belt) / 2 - 0.04, -z));
  for (const s of [-1, 1]) {
    g.add(box(0.34, 0.15, 0.06, mat('#fff7dc', { emissive: '#fff0c0', emissiveIntensity: 0.5 }), s * (w / 2 - 0.27), belt * 0.68, -f + 0.0));
    g.add(box(0.2, 0.26, 0.05, mat('#a51d18', { emissive: '#7a0f0b', emissiveIntensity: 0.6 }), s * (w / 2 - 0.18), belt * 0.78, f - 0.0));
    g.add(box(0.07, 0.13, 0.19, dark(), s * (w / 2 + 0.05), belt + 0.08, -screen + 0.42));
  }
  g.add(box(0.5, 0.13, 0.03, mat('#f4f1e6'), 0, 0.5, f + 0.01), box(0.5, 0.13, 0.03, mat('#f4f1e6'), 0, 0.42, -f - 0.01));
  g.add(box(w * 0.5, 0.12, 0.03, dark(), 0, belt * 0.62, -f - 0.005));
  g.userData.front = [];
  for (const s of [-1, 1]) for (const front of [true, false]) {
    const wh = wheel(tall ? 0.35 : 0.3);
    wh.position.set(s * (w / 2 - 0.1), tall ? 0.35 : 0.3, front ? -axleFront : axleRear);
    g.add(wh); if (front) g.userData.front.push(wh);
  }
  return g;
}

function autoRickshaw() {
  const yellow = paint('#f2b61f'), green = paint('#2f7a45');
  const g = group(
    slab([[-1.3, 0.3], [-1.3, 0.85], [0.35, 0.85], [0.45, 0.45], [0.75, 0.45], [0.95, 0.9], [1.12, 0.85], [1.3, 0.4], [1.2, 0.26]], 1.3, green),
    slab([[-1.25, 0.85], [-1.25, 1.55], [-1.05, 1.74], [0.55, 1.74], [0.78, 1.6], [0.7, 1.52], [-0.5, 1.55], [-0.55, 0.85]], 1.32, yellow),
    box(0.95, 0.12, 0.5, dark(), 0, 0.92, 0.35), box(0.9, 0.55, 0.03, glass(), 0, 1.24, -0.86));
  g.children.at(-1).rotation.x = 0.16;
  for (const [x, z] of [[-0.55, 0.85], [0.55, 0.85], [0, -0.92]]) { const w = wheel(0.23, 0.12); w.position.set(x, 0.23, z); g.add(w); }
  g.add(box(0.2, 0.2, 0.05, mat('#fff7dc', { emissive: '#fff0c0', emissiveIntensity: 0.5 }), 0, 0.72, -1.22));
  return g;
}
function cow() {
  const c = mat('#efe6d6'), p = mat('#a97b56');
  const g = group(box(0.62, 0.66, 1.35, c, 0, 1.0, 0.12), box(0.64, 0.4, 0.5, p, 0, 1.12, 0.35), box(0.34, 0.5, 0.4, c, 0, 1.3, -0.65), box(0.3, 0.32, 0.55, c, 0, 1.45, -0.92), box(0.26, 0.2, 0.12, mat('#6d4c3b'), 0, 1.38, -1.2));
  for (const s of [-1, 1]) {
    for (const z of [-0.42, 0.66]) g.add(box(0.15, 0.7, 0.15, c, s * 0.2, 0.35, z));
    g.add(box(0.2, 0.09, 0.07, p, s * 0.24, 1.53, -0.76));
    const horn = new THREE.Mesh(new THREE.ConeGeometry(0.035, 0.26, 6), mat('#54483c')); horn.position.set(s * 0.12, 1.72, -0.82); horn.rotation.z = -s * 0.5; g.add(horn);
  }
  g.add(box(0.05, 0.6, 0.05, p, 0, 0.95, 0.83));
  return g;
}
function bike(c) {
  const g = group(box(0.22, 0.24, 0.6, paint(c ?? '#9c2f2a'), 0, 0.78, -0.12), box(0.24, 0.1, 0.72, dark(), 0, 0.86, 0.42), box(0.2, 0.3, 0.4, mat('#77797c', { metalness: 0.6, roughness: 0.4 }), 0, 0.46, 0), box(0.6, 0.04, 0.04, dark(), 0, 1.05, -0.5), box(0.05, 0.62, 0.05, dark(), 0, 0.74, -0.6));
  for (const z of [-0.65, 0.65]) { const w = wheel(0.3, 0.1); w.position.set(0, 0.3, z); g.add(w); }
  g.rotation.z = 0.12;
  return group(g);
}
function tree(seed) {
  const g = group(box(0.24, 2.6, 0.24, mat('#6e5440'), 0, 1.3, 0));
  const leaf = [mat('#56793f'), mat('#6d8f48')];
  for (let i = 0; i < 6; i++) {
    const a = i * 2.4 + seed, r = i ? 0.95 : 0;
    const b = new THREE.Mesh(new THREE.IcosahedronGeometry(i ? 0.95 : 1.35, 1), leaf[i % 2]);
    b.position.set(Math.cos(a) * r, 3.4 + (i % 3) * 0.5, Math.sin(a) * r); b.castShadow = true; g.add(b);
  }
  return g;
}

export function canvasTexture(w, h, draw, repeat) {
  const c = document.createElement('canvas'); c.width = w; c.height = h; draw(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  if (repeat) { t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(...repeat); }
  return t;
}
export function stripes(a, b, n = 8) {
  return canvasTexture(n * 32, 32, (g, w, h) => { for (let i = 0; i < n; i++) { g.fillStyle = i % 2 ? a : b; g.fillRect(i * 32, 0, 32, h); } });
}
const SHOPS = [['Dent & Paint Works', '#c9362b', '#fff'], ['Hot Tea, Hotter Takes', '#f4f1e6', '#1f5a37'], ['Tyres & Tubes', '#1d4fa0', '#fff'], ['Bumper Bazaar', '#f2b61f', '#27221a'], ['Mirror Mart', '#1f6f6a', '#fff'], ['Slow & Steady Driving School', '#f4f1e6', '#8a2430']];
let shop = 0;
function facade(color, w, h) {
  const px = 48, W = Math.max(2, Math.round(w)) * px, Ht = Math.round(h) * px, [name, bg, fg] = SHOPS[shop++ % SHOPS.length];
  return canvasTexture(W, Ht, g => {
    g.fillStyle = color; g.fillRect(0, 0, W, Ht);
    g.fillStyle = 'rgba(60,40,30,.10)';
    for (let i = 0; i < 26; i++) g.fillRect((i * 97) % W, (i * 53) % Ht, 3, 40 + (i * 31) % 90);
    const base = Ht - 3 * px, bay = 2.4 * px, n = Math.floor(W / bay), off = (W - n * bay) / 2;
    for (let y = base - 0.95 * px - 1.55 * px; y > 0.3 * px; y -= 2.7 * px) {
      for (let i = 0; i < n; i++) {
        const x = off + i * bay + bay * 0.2;
        g.fillStyle = '#f6efe0'; g.fillRect(x - 5, y - 5, bay * 0.6 + 10, 1.5 * px + 10);
        g.fillStyle = (i * 7 + y | 0) % 3 ? '#4d6470' : '#38505c'; g.fillRect(x, y, bay * 0.6, 1.5 * px);
        g.fillStyle = '#f6efe0'; g.fillRect(x + bay * 0.3 - 2, y, 4, 1.5 * px);
        g.fillStyle = 'rgba(40,25,20,.28)'; g.fillRect(x - 8, y + 1.5 * px + 5, bay * 0.6 + 16, 6);
      }
    }
    for (let i = 0; i < n; i++) {
      const x = off + i * bay + 6;
      g.fillStyle = i % 3 === 1 ? '#3a2f2a' : '#8d9296'; g.fillRect(x, base + 0.45 * px, bay - 12, Ht);
      g.fillStyle = 'rgba(0,0,0,.18)'; for (let y = base + 0.5 * px; y < Ht; y += 9) g.fillRect(x, y, bay - 12, 2);
    }
    g.fillStyle = bg; g.fillRect(off, base - 0.55 * px, W - 2 * off, 0.95 * px);
    g.fillStyle = fg; g.textAlign = 'center'; g.textBaseline = 'middle';
    let size = 0.62 * px; g.font = `700 ${size}px Overpass, "Trebuchet MS", sans-serif`;
    size = Math.min(size, size * (W - 2 * off - 24) / g.measureText(name).width); g.font = `700 ${size}px Overpass, "Trebuchet MS", sans-serif`;
    g.fillText(name, W / 2, base - 0.05 * px);
  });
}
function building(p) {
  const face = (w) => new THREE.MeshStandardMaterial({ map: facade(p.c ?? '#d9c48a', w, p.h), roughness: 0.92 });
  const top = mat('#b7aa98'), x = face(p.l), z = face(p.w);
  const g = group(box(p.w, p.h, p.l, [x, x, top, top, z, z], 0, p.h / 2, 0), box(p.w + 0.3, 0.25, p.l + 0.3, mat('#efe4d0'), 0, p.h, 0));
  const tank = new THREE.Mesh(new THREE.CylinderGeometry(0.7, 0.7, 1.3, 14), dark()); tank.position.set(p.w * 0.25, p.h + 0.75, 0); g.add(tank);
  g.userData.tall = true;
  return g;
}
function wall(p) {
  const g = group(box(p.w, p.h, p.l, mat(p.h > 2 ? '#b9b6ae' : '#e6d6bd'), 0, p.h / 2, 0));
  if (p.h <= 2) g.add(box(p.w + 0.08, 0.1, p.l + 0.08, mat('#b5714f'), 0, p.h, 0));
  else g.add(box(p.w + 0.02, 0.3, p.l + 0.02, mat('#2c6da3'), 0, 0.95, 0));
  return g;
}
function kerb(p) {
  const long = Math.max(p.w, p.l), t = stripes('#f0bf2c', '#26262a', 2); t.wrapS = THREE.RepeatWrapping; t.repeat.set(long / 2, 1);
  const m = new THREE.MeshStandardMaterial({ map: t, roughness: 0.9 }), g = new THREE.Mesh(new THREE.BoxGeometry(long, 0.17, Math.min(p.w, p.l)), m);
  g.position.y = 0.085; g.receiveShadow = true; if (p.l > p.w) g.rotation.y = Math.PI / 2;
  return group(g);
}
function pillar() {
  const m = new THREE.MeshStandardMaterial({ map: stripes('#f3efe4', '#cf3a2c', 6), roughness: 0.8 }); m.map.center.set(0.5, 0.5); m.map.rotation = Math.PI / 4; m.map.wrapS = m.map.wrapT = THREE.RepeatWrapping; m.map.repeat.set(0.4, 1.6);
  return group(box(0.6, 3, 0.6, mat('#c7c4bb'), 0, 1.5, 0), box(0.63, 1, 0.63, m, 0, 0.55, 0));
}
function cone() {
  const c = new THREE.Mesh(new THREE.ConeGeometry(0.15, 0.68, 14), mat('#e8541e')); c.position.y = 0.36; c.castShadow = true;
  const r = new THREE.Mesh(new THREE.CylinderGeometry(0.075, 0.1, 0.13, 14), mat('#fbf8ef')); r.position.y = 0.42;
  return group(c, r, box(0.36, 0.04, 0.36, dark(), 0, 0.02, 0));
}

export function prop(p, i) {
  switch (p.t) {
    case 'car': return vehicle('hatch', p.c ?? '#d9d4c5', { w: 1.76, l: 4.1, h: 1.5 });
    case 'suv': return vehicle('suv', p.c ?? '#4f6f8f', { w: 1.9, l: 4.6, h: 1.8 });
    case 'auto': return autoRickshaw();
    case 'bike': return bike(p.c);
    case 'cow': return cow();
    case 'tree': return tree(i);
    case 'building': return building(p);
    case 'wall': return wall(p);
    case 'kerb': return kerb(p);
    case 'pillar': return pillar();
    case 'cone': return cone();
    case 'bin': return group(box(0.75, 1, 0.75, mat('#2f7a45'), 0, 0.5, 0), box(0.82, 0.1, 0.82, dark(), 0, 1.03, 0));
    case 'bollard': return group(box(0.18, 0.9, 0.18, mat('#f0bf2c'), 0, 0.45, 0));
  }
  throw new Error('no model for ' + p.t);
}

// What the driver sees from the seat: right-hand drive, bonnet, dash, wheel, pillars.
export function cockpit(v) {
  const g = new THREE.Group(), trim = mat('#2b2a2c', { roughness: 0.95 }), soft = mat('#3a383a', { roughness: 1 });
  const eye = { x: 0.36, y: v.eye, z: -(v.wheelbase * 0.4) }, dash = eye.z - 0.72, cowl = eye.z - 0.98, w = v.halfW;
  const nose = -v.front, hoodY = v.eye - 0.3;
  const hood = slab([[-cowl, hoodY - 0.1], [-cowl, hoodY], [-(cowl + nose) / 2, hoodY - 0.03], [-nose - 0.12, hoodY - 0.17], [-nose, hoodY - 0.36], [-cowl, hoodY - 0.36]], w * 2 - 0.1, paint(v.color), 0.06);
  g.add(hood);
  g.add(box(w * 2 - 0.1, 0.26, 0.46, soft, 0, v.eye - 0.46, dash + 0.02), box(w * 2, 0.9, 0.3, trim, 0, v.eye - 0.95, dash + 0.1));
  const lid = box(0.34, 0.05, 0.3, trim, eye.x, v.eye - 0.315, dash + 0.08); g.add(lid);
  const dial = new THREE.Mesh(new THREE.CircleGeometry(0.062, 28), new THREE.MeshBasicMaterial({ map: canvasTexture(128, 128, c => {
    c.fillStyle = '#101215'; c.fillRect(0, 0, 128, 128); c.strokeStyle = '#f4f1e6'; c.lineWidth = 4;
    for (let i = 0; i <= 8; i++) { const a = 2.4 + i * 0.56; c.beginPath(); c.moveTo(64 + Math.cos(a) * 46, 64 + Math.sin(a) * 46); c.lineTo(64 + Math.cos(a) * 58, 64 + Math.sin(a) * 58); c.stroke(); }
  }) }));
  dial.position.set(eye.x, v.eye - 0.385, dash + 0.262); g.add(dial);
  const needle = box(0.005, 0.05, 0.004, new THREE.MeshBasicMaterial({ color: '#e5482f' })); needle.geometry.translate(0, 0.022, 0); needle.castShadow = false; needle.position.set(eye.x, v.eye - 0.385, dash + 0.268); g.add(needle);
  const wheelTilt = new THREE.Group(); wheelTilt.position.set(eye.x, v.eye - 0.37, eye.z - 0.44); wheelTilt.rotation.x = -0.38;
  const rim = new THREE.Group(), leather = mat('#19191b', { roughness: 0.6 });
  rim.add(new THREE.Mesh(new THREE.TorusGeometry(0.182, 0.016, 12, 48), leather), new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.06, 0.04, 24).rotateX(Math.PI / 2), leather));
  for (const a of [0, Math.PI, -Math.PI / 2]) { const s = box(0.13, 0.03, 0.015, leather, Math.cos(a) * 0.11, Math.sin(a) * 0.11, 0); s.rotation.z = a; rim.add(s); }
  const mark = box(0.022, 0.036, 0.036, mat('#e5482f'), 0, 0.182, 0); rim.add(mark);
  wheelTilt.add(rim); g.add(wheelTilt);
  for (const s of [-1, 1]) {
    const from = new THREE.Vector3(s * (w - 0.04), v.eye - 0.32, cowl + 0.05), to = new THREE.Vector3(s * (w - 0.16), v.eye + 0.4, eye.z - 0.12);
    const p = box(0.05, from.distanceTo(to), 0.05, trim); p.position.copy(from).lerp(to, 0.5); p.lookAt(to); p.rotateX(Math.PI / 2); g.add(p);
    g.add(box(0.1, 0.42, 2.2, soft, s * (w - 0.02), v.eye - 0.53, eye.z - 0.1));
    g.add(box(0.05, 0.07, 1.6, trim, s * (w - 0.16), v.eye + 0.42, eye.z + 0.55));
  }
  g.add(box(w * 2 - 0.3, 0.05, 1.4, mat('#cfc8ba'), 0, v.eye + 0.45, eye.z + 0.58));
  g.traverse(o => { o.castShadow = false; });
  return { group: g, eye, wheel: rim, needle };
}
