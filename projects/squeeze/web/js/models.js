// Small street furniture built in code, and the driver's place.
import * as THREE from '../vendor/three.module.min.js';
import { mat, box, bake, glow, canvasTexture, stripes } from './kit.js';
import { solveLimb } from './ik.js';
import { vehicleOf } from './assets.js';
export { mat, box, canvasTexture, stripes };

const dark = () => mat('#1d1d1f', { roughness: 0.7 });
function group(...kids) { const g = new THREE.Group(); g.add(...kids); return g; }

function bone(r1, r2, m) { const b = new THREE.Mesh(new THREE.CylinderGeometry(r2, r1, 1, 12).translate(0, 0.5, 0), m); b.castShadow = true; return b; }
const A = new THREE.Vector3(), B = new THREE.Vector3(), UP = new THREE.Vector3(0, 1, 0);
function stretch(b, from, to) { A.fromArray(from); B.fromArray(to).sub(A); const l = B.length(); b.position.copy(A); b.scale.set(1, l, 1); b.quaternion.setFromUnitVectors(UP, B.divideScalar(l || 1)); }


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

export function prop(p) {
  const g = make(p);
  return ['pillar', 'wall', 'cone', 'bin', 'bollard'].includes(p.t) ? bake(g) : g;
}
function make(p) {
  switch (p.t) {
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

// What the driver sees from the seat: the car's own inside where the model has one, or a borrowed
// dashboard with its own pillars and roof, and two hands on the wheel.
export function cabin(v, kits, own) {
  const g = new THREE.Group(), kit = v.cab ? kits.cab : kits[v.model], eye = { x: v.eye[0], y: v.eye[1], z: v.eye[2] - v.axle }, steer = kit.parts.filter(p => p.steer).reduce((a, b) => a && a.r > b.r ? a : b, null), tilt = 0.36, axis = new THREE.Vector3(0, Math.sin(tilt), Math.cos(tilt)); let turner = own, hub, r;
  if (v.cab) {
    const sx = (v.halfW - 0.05) / 0.87, inside = vehicleOf(kit); inside.group.scale.set(sx, 1, 1); inside.group.position.set(eye.x + 0.38 * sx, eye.y - 1.17, eye.z + 0.12); g.add(inside.group); turner = inside; hub = new THREE.Vector3(steer.hub.x * sx, steer.hub.y, steer.hub.z).add(inside.group.position); r = steer.r;
    const w = v.halfW, trim = mat('#1d1e20', { roughness: 0.95 }), cloth = mat('#8d8a83', { roughness: 1 }), cowl = eye.z - 1.05, head = eye.z - 0.35, roof = eye.y + 0.52;
    for (const s of [-1, 1]) { const from = new THREE.Vector3(s * (w - 0.03), eye.y - 0.42, cowl), to = new THREE.Vector3(s * (w - 0.1), roof, head), p = box(0.075, from.distanceTo(to), 0.1, trim); p.position.copy(from).lerp(to, 0.5); p.lookAt(to); p.rotateX(Math.PI / 2); g.add(p, box(0.06, 0.09, 1.7, trim, s * (w - 0.08), roof - 0.02, eye.z + 0.5), box(0.07, 0.5, 1.9, trim, s * (w - 0.02), eye.y - 0.62, eye.z), box(0.07, 0.9, 0.09, trim, s * (w - 0.04), eye.y, eye.z + 0.42)); }
    g.add(box(w * 2, 0.1, 0.12, trim, 0, roof, head), box(w * 2 - 0.1, 0.05, 1.7, cloth, 0, roof + 0.04, eye.z + 0.45), box(0.5, 0.17, 0.02, cloth, eye.x, roof - 0.1, head + 0.07), box(w * 2, 0.06, 0.35, trim, 0, eye.y - 0.4, cowl - 0.02));
  } else { hub = steer ? steer.hub.clone() : new THREE.Vector3(v.eye[0], v.eye[1] - 0.27, v.eye[2] - 0.42); hub.z -= v.axle; r = steer?.r ?? 0.18; }
  const wheelTilt = new THREE.Group(); wheelTilt.position.copy(hub); wheelTilt.rotation.x = -tilt; wheelTilt.updateMatrix(); const R = r / Math.cos(tilt) * 0.97;
  // The driver: two arms solved every frame so the hands stay on the rim as it turns.
  const sleeve = mat('#2a3440', { roughness: 1 }), skin = mat('#2b2320', { roughness: 0.62 }), arms = [-1, 1].map(s => {
    const hand = new THREE.Group(); hand.add(box(0.038, 0.082, 0.05, skin, 0, 0, 0.012));
    for (let i = 0; i < 4; i++) { const f = new THREE.Mesh(new THREE.CapsuleGeometry(0.0105, 0.035, 4, 8).rotateZ(Math.PI / 2), skin); f.position.set(-s * 0.012, 0.031 - i * 0.021, -0.022); hand.add(f); }
    const thumb = new THREE.Mesh(new THREE.CapsuleGeometry(0.012, 0.04, 4, 8), skin); thumb.position.set(-s * 0.022, 0.02, 0.03); thumb.rotation.z = s * 0.7; hand.add(thumb);
    const a = { s, shoulder: [eye.x + s * 0.21, eye.y - 0.38, eye.z + 0.06], up: bone(0.062, 0.048, sleeve), low: bone(0.047, 0.031, sleeve), cuff: bone(0.034, 0.028, skin), hand, at: 0 };
    g.add(a.up, a.low, a.cuff, hand); return a;
  });
  const P = new THREE.Vector3(), Q = new THREE.Quaternion(), LIMIT = 1.05;
  const drive = turn => {
    for (const a of arms) {
      // Hold the rim until the arm is crossed too far, then let go and take a fresh grip.
      const off = ((turn + LIMIT + a.s * 0.5) % (2 * LIMIT) + 2 * LIMIT) % (2 * LIMIT) - LIMIT; a.at += (off - a.at) * (Math.abs(off - a.at) > 0.5 ? 0.24 : 0.7);
      const lift = Math.min(0.05, Math.abs(off - a.at) * 0.06), th = (a.s > 0 ? 0.25 : Math.PI - 0.25) + a.at * 0.8;
      P.set(Math.cos(th) * R, Math.sin(th) * R, lift).applyMatrix4(wheelTilt.matrix); a.hand.position.copy(P); a.hand.quaternion.copy(wheelTilt.quaternion).multiply(Q.setFromAxisAngle(new THREE.Vector3(0, 0, 1), th + (a.s > 0 ? 0 : Math.PI)));
      const wrist = [P.x + a.s * 0.012, P.y - 0.012, P.z + 0.05], { joint, end } = solveLimb(a.shoulder, wrist, 0.29, 0.27, [a.s * 0.75, -1, 0.1]);
      stretch(a.up, a.shoulder, joint); stretch(a.low, joint, end); stretch(a.cuff, end.map((q, i) => q + (joint[i] - end[i]) * 0.14), [P.x, P.y, P.z + 0.02]);
    }
  };
  const move = turn => { turner?.turn(turn, axis); drive(turn); };
  move(0); g.traverse(o => { o.castShadow = o.receiveShadow = false; });
  return { group: g, eye, drive: move, arms, hub: wheelTilt, rim: R };
}
