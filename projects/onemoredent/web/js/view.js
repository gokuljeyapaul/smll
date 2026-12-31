// Draws a level: driver's seat with three working mirrors, or straight down from above.
import * as THREE from '../vendor/three.module.min.js';
import { prop, vehicle, cockpit, mat, canvasTexture, stripes, box } from './models.js';
import { X, Z, H, V, STEER, WHEELS, RAD } from './core.js';

const EXTERIOR = 1, INTERIOR = 2;
const THEMES = {
  street: { sky: ['#8fc3dc', '#f7dfb8'], fog: '#f1dcb9', near: 40, far: 120, sun: '#ffe2ae', power: 3.1, dir: [-14, 17, 12], fill: ['#cfe6f2', '#a98a68', 1.1], ground: '#c8a983', road: '#67646a' },
  lot: { sky: ['#7fbbe0', '#e9efe9'], fog: '#e3e9e4', near: 45, far: 130, sun: '#fff1d2', power: 3.2, dir: [12, 20, 10], fill: ['#d5e9f5', '#9c927f', 1.2], ground: '#bfae92', road: '#6f6d70' },
  wet: { sky: ['#8c9aa6', '#cfd3d0'], fog: '#c3c9c8', near: 22, far: 85, sun: '#f2f1ea', power: 1.2, dir: [8, 20, 9], fill: ['#d7e0e6', '#7c776e', 1.9], ground: '#8f8069', road: '#4b4c52' },
  basement: { sky: ['#34383c', '#34383c'], fog: '#34383c', near: 16, far: 46, sun: '#fff4dc', power: 0.9, dir: [2, 14, 3], fill: ['#e9efe9', '#6f6a60', 1.25], ground: '#83807a', road: '#83807a' },
};

