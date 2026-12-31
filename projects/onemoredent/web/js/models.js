// Street furniture and the driver's place, built in code: no model files to download.
import * as THREE from '../vendor/three.module.min.js';
import { mat, box, bake, glow, canvasTexture, stripes } from './kit.js';
import { vehicle, wheel, paint, refine, crease } from './carbody.js';
import { planBuilding } from './architecture.js';
import { solveLimb } from './ik.js';
export { mat, box, canvasTexture, stripes, vehicle };

const glass = () => mat('#1c2a33', { roughness: 0.08, metalness: 0.6 }), dark = () => mat('#1d1d1f', { roughness: 0.7 });
function group(...kids) { const g = new THREE.Group(); g.add(...kids); return g; }

// Extrude a side profile (points are [metres ahead, height]) across the vehicle's width.
function slab(points, width, m, bevel = 0.05) {
  const s = new THREE.Shape(points.map(p => new THREE.Vector2(...p)));
  const g = new THREE.ExtrudeGeometry(s, { depth: width - 2 * bevel, bevelEnabled: true, bevelSize: bevel, bevelThickness: bevel, bevelSegments: 3, bevelOffset: -bevel });
  g.translate(0, 0, -(width - 2 * bevel) / 2); g.rotateY(Math.PI / 2); g.clearGroups();
  const mesh = new THREE.Mesh(crease(g, 30), m); mesh.castShadow = mesh.receiveShadow = true;
  return mesh;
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
// A bone drawn between two points, as a tapered cylinder reused every frame.
function bone(r1, r2, m) { const b = new THREE.Mesh(new THREE.CylinderGeometry(r2, r1, 1, 12).translate(0, 0.5, 0), m); b.castShadow = true; return b; }
const A = new THREE.Vector3(), B = new THREE.Vector3(), UP = new THREE.Vector3(0, 1, 0);
function stretch(b, from, to) { A.fromArray(from); B.fromArray(to).sub(A); const l = B.length(); b.position.copy(A); b.scale.set(1, l, 1); b.quaternion.setFromUnitVectors(UP, B.divideScalar(l || 1)); }

function cow() {
  const c = mat('#efe6d6'), p = mat('#a97b56'), hoof = mat('#4a3f38');
  const round = (x, y, z, sx, sy, sz, m) => { const b = new THREE.Mesh(new THREE.SphereGeometry(1, 18, 12), m); b.scale.set(sx, sy, sz); b.position.set(x, y, z); return b; };
  const still = group(round(0, 1.06, 0.1, 0.36, 0.37, 0.82, c), round(0, 1.2, 0.42, 0.33, 0.25, 0.36, p), round(0, 1.42, -0.3, 0.19, 0.17, 0.24, c), round(0, 0.86, 0.45, 0.16, 0.13, 0.17, mat('#dba793')));
  const head = new THREE.Group(); head.add(round(0, 0.02, -0.02, 0.16, 0.2, 0.3, c), round(0, 0.17, -0.42, 0.13, 0.15, 0.24, c), round(0, 0.1, -0.6, 0.105, 0.09, 0.1, mat('#8a6556')));
  for (const s of [-1, 1]) { const e = round(s * 0.21, 0.24, -0.3, 0.13, 0.035, 0.06, p); e.rotation.z = -s * 0.35; head.add(e, round(s * 0.115, 0.23, -0.47, 0.022, 0.026, 0.026, mat('#15110f', { roughness: 0.15 }))); const horn = new THREE.Mesh(new THREE.TorusGeometry(0.13, 0.024, 8, 14, 1.7), hoof); horn.position.set(s * 0.17, 0.42, -0.34); horn.rotation.set(0, s > 0 ? 0 : Math.PI, 3.6); head.add(horn); }
  const skull = bake(head); skull.position.set(0, 1.3, -0.62);
  const g = group(bake(still), skull), legs = [], tail = bone(0.022, 0.012, p); g.add(tail); stretch(tail, [0, 1.22, 0.88], [0.03, 0.55, 0.98]);
  for (const [x, z, ph] of [[-0.2, -0.42, 0], [0.2, -0.42, 0.5], [-0.2, 0.62, 0.75], [0.2, 0.62, 0.25]]) { const l = { hip: [x, 0.92, z], ph, up: bone(0.1, 0.062, c), low: bone(0.055, 0.045, c), foot: box(0.11, 0.09, 0.13, hoof) }; legs.push(l); g.add(l.up, l.low, l.foot); }
  // Each hoof stays planted while the body passes over it, then swings forward: the knees follow.
  g.userData.walk = (metres, time, moving) => {
    for (const l of legs) { const t = ((metres / 0.72 + l.ph) % 1 + 1) % 1, swing = t > 0.62, k = swing ? (t - 0.62) / 0.38 : t / 0.62, foot = [l.hip[0], 0.1 + (swing && moving ? Math.sin(k * Math.PI) * 0.13 : 0), l.hip[2] + (moving ? (swing ? 0.22 - 0.44 * k : -0.22 + 0.44 * k) : 0)], { joint, end } = solveLimb(l.hip, foot, 0.45, 0.43, [0, 0, l.hip[2] < 0 ? -1 : 1]); stretch(l.up, l.hip, joint); stretch(l.low, joint, end); l.foot.position.set(end[0], end[1] - 0.05, end[2]); }
    skull.rotation.x = Math.sin(time * 1.3) * 0.05 + (moving ? Math.sin(metres * 8.7) * 0.05 : 0); skull.rotation.y = Math.sin(time * 0.4) * 0.25; tail.rotation.z += Math.sin(time * 3) * 0.004;
  };
  g.userData.walk(0, 0, false);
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

const unit = new THREE.BoxGeometry(1, 1, 1);
function boxes(list, m, colour) {
  const im = new THREE.InstancedMesh(unit, m, list.length), M = new THREE.Matrix4(), c = new THREE.Color();
  list.forEach((q, i) => { M.makeScale(q.w, q.h, q.l).setPosition(q.x, q.y, q.z); im.setMatrixAt(i, M); im.setColorAt(i, c.set(colour ? colour(q) : q.c)); });
  im.castShadow = im.receiveShadow = true; im.computeBoundingSphere(); return im;
}
function building(p, seed, night) {
  const plan = planBuilding(p, seed), g = new THREE.Group(), lit = plan.windows.filter(q => q.c === '#ffd9a0'), blank = plan.windows.filter(q => q.c !== '#ffd9a0');
  g.add(boxes(plan.parts, mat('#ffffff', { roughness: 0.9 })));
  if (blank.length) g.add(boxes(blank, mat('#ffffff', { roughness: 0.07, metalness: 0.75 })));
  if (lit.length) g.add(boxes(lit, night ? glow('#ffb35c', 0.62) : mat('#ffffff', { roughness: 0.1, metalness: 0.6 }), () => night ? '#ffffff' : '#3b4a55'));
  const { sign } = plan;
  for (const [wide, deep, turn] of [[p.w, p.l, 0], [p.l, p.w, 1]]) {
    const wd = Math.min(wide - 0.8, 7.5), map = canvasTexture(1024, Math.round(1024 * sign.h / wd), (c, w, h) => { c.fillStyle = sign.bg; c.fillRect(0, 0, w, h); c.strokeStyle = sign.fg; c.lineWidth = 3; c.strokeRect(5, 5, w - 10, h - 10); c.fillStyle = sign.fg; c.textAlign = 'center'; c.textBaseline = 'middle'; let z = h * 0.62; c.font = `700 ${z}px Overpass, "Trebuchet MS", sans-serif`; z = Math.min(z, z * (w - 50) / c.measureText(sign.name).width); c.font = `700 ${z}px Overpass, "Trebuchet MS", sans-serif`; c.fillText(sign.name, w / 2, h * 0.54); });
    const m = new THREE.MeshStandardMaterial({ map, roughness: 0.6, emissive: '#fff', emissiveMap: map, emissiveIntensity: night ? 0.55 : 0 });
    for (const s of [1, -1]) { const b = new THREE.Mesh(new THREE.PlaneGeometry(wd, sign.h), m), o = s * (deep / 2 + 0.13); b.position.set(turn ? o : 0, sign.y, turn ? 0 : o); b.rotation.y = turn ? s * Math.PI / 2 : s > 0 ? 0 : Math.PI; g.add(b); }
  }
  g.userData.tall = true; return g;
}
function lamp(night) {
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.085, 5, 12), mat('#3d4448', { metalness: 0.6, roughness: 0.45 })); pole.position.y = 2.5; pole.castShadow = true;
  const g = group(pole, box(0.3, 0.35, 0.3, mat('#3d4448')), box(0.08, 0.07, 1.3, mat('#3d4448'), 0, 5, -0.55), box(0.24, 0.09, 0.5, mat('#3d4448'), 0, 4.96, -1.2), box(0.2, 0.03, 0.42, night ? glow('#ffd08a', 5) : mat('#f4f1e6'), 0, 4.905, -1.2));
  return bake(g);
}
function brazier() {
  const drum = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.27, 0.62, 18, 1, true), mat('#4a3b33', { metalness: 0.7, roughness: 0.6, side: 2 })); drum.position.y = 0.42; drum.castShadow = true;
  const g = group(drum); for (const y of [0.2, 0.45, 0.72]) { const h = new THREE.Mesh(new THREE.TorusGeometry(0.31, 0.018, 8, 24).rotateX(Math.PI / 2), mat('#2a2422', { metalness: 0.8, roughness: 0.5 })); h.position.y = y; g.add(h); }
  for (let i = 0; i < 6; i++) { const l = box(0.08, 0.5, 0.08, glow('#ff5a1c', 0.8), Math.cos(i) * 0.12, 0.6, Math.sin(i) * 0.12); l.rotation.set(Math.sin(i * 2) * 0.6, i, Math.cos(i * 3) * 0.6); g.add(l); }
  return bake(g);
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

