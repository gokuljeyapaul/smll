// Loads 3D models and photographed surfaces, once each, and hands out ready-to-place parts.
import * as THREE from '../vendor/three.module.min.js';
import { GLTFLoader } from '../vendor/GLTFLoader.js';
import { MeshoptDecoder } from '../vendor/meshopt_decoder.module.js';

const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder), models = new Map(), pictures = new Map(), images = new THREE.TextureLoader();
export const GLASS = /glass|lambert3SG/i, PAINTS = /WolfPaintBlue|GolfPaintClean/;

// A model becomes a flat list of parts, each with its place in the vehicle. Wheels and the steering
// wheel keep a hub, so they can turn.
export function model(name) {
  if (!models.has(name)) models.set(name, loader.loadAsync(`models/${name}.glb`).then(g => {
    g.scene.updateMatrixWorld(true); const parts = [], box = new THREE.Box3();
    g.scene.traverse(o => {
      if (!o.isMesh) return; let n = o; while (n.parent && n.parent !== g.scene) n = n.parent; const id = n.name, geometry = o.geometry; geometry.computeBoundingBox(); const b = geometry.boundingBox.clone().applyMatrix4(o.matrixWorld); box.union(b); const m = o.material;
      if (m.map) m.map.anisotropy = 8; m.envMapIntensity = 1; const glass = GLASS.test(m.name); if (m.transparent && !glass) { m.transparent = false; m.alphaTest = 0.35; m.depthWrite = true; } if (glass) { m.transparent = true; m.opacity = Math.min(m.opacity, 0.42); m.roughness = 0.05; m.metalness = 0.1; m.depthWrite = false; }
      parts.push({ id, geometry, material: m, matrix: o.matrixWorld.clone(), hub: b.getCenter(new THREE.Vector3()), r: (b.max.y - b.min.y) / 2, wheel: /wheel_/.test(id), front: /wheel_f/.test(id), trailer: /trailer/.test(id), steer: id === 'steer', glass, paint: PAINTS.test(m.name) });
    });
    // Every part of one wheel turns about the same hub: the widest part of it.
    for (const p of parts) if (p.wheel || p.steer) { const best = parts.filter(q => q.id === p.id).reduce((a, b) => b.r > a.r ? b : a); p.hub = best.hub; p.r = best.r; }
    return { name, parts, box, scene: g.scene };
  }));
  return models.get(name);
}
const picture = (f, colour, own) => { const k = f + (own ?? ''); if (!pictures.has(k)) pictures.set(k, images.loadAsync(`textures/${f}.webp`).then(t => { t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = 8; if (colour) t.colorSpace = THREE.SRGBColorSpace; return t; })); return pictures.get(k); };
export async function surface(name) { const [map, normalMap, rough] = await Promise.all([picture(name, true), picture(name + '_n'), picture(name + '_r')]); return { map, normalMap, roughnessMap: rough }; }

const FAR = n => n.replace('_lo', '') + '_far', THIN = new Set(['sedan_lo', 'classic_lo', 'taxi_lo', 'safari_lo', 'pickup_lo', 'ambulance_lo', 'bus', 'moto', 'trike', 'hatch']);
export const farOf = n => THIN.has(n) ? FAR(n) : null;
export const MODEL_OF = { sedan: 'sedan_lo', hatch: 'hatch', modern: 'modern', classic: 'classic_lo', taxi: 'taxi_lo', safari: 'safari_lo', pickup: 'pickup_lo', bus: 'bus', ambulance: 'ambulance_lo', tractor: 'lorry', trailer: 'lorry', auto: 'trike', bike: 'moto', cow: 'cow' };

// Everything one street or shift needs. `tell` hears how far along it is.
export async function gather(names, surfaces, tell = () => {}) {
  let done = 0; const all = names.length + surfaces.length, step = p => p.then(v => { tell(++done / all); return v; });
  const [m, s] = await Promise.all([Promise.all(names.map(n => step(model(n)))), Promise.all(surfaces.map(n => step(surface(n))))]);
  return { models: Object.fromEntries(names.map((n, i) => [n, m[i]])), surfaces: Object.fromEntries(surfaces.map((n, i) => [n, s[i]])) };
}