export class View {
  constructor(canvas) {
    const r = this.r = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
    r.shadowMap.enabled = true; r.shadowMap.type = THREE.PCFSoftShadowMap; r.shadowMap.autoUpdate = false;
    r.toneMapping = THREE.ACESFilmicToneMapping; r.toneMappingExposure = 1.05; r.autoClear = false;
    this.cam = new THREE.PerspectiveCamera(60, 1, 0.05, 300);
    this.look = { yaw: 0, pitch: 0 }; this.shake = 0; this.top = this.hero = false; this.topPos = new THREE.Vector3(); this.marks = [];
    this.hud = new THREE.Scene(); this.hudCam = new THREE.OrthographicCamera(0, 1, 1, 0, -10, 10);
    this.mirrors = [['centre', 26, 3.5], ['left', 34, 1.45], ['right', 34, 1.45]].map(([name, fov, aspect]) => {
      const rt = new THREE.WebGLRenderTarget(name === 'centre' ? 672 : 384, name === 'centre' ? 192 : 265, { type: THREE.HalfFloatType, samples: 4 });
      const cam = new THREE.PerspectiveCamera(fov, aspect, 0.05, 160);
      cam.layers.enable(name === 'centre' ? 0 : EXTERIOR);
      const g = new THREE.Group();
      const shell = new THREE.Mesh(rounded(aspect, 1, 0.24, 0.075), new THREE.MeshBasicMaterial({ color: '#17181a', toneMapped: false }));
      const face = new THREE.Mesh(rounded(aspect, 1, 0.2, 0, true), new THREE.MeshBasicMaterial({ map: rt.texture }));
      face.position.z = 1; g.add(shell, face); this.hud.add(g);
      return { name, rt, cam, g, aspect };
    });
    this.resize();
  }
  resize() {
    const c = this.r.domElement, w = c.clientWidth || innerWidth, h = c.clientHeight || innerHeight;
    this.r.setPixelRatio(Math.min(devicePixelRatio || 1, 2)); this.r.setSize(w, h, false);
    this.w = w; this.h = h; this.cam.aspect = w / h;
    Object.assign(this.hudCam, { right: w, top: h }); this.hudCam.updateProjectionMatrix();
    const wide = w > h, cw = Math.min(w * (wide ? 0.3 : 0.62), 430), sh = Math.min(h * (wide ? 0.21 : 0.13), 170), pad = Math.max(12, w * 0.014);
    for (const m of this.mirrors) {
      const k = m.name === 'centre' ? cw / m.aspect : sh; m.g.scale.set(k, k, 1);
      const y = wide ? h * 0.57 : h * 0.66;
      m.g.position.set(m.name === 'centre' ? w / 2 : m.name === 'left' ? pad + sh * m.aspect / 2 + 6 : w - pad - sh * m.aspect / 2 - 6, m.name === 'centre' ? h - k / 2 - (wide ? 14 : 126) : y, 0);
    }
  }
  load(level, built) {
    this.scene?.traverse(o => { o.geometry?.dispose(); });
    const T = this.T = THEMES[level.theme] ?? THEMES.street, s = this.scene = new THREE.Scene();
    this.level = level; this.built = built;
    s.background = canvasTexture(4, 256, (g, w, h) => { const l = g.createLinearGradient(0, 0, 0, h); l.addColorStop(0, T.sky[0]); l.addColorStop(0.62, T.sky[1]); g.fillStyle = l; g.fillRect(0, 0, w, h); });
    s.fog = new THREE.Fog(T.fog, T.near, T.far);
    s.environment = this.environment(T); s.environmentIntensity = 0.45;
    s.add(new THREE.HemisphereLight(...T.fill));
    const sun = this.sun = new THREE.DirectionalLight(T.sun, T.power);
    sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.03;
    Object.assign(sun.shadow.camera, { left: -22, right: 22, top: 22, bottom: -22, near: 1, far: 70 }); s.add(sun, sun.target);

    this.flat(0, 0, 320, 320, 0, -0.03, mat(T.ground, { roughness: 1 }));
    const speckle = canvasTexture(256, 256, (g) => { g.fillStyle = '#fff'; g.fillRect(0, 0, 256, 256); let n = 7; for (let i = 0; i < 5200; i++) { n = (n * 16807) % 2147483647; const v = 150 + n % 105; g.fillStyle = `rgba(${v},${v},${v},.5)`; g.fillRect(n % 256, (n >> 9) % 256, 2, 2); } });
    level.ground.forEach((p, i) => {
      const t = speckle.clone(); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(p.w / 3, p.l / 3);
      const c = p.t === 'concrete' && level.theme !== 'basement' ? '#b9b1a2' : T.road;
      this.flat(p.x, p.z, p.w, p.l, p.r, -0.02 + i * 0.004, new THREE.MeshStandardMaterial({ color: c, map: t, roughness: level.theme === 'wet' ? 0.42 : 0.94 }));
      if (p.t === 'road') this.centreLine(p);
    });
    for (const b of level.bays ?? []) for (let i = 0; i <= b.n; i++) this.flat(b.x + (i - 0.5) * b.w, b.z, 0.09, b.l, 0, 0.006, mat('#efeadb'));
    for (const z of level.zones ?? []) this.zone(z);
    this.goal(level.goal);
    this.tall = [];
    this.things = built.things.map((p, i) => {
      const g = prop(p, i); g.position.set(p.x, 0, p.z); g.rotation.y = (p.r ?? 0) * RAD; s.add(g);
      if (g.userData.tall) this.tall.push(g);
      return g;
    });
    if (level.theme === 'basement') this.ceiling();
    const v = built.vehicle, l = v.front + v.rear, mid = (v.front - v.rear) / 2, kind = level.vehicle;
    this.car = new THREE.Group(); this.car.rotation.order = 'YXZ'; s.add(this.car);
    this.shell = vehicle(kind, v.color, { w: v.halfW * 2, l, h: v.height, axleFront: v.wheelbase - mid, axleRear: mid });
    this.shell.position.z = -mid; this.shell.traverse(o => o.layers.set(EXTERIOR)); this.car.add(this.shell);
    this.cockpit = cockpit(v); this.cockpit.group.traverse(o => o.layers.set(INTERIOR)); this.car.add(this.cockpit.group);
    const e = this.cockpit.eye, place = { centre: [0, e.y + 0.12, e.z - 0.1, 0, -0.035], left: [-v.halfW - 0.16, e.y - 0.1, e.z - 0.62, -0.2, -0.13], right: [v.halfW + 0.16, e.y - 0.1, e.z - 0.62, 0.2, -0.13] };
    for (const m of this.mirrors) { const [x, y, z, yaw, pitch] = place[m.name]; this.car.add(m.cam); m.cam.position.set(x, y, z); m.cam.rotation.set(pitch, Math.PI + yaw, 0, 'YXZ'); }
    this.marks = []; this.topPos.set(0, 0, 0); this.look.yaw = this.look.pitch = 0; this.snap = true;
  }
  environment(T) {
    const p = new THREE.PMREMGenerator(this.r), s = new THREE.Scene();
    s.add(new THREE.Mesh(new THREE.SphereGeometry(10, 24, 16), new THREE.MeshBasicMaterial({ side: THREE.BackSide, map: canvasTexture(8, 128, (g, w, h) => { const l = g.createLinearGradient(0, 0, 0, h); l.addColorStop(0, '#fff'); l.addColorStop(0.3, T.sky[0]); l.addColorStop(0.49, T.sky[1]); l.addColorStop(0.52, T.ground); l.addColorStop(1, '#3b342c'); g.fillStyle = l; g.fillRect(0, 0, w, h); }) })));
    this.env?.dispose(); this.env = p.fromScene(s); p.dispose();
    return this.env.texture;
  }
  flat(x, z, w, l, r, y, m) {
    const f = new THREE.Mesh(new THREE.PlaneGeometry(w, l).rotateX(-Math.PI / 2), m);
    f.position.set(x, y, z); f.rotation.y = (r ?? 0) * RAD; f.receiveShadow = true; this.scene.add(f);
    return f;
  }
  centreLine(p) {
    const along = p.w > p.l, n = Math.floor(Math.max(p.w, p.l) / 4);
    for (let i = 0; i < n; i++) { const d = (i - (n - 1) / 2) * 4; this.flat(p.x + (along ? d : 0), p.z + (along ? 0 : d), along ? 1.8 : 0.1, along ? 0.1 : 1.8, 0, 0.004, mat('#efeadb')); }
  }
  zone(z) {
    if (z.t === 'breaker') {
      const m = new THREE.MeshStandardMaterial({ map: stripes('#f0bf2c', '#26262a', 14), roughness: 0.9 });
      const b = new THREE.Mesh(new THREE.PlaneGeometry(z.w, z.l, 1, 12).rotateX(-Math.PI / 2), m), a = b.geometry.attributes.position;
      for (let i = 0; i < a.count; i++) a.setY(i, 0.012 + 0.1 * Math.cos(a.getZ(i) / z.l * Math.PI) ** 2);
      b.geometry.computeVertexNormals(); b.position.set(z.x, 0, z.z); b.rotation.y = (z.r ?? 0) * RAD; b.receiveShadow = true; this.scene.add(b);
    } else if (z.t === 'pothole') {
      this.blob(z, 1.12, 0.007, mat('#77706a', { roughness: 1 })); this.blob(z, 0.92, 0.01, mat('#2a2624', { roughness: 1 })); this.blob({ ...z, x: z.x + 0.08, z: z.z + 0.1 }, 0.6, 0.012, mat('#3c322a', { roughness: 0.25 }));
    } else if (z.t === 'water') this.blob(z, 1, 0.009, mat('#5e7078', { roughness: 0.04, metalness: 0.75, transparent: true, opacity: 0.82 }));
    else {
      this.blob(z, 1, 0.007, mat('#a08a6c', { roughness: 1 }));
      const n = 150, r = new THREE.InstancedMesh(new THREE.DodecahedronGeometry(0.05), mat('#8d7b64'), n), m = new THREE.Matrix4();
      for (let i = 0; i < n; i++) { const a = i * 2.399, d = Math.sqrt(i / n) * 0.92; m.makeTranslation(z.x + Math.cos(a) * d * z.w / 2, 0.02, z.z + Math.sin(a) * d * z.l / 2); r.setMatrixAt(i, m); }
      this.scene.add(r);
    }
  }
  blob(z, k, y, m) {
    const s = new THREE.Shape();
    for (let i = 0; i < 28; i++) { const a = i / 28 * Math.PI * 2, r = k * (0.93 + 0.09 * Math.sin(a * 3 + z.x) + 0.05 * Math.sin(a * 7 + z.z)); s[i ? 'lineTo' : 'moveTo'](Math.cos(a) * r * z.w / 2, Math.sin(a) * r * z.l / 2); }
    const b = new THREE.Mesh(new THREE.ShapeGeometry(s).rotateX(-Math.PI / 2), m); b.position.set(z.x, y, z.z); b.receiveShadow = true; this.scene.add(b);
  }
  goal(g) {
    const t = canvasTexture(256, Math.round(256 * g.l / g.w), (c, w, h) => {
      c.fillStyle = 'rgba(28,98,196,.62)'; c.fillRect(0, 0, w, h); c.strokeStyle = '#fff'; c.lineWidth = 12; c.strokeRect(10, 10, w - 20, h - 20);
      c.fillStyle = '#fff'; c.textAlign = 'center'; c.textBaseline = 'middle';
      if (g.type === 'park') { c.font = '800 150px Overpass, sans-serif'; c.fillText('P', w / 2, h * 0.55); }
      if (g.type === 'reach' || g.nose) for (const y of g.type === 'reach' ? [0.28, 0.5, 0.72] : [0.2]) { c.beginPath(); c.moveTo(w / 2 - 60, h * y + 26); c.lineTo(w / 2, h * y - 26); c.lineTo(w / 2 + 60, h * y + 26); c.lineWidth = 18; c.stroke(); }
    });
    this.bay = this.flat(g.x, g.z, g.w, g.l, g.r, 0.016, new THREE.MeshBasicMaterial({ map: t, transparent: true, depthWrite: false }));
    const sign = new THREE.Sprite(new THREE.SpriteMaterial({ fog: false, map: canvasTexture(128, 128, c => {
      c.fillStyle = '#fff'; c.beginPath(); c.roundRect(0, 0, 128, 128, 20); c.fill(); c.fillStyle = '#1c62c4'; c.beginPath(); c.roundRect(7, 7, 114, 114, 15); c.fill();
      c.fillStyle = c.strokeStyle = '#fff'; c.textAlign = 'center'; c.textBaseline = 'middle'; c.font = '800 92px Overpass, sans-serif';
      if (g.type === 'park') c.fillText('P', 64, 70); else { c.lineWidth = 13; c.beginPath(); c.moveTo(64, 100); c.lineTo(64, 32); c.moveTo(34, 60); c.lineTo(64, 30); c.lineTo(94, 60); c.stroke(); }
    }) }));
    sign.scale.setScalar(0.62); sign.position.set(g.x, 2.35, g.z); this.scene.add(sign); this.sign = sign;
  }
  ceiling() {
    const c = this.roof = new THREE.Group(), g = this.level.ground[0], tube = new THREE.MeshBasicMaterial({ color: '#fffbe9' });
    c.add(box(g.w, 0.2, g.l, mat('#8f8d86'), 0, 3.1, 0));
    for (let x = -9; x <= 9; x += 4.5) c.add(box(1.5, 0.05, 0.12, tube, x, 2.95, 0));
    for (const y of [-1.9, 1.9]) c.add(box(g.w, 0.14, 0.14, mat('#c3392d'), 0, 2.8, y));
    c.traverse(o => { o.castShadow = false; }); this.scene.add(c);
    for (const x of [-7, 0, 7]) { const l = new THREE.PointLight('#fff3d6', 14, 14, 1.6); l.position.set(x, 2.6, 0); this.scene.add(l); }
  }
  mark(s) {
    const w = this.built.vehicle, p = w.front * 0.5, x = s[X] - Math.sin(s[H]) * p, z = s[Z] - Math.cos(s[H]) * p;
    for (const a of [45, -45]) this.marks.push(this.flat(x, z, 0.16, 1.5, a + s[H] / RAD, 0.02, mat('#d3342b', { transparent: true, opacity: 0.75 })));
    while (this.marks.length > 16) this.scene.remove(this.marks.shift());
  }
  get inside() { return !this.top && !this.hero; }
  draw(sim, dt) {
    const s = sim.s, r = this.r, ck = this.cockpit, [fl, fr, rl, rr] = s.subarray(WHEELS, WHEELS + 4), v = this.built.vehicle;
    this.car.position.set(s[X], (fl + fr + rl + rr) / 4, s[Z]);
    const squat = this.squat = (this.squat ?? 0) * 0.9 + ((s[V] - (this.v0 ?? 0)) / Math.max(dt, 0.004)) * 0.1; this.v0 = s[V];
    this.car.rotation.set(((fl + fr) - (rl + rr)) / 2 / v.wheelbase + Math.max(-0.02, Math.min(0.02, squat * 0.003)), s[H], ((fr + rr) - (fl + rl)) / 2 / (v.halfW * 2));
    for (const w of this.shell.userData.front) w.rotation.y = s[STEER];
    ck.wheel.rotation.z = s[STEER] * 9; ck.needle.rotation.z = 2.1 - Math.abs(s[V]) * 3.6 / 40 * 4.2;
    for (let i = 0; i < sim.nMover; i++) { const o = sim.movers[i * 12 + 7], g = this.things[o], a = sim.obs; g.position.set(a[o * 6], 0, a[o * 6 + 1]); g.rotation.y = a[o * 6 + 4]; }
    this.sun.position.set(s[X] + this.T.dir[0], this.T.dir[1], s[Z] + this.T.dir[2]); this.sun.target.position.set(s[X], 0, s[Z]);
    this.shake *= Math.exp(-dt * 7);
    this.cam.clearViewOffset();
    const j = () => (Math.random() - 0.5) * this.shake, c = this.cam;
    for (const g of this.tall) g.scale.y = this.top && !this.hero ? 0.12 : 1;
    if (this.roof) this.roof.visible = (this.hero || !this.top) && this.level.theme === 'basement';
    this.scene.updateMatrixWorld();
    if (this.hero) {
      const w = this.w > this.h, a = s[H] + (this.level.hero ?? 0.62) + Math.sin(performance.now() / 9000) * 0.12, d = w ? 6.8 : 5.9;
      c.fov = 42; c.up.set(0, 1, 0); c.position.set(s[X] - Math.sin(a) * d - 0.4, w ? 1.9 : 2.2, s[Z] - Math.cos(a) * d - 1); c.lookAt(s[X], 0.9, s[Z] - 1); c.layers.set(0); c.layers.enable(EXTERIOR);
      if (w) c.setViewOffset(this.w, this.h, -this.w * 0.2, 0, this.w, this.h); else c.setViewOffset(this.w, this.h, 0, this.h * 0.31, this.w, this.h); this.scene.fog.near = this.T.near; this.scene.fog.far = this.T.far;
    } else if (this.top) {
      const high = this.w > this.h ? 21 : 30, k = this.snap ? 1 : 1 - Math.exp(-dt * 5), tx = s[X] * 0.65 + this.level.goal.x * 0.35, tz = s[Z] * 0.65 + this.level.goal.z * 0.35;
      this.topPos.x += (Math.max(s[X] - 8, Math.min(s[X] + 8, tx)) - this.topPos.x) * k; this.topPos.z += (Math.max(s[Z] - 5, Math.min(s[Z] + 5, tz)) - this.topPos.z) * k;
      c.fov = 48; c.position.set(this.topPos.x + j(), high, this.topPos.z + 1.5 + j()); c.up.set(0, 0, -1); c.lookAt(this.topPos.x, 0, this.topPos.z); c.layers.set(0); c.layers.enable(EXTERIOR);
      this.scene.fog.near = 200; this.scene.fog.far = 400;
    } else {
      this.scene.fog.near = this.T.near; this.scene.fog.far = this.T.far;
      c.fov = this.w > this.h ? 58 : 74; c.up.set(0, 1, 0);
      const e = ck.eye; c.position.set(e.x + j() * 0.3, e.y + j() * 0.3, e.z).applyMatrix4(this.car.matrixWorld);
      c.quaternion.copy(this.car.quaternion).multiply(new THREE.Quaternion().setFromEuler(new THREE.Euler(this.look.pitch - 0.1 + j() * 0.06, this.look.yaw + 0.03, j() * 0.06, 'YXZ')));
      c.layers.set(0); c.layers.enable(INTERIOR);
    }
    this.snap = false;
    this.sign.position.y = 2.35 + Math.sin(performance.now() / 500) * 0.05;
    c.updateProjectionMatrix();
    r.shadowMap.needsUpdate = true;
    if (this.inside) for (const m of [...this.mirrors].reverse()) { r.setRenderTarget(m.rt); r.clear(); r.render(this.scene, m.cam); }
    r.setRenderTarget(null); r.clear(); r.render(this.scene, c);
    if (this.inside) { r.clearDepth(); r.render(this.hud, this.hudCam); }
  }
}

// Rounded rectangle in units of its height. Mirror faces get their picture flipped left to right.
function rounded(aspect, h, radius, grow = 0, flip = false) {
  const a = aspect / 2 + grow, b = h / 2 + grow, r = radius + grow, s = new THREE.Shape();
  s.moveTo(-a + r, -b); s.lineTo(a - r, -b); s.quadraticCurveTo(a, -b, a, -b + r); s.lineTo(a, b - r); s.quadraticCurveTo(a, b, a - r, b); s.lineTo(-a + r, b); s.quadraticCurveTo(-a, b, -a, b - r); s.lineTo(-a, -b + r); s.quadraticCurveTo(-a, -b, -a + r, -b);
  const g = new THREE.ShapeGeometry(s, 8), p = g.attributes.position, uv = g.attributes.uv;
  if (flip) for (let i = 0; i < p.count; i++) uv.setXY(i, 0.5 - p.getX(i) / aspect, 0.5 + p.getY(i) / h);
  return g;
}
