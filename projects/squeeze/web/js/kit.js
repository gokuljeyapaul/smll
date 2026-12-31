// Shared materials, boxes and mesh merging.
import * as THREE from '../vendor/three.module.min.js';

const mats = new Map();
export function mat(color, { physical, ...o } = {}) {
  const k = color + (physical ? 'p' : '') + JSON.stringify(o);
  if (!mats.has(k)) mats.set(k, new THREE[physical ? 'MeshPhysicalMaterial' : 'MeshStandardMaterial']({ color, roughness: 0.85, ...o }));
  return mats.get(k);
}
export const glow = (c, power) => mat(c, { emissive: c, emissiveIntensity: power, roughness: 0.3 });
export function box(w, h, l, m, x = 0, y = 0, z = 0) { const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, l), m); b.position.set(x, y, z); b.castShadow = b.receiveShadow = true; return b; }

// Merge everything that shares a material into one mesh, so a detailed car costs a handful of draws.
export function bake(group, separate = () => false) {
  group.updateMatrixWorld(true);
  const inverse = group.matrixWorld.clone().invert(), sets = new Map(), out = new THREE.Group();
  group.traverse(o => { if (!o.isMesh) return; const alone = separate(o), k = alone ? o.uuid : o.material.uuid; if (!sets.has(k)) sets.set(k, { m: o.material, alone, list: [] }); sets.get(k).list.push(o); });
  for (const { m, alone, list } of sets.values()) {
    const data = { position: [], normal: [], uv: [] };
    for (const o of list) { const g = (o.geometry.index ? o.geometry.toNonIndexed() : o.geometry.clone()).applyMatrix4(new THREE.Matrix4().multiplyMatrices(inverse, o.matrixWorld)); data.position.push(g.attributes.position.array); data.normal.push(g.attributes.normal.array); data.uv.push(g.attributes.uv?.array ?? new Float32Array(g.attributes.position.count * 2)); }
    const g = new THREE.BufferGeometry(); for (const [k, size] of [['position', 3], ['normal', 3], ['uv', 2]]) { const a = new Float32Array(data[k].reduce((n, x) => n + x.length, 0)); let i = 0; for (const x of data[k]) { a.set(x, i); i += x.length; } g.setAttribute(k, new THREE.BufferAttribute(a, size)); }
    const mesh = new THREE.Mesh(g, m); mesh.castShadow = mesh.receiveShadow = true; mesh.userData.skin = alone; out.add(mesh);
  }
  return out;
}
export function canvasTexture(w, h, draw, repeat) {
  const c = document.createElement('canvas'); c.width = w; c.height = h; draw(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; if (repeat) { t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(...repeat); } return t;
}
export function stripes(a, b, n = 8) { return canvasTexture(n * 32, 32, (g, w, h) => { for (let i = 0; i < n; i++) { g.fillStyle = i % 2 ? a : b; g.fillRect(i * 32, 0, 32, h); } }); }