// Many copies of a still thing in a handful of draws. `places` are matrices.
export function scatter(kit, places, { tint, shadow = true, max = Infinity } = {}) {
  const g = new THREE.Group(), M = new THREE.Matrix4(); if (!places.length) return g;
  for (const p of kit.parts) { const mesh = new THREE.InstancedMesh(p.geometry, p.material, Math.min(max, places.length)); for (let i = 0; i < mesh.count; i++) { mesh.setMatrixAt(i, M.multiplyMatrices(places[i], p.matrix)); if (tint) mesh.setColorAt(i, tint(i)); } mesh.castShadow = shadow; mesh.receiveShadow = true; mesh.computeBoundingSphere(); g.add(mesh); }
  return g;
}
// The same, cut into patches of ground, so whatever is out of view costs nothing.
export function patches(kit, places, size = 90, opts) { const cells = new Map(), g = new THREE.Group(); for (const p of places) { const k = `${Math.floor(p.elements[12] / size)},${Math.floor(p.elements[14] / size)}`; if (!cells.has(k)) cells.set(k, []); cells.get(k).push(p); } for (const l of cells.values()) g.add(scatter(kit, l, opts)); return g; }
export const at = (x, y, z, r = 0, s = 1) => new THREE.Matrix4().compose(new THREE.Vector3(x, y, z), new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), r), typeof s === 'number' ? new THREE.Vector3(s, s, s) : new THREE.Vector3(...s));

// Every vehicle on the road, drawn as instances: whole cars, but only a few draws per model.
export class Fleet {
  constructor(kits, things) {
    this.group = new THREE.Group(); this.kinds = new Map(); this.tmp = [0, 1, 2, 3, 4].map(() => new THREE.Matrix4()); this.v = new THREE.Vector3();
    things.forEach((t, i) => { if (!t.model) return; if (!this.kinds.has(t.model)) this.kinds.set(t.model, { list: [], meshes: [] }); this.kinds.get(t.model).list.push(i); });
    for (const [name, k] of this.kinds) {
      const kit = kits[MODEL_OF[name]]; k.shift = name === 'tractor' ? 4.93 : name === 'trailer' ? -1.75 : 0; k.scale = name === 'auto' ? 0.9 : name === 'bike' ? 0.84 : 1;
      // Close cars get every detail; far ones the same shape with a tenth of the triangles, in the same paint.
      k.distant = []; for (const [parts, into] of [[kit.parts, k.meshes], [kits[FAR(MODEL_OF[name])]?.parts ?? [], k.distant]]) for (const p of parts) {
        if (name === 'trailer' ? !p.trailer : p.trailer) continue; const like = kit.parts.find(q => q.material.name === p.material.name) ?? p, paint = like.paint, atlas = !kit.parts.some(q => q.paint) && !p.wheel && !like.glass && ['sedan', 'classic', 'safari', 'pickup'].includes(name), mesh = new THREE.InstancedMesh(p.geometry, paint ? white(like.material) : like.material, k.list.length);
        mesh.frustumCulled = false; mesh.castShadow = !like.glass; mesh.receiveShadow = true; mesh.count = 0; if (paint || atlas) mesh.setColorAt(0, new THREE.Color('#fff')); into.push({ mesh, p, colour: paint ? 1 : atlas ? 0.4 : 0 }); this.group.add(mesh);
      }
      k.colours = k.list.map(i => new THREE.Color(things[i].c ?? '#d9d6cc'));
    }
    this.spin = new Float32Array(things.length);
  }
  // `place(i)` gives [x, y, z, heading, pitch] for thing i; `run(i)` how far it rolled.
  draw(place, run, near, reach, close = 30) {
    const [A, B, C, D, E] = this.tmp, e = new THREE.Euler(0, 0, 0, 'YXZ'), q = new THREE.Quaternion(), one = new THREE.Vector3(1, 1, 1), white = new THREE.Color('#fff'), col = new THREE.Color();
    for (const k of this.kinds.values()) {
      let n = 0, m = 0; one.setScalar(k.scale);
      k.list.forEach((i, j) => {
        const [x, y, z, h, pitch] = place(i); const off = Math.hypot(x - near[0], z - near[1]); if (off > reach) return; const far = off > close && k.distant.length, slot = far ? m++ : n++; A.compose(this.v.set(x, y, z), q.setFromEuler(e.set(pitch, h, 0)), one); if (k.shift) A.multiply(B.makeTranslation(0, 0, k.shift)); this.spin[i] -= run(i);
        for (const { mesh, p, colour } of far ? k.distant : k.meshes) { if (p.wheel) { B.makeTranslation(p.hub.x, p.hub.y, p.hub.z).multiply(C.makeRotationX(this.spin[i] / p.r)).multiply(D.makeTranslation(-p.hub.x, -p.hub.y, -p.hub.z)).multiply(p.matrix); E.multiplyMatrices(A, B); } else E.multiplyMatrices(A, p.matrix); mesh.setMatrixAt(slot, E); if (colour) mesh.setColorAt(slot, col.lerpColors(white, k.colours[j], colour)); }
      });
      for (const [set, count] of [[k.meshes, n], [k.distant, m]]) for (const { mesh, colour } of set) { mesh.count = count; mesh.visible = count > 0; mesh.instanceMatrix.needsUpdate = true; if (colour) mesh.instanceColor.needsUpdate = true; }
    }
  }
}
const whites = new Map();
function white(m) { if (!whites.has(m)) { const c = m.clone(); c.color.set('#fff'); c.metalness = 0.35; c.roughness = 0.3; whites.set(m, c); } return whites.get(m); }