export function prop(p, i, night) {
  const g = make(p, i, night);
  return ['auto', 'bike', 'tree', 'pillar', 'wall', 'cone', 'bin', 'bollard'].includes(p.t) ? bake(g) : g;
}
function make(p, i, night) {
  switch (p.t) {
    case 'car': return vehicle('hatch', p.c ?? '#d9d4c5', { w: 1.76, l: 4.1, h: 1.5 });
    case 'suv': return vehicle('suv', p.c ?? '#4f6f8f', { w: 1.9, l: 4.6, h: 1.8 });
    case 'auto': return autoRickshaw();
    case 'bike': return bike(p.c);
    case 'cow': return cow();
    case 'tree': return tree(i);
    case 'building': return building(p, i, night);
    case 'lamp': return lamp(night);
    case 'brazier': return brazier();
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
  hood.geometry = crease(refine(hood.geometry, 0.16)); g.add(hood);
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
  // The driver: two arms solved every frame so the hands stay on the rim as it turns.
  const sleeve = mat('#2d5d7c', { roughness: 0.95 }), skin = mat('#a4704c', { roughness: 0.7 }), arms = [-1, 1].map(s => {
    const hand = new THREE.Group(); hand.add(box(0.038, 0.082, 0.05, skin, 0, 0, 0.012));
    for (let i = 0; i < 4; i++) { const f = new THREE.Mesh(new THREE.CapsuleGeometry(0.0105, 0.035, 4, 8).rotateZ(Math.PI / 2), skin); f.position.set(-s * 0.012, 0.031 - i * 0.021, -0.022); hand.add(f); }
    const thumb = new THREE.Mesh(new THREE.CapsuleGeometry(0.012, 0.04, 4, 8), skin); thumb.position.set(-s * 0.022, 0.02, 0.03); thumb.rotation.z = s * 0.7; hand.add(thumb);
    const a = { s, shoulder: [eye.x + s * 0.21, v.eye - 0.36, eye.z + 0.03], up: bone(0.062, 0.048, sleeve), low: bone(0.047, 0.031, sleeve), cuff: bone(0.034, 0.028, skin), hand, at: 0 };
    g.add(a.up, a.low, a.cuff, hand); return a;
  });
  const P = new THREE.Vector3(), Q = new THREE.Quaternion(), LIMIT = 1.05;
  const drive = turn => {
    rim.rotation.z = turn; wheelTilt.updateMatrix();
    for (const a of arms) {
      // Hold the rim until the arm is crossed too far, then let go and take a fresh grip.
      const off = ((turn + LIMIT + a.s * 0.5) % (2 * LIMIT) + 2 * LIMIT) % (2 * LIMIT) - LIMIT; a.at += (off - a.at) * (Math.abs(off - a.at) > 0.5 ? 0.24 : 0.7);
      const lift = Math.min(0.05, Math.abs(off - a.at) * 0.06), th = (a.s > 0 ? 0.25 : Math.PI - 0.25) + a.at * 0.8;
      P.set(Math.cos(th) * 0.185, Math.sin(th) * 0.185, lift).applyMatrix4(wheelTilt.matrix); a.hand.position.copy(P); a.hand.quaternion.copy(wheelTilt.quaternion).multiply(Q.setFromAxisAngle(new THREE.Vector3(0, 0, 1), th + (a.s > 0 ? 0 : Math.PI)));
      const wrist = [P.x + a.s * 0.012, P.y - 0.012, P.z + 0.05], { joint, end } = solveLimb(a.shoulder, wrist, 0.29, 0.27, [a.s * 0.75, -1, 0.1]);
      stretch(a.up, a.shoulder, joint); stretch(a.low, joint, end); stretch(a.cuff, end.map((q, i) => q + (joint[i] - end[i]) * 0.14), [P.x, P.y, P.z + 0.02]);
    }
  };
  drive(0);
  g.traverse(o => { o.castShadow = o.receiveShadow = false; });
  return { group: g, eye, wheel: rim, needle, hood, drive, arms };
}
