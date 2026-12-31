// The driver's own arms: a modelled pair with bones. Fingers close round the rim once; elbows and
// wrists are solved every frame so the hands stay on the wheel.
import * as THREE from '../vendor/three.module.min.js';
import { solveLimb } from './ik.js';

const V = (...a) => new THREE.Vector3(...a), SIZE = 0.0105;
const basis = (f, u) => { const a = f.clone().normalize(), s = V().crossVectors(u, a).normalize(), b = V().crossVectors(a, s); return new THREE.Matrix4().makeBasis(s, b, a); };
const turnTo = (from, to) => new THREE.Quaternion().setFromRotationMatrix(to.clone().multiply(from.clone().transpose()));

export function driverArms(kit, shoulders) {
  const rig = new THREE.Group(); rig.rotation.y = Math.PI; rig.scale.setScalar(SIZE); rig.add(kit.scene); kit.scene.updateMatrixWorld(true); rig.updateMatrixWorld(true);
  const bones = {}; kit.scene.traverse(o => { if (o.isBone) { bones[o.name.replace(/_\d+$/, '')] = o; o.userData.rest ??= o.quaternion.clone(); o.userData.place ??= o.position.clone(); o.quaternion.copy(o.userData.rest); o.position.copy(o.userData.place); } if (o.isMesh) { o.frustumCulled = false; o.castShadow = o.receiveShadow = false; } }); rig.updateMatrixWorld(true);
  const P = b => b.getWorldPosition(V()), Q = b => b.getWorldQuaternion(new THREE.Quaternion());
  const arms = [-1, 1].map((s, i) => {
    const k = s < 0 ? 'L_' : 'R_', b = n => bones[k + n], arm = b('arm'), elbow = b('elbow'), wrist = b('wrist'), a = P(arm), e = P(elbow), w = P(wrist);
    // The hand's own directions at rest: f along the fingers, u from little finger to index, p out of the palm.
    const f = P(b('middle1')).sub(w).normalize(), u = P(b('point1')).sub(P(b('pink1'))); u.addScaledVector(f, -u.dot(f)).normalize(); const p = V().crossVectors(f, u); if (p.dot(P(b('middle4')).sub(P(b('middle1')))) < 0) p.negate();
    const axis = V().crossVectors(f, p).normalize(), knuckles = P(b('point1')).add(P(b('pink1'))).multiplyScalar(0.5), curl = (n, angle, about = axis) => { const o = b(n), q = Q(o.parent), r = new THREE.Quaternion().setFromAxisAngle(about, angle); o.quaternion.premultiply(q.clone().invert().multiply(r).multiply(q)); };
    const rest = { a: Q(arm), e: Q(elbow), w: Q(wrist) }, parent = Q(arm.parent), inside = arm.parent.matrixWorld.clone().invert(), pole = V().crossVectors(e.clone().sub(a), w.clone().sub(e)).normalize();
    // Each joint is set from its resting place, last joint first, so the ones before it carry it along.
    for (const [n, c] of [['point', [0.7, 1.08, 0.7]], ['middle', [0.78, 1.1, 0.7]], ['ring', [0.78, 1.1, 0.7]], ['pink', [0.78, 0.95, 0.62]]]) for (const j of [3, 2, 1]) curl(n + j, c[j - 1]);
    curl('thumb3', 0.35, u.clone().multiplyScalar(-Math.sign(axis.dot(u)) || 1)); curl('thumb2', 0.25, f.clone().multiplyScalar(s));
    // Where the middle of the rim sits in the fist, measured from the wrist.
    const hold = knuckles.sub(w).addScaledVector(p, 0.026).addScaledVector(f, 0.004);
    return { s, shoulder: shoulders[i], arm, elbow, wrist, l1: a.distanceTo(e), l2: e.distanceTo(w), upper: basis(e.clone().sub(a), pole), lower: basis(w.clone().sub(e), pole), hand: { position: V() }, frame: basis(f, u), f, u, hold, rest, parent, inside, at: 0 };
  });
  const M = new THREE.Matrix4(), T = V();
  // Put one fist on the rim: `grip` is the point on the rim, `along` the rim's direction there, `reach` where the fingers point.
  const place = (a, grip, along, reach) => {
    const want = basis(reach, along), R = turnTo(a.frame, want), off = a.hold.clone().applyQuaternion(R), target = T.copy(grip).sub(off).toArray(), root = V(...a.shoulder), far = root.distanceTo(T), most = (a.l1 + a.l2) * 0.97;
    // A long reach brings the shoulder forward, as it does in a real seat.
    if (far > most) root.lerp(T, 1 - most / far); const { joint, end } = solveLimb(root.toArray(), target, a.l1, a.l2, [a.s * 0.8, -1, 0.15]), S = root, J = V(...joint), E = V(...end), out = V().crossVectors(J.clone().sub(S), E.clone().sub(J)).normalize();
    const q1 = turnTo(a.upper, basis(J.clone().sub(S), out)).multiply(a.rest.a), q2 = turnTo(a.lower, basis(E.clone().sub(J), out)).multiply(a.rest.e), q3 = R.multiply(a.rest.w);
    a.arm.position.copy(S.applyMatrix4(a.inside)); a.arm.quaternion.copy(a.parent).invert().multiply(q1); a.elbow.quaternion.copy(q1).invert().multiply(q2); a.wrist.quaternion.copy(q2).invert().multiply(q3); a.hand.position.copy(E).add(off);
  };
  return { rig, arms, place };
}