// One vehicle you can open the door of: separate meshes, a body that dents, wheels and a wheel that turn.
export function vehicleOf(kit, scale = 1, { trailer = false } = {}) {
  const g = new THREE.Group(), wheels = [], M = new THREE.Matrix4(), R = new THREE.Matrix4(), S = new THREE.Matrix4(); let steer = null;
  for (const p of kit.parts) {
    if (p.trailer !== trailer) continue; let geometry = p.geometry, m = p.material, mesh;
    if (p.wheel || p.steer) { mesh = new THREE.Mesh(geometry, m); mesh.matrixAutoUpdate = false; mesh.matrix.copy(p.matrix); mesh.userData.part = p; if (p.steer) (steer ??= []).push(mesh); else wheels.push(mesh); }
    else { geometry = plain(geometry, p.matrix); mesh = new THREE.Mesh(geometry, m); mesh.userData.skin = !p.glass; }
    mesh.castShadow = !p.glass; mesh.receiveShadow = true; mesh.userData.glass = p.glass; g.add(mesh);
  }
  g.scale.setScalar(scale);
  const hub = (mesh, rot) => { const p = mesh.userData.part, h = p.hub; mesh.matrix.makeTranslation(h.x, h.y, h.z).multiply(rot).multiply(M.makeTranslation(-h.x, -h.y, -h.z)).multiply(p.matrix); mesh.matrixWorldNeedsUpdate = true; };
  return { group: g, wheels, steer, roll(angle, turn) { for (const w of wheels) { const p = w.userData.part; hub(w, R.makeRotationY(p.front ? turn : 0).multiply(S.makeRotationX(-angle / (p.r * scale)))); } }, turn(a, tilt) { for (const w of steer ?? []) hub(w, R.makeRotationAxis(tilt, a)); } };
}
// Packed geometry, unpacked into plain numbers in the vehicle's own space.
export function plain(g, matrix) {
  const o = new THREE.BufferGeometry(); for (const k of ['position', 'normal', 'uv']) { const a = g.attributes[k]; if (!a) continue; const f = new Float32Array(a.count * a.itemSize); for (let i = 0; i < a.count; i++) for (let c = 0; c < a.itemSize; c++) f[i * a.itemSize + c] = a.getComponent(i, c); o.setAttribute(k, new THREE.BufferAttribute(f, a.itemSize)); }
  if (g.index) o.setIndex(g.index.clone()); return o.applyMatrix4(matrix);
}
