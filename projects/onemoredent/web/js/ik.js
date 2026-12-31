// Two-bone inverse kinematics, solved in closed form: the driver's arms and the cow's legs.
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], len = a => Math.hypot(...a), unit = a => { const l = len(a) || 1; return a.map(v => v / l); };

// `pole` is the way the joint should bend. Out-of-reach targets stretch the limb straight at them.
export function solveLimb(root, target, l1, l2, pole) {
  const to = sub(target, root), want = len(to), dir = unit(to), d = Math.min(Math.max(want, Math.abs(l1 - l2) + 1e-6), l1 + l2 - 1e-6);
  const along = (l1 * l1 - l2 * l2 + d * d) / (2 * d), out = Math.sqrt(Math.max(0, l1 * l1 - along * along));
  let side = add(pole, dir, -dot(pole, dir));
  if (len(side) < 1e-6) side = Math.abs(dir[1]) < 0.9 ? add([0, 1, 0], dir, -dir[1]) : add([1, 0, 0], dir, -dir[0]);
  return { joint: add(add(root, dir, along), unit(side), out), end: d === want ? [...target] : add(root, dir, d) };
}
