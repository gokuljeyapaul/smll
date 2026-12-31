// Draws a level: driver's seat with three working mirrors, or straight down from above.
import * as THREE from '../vendor/three.module.min.js';
import { prop, cabin, mat, canvasTexture, stripes, box } from './models.js';
import { gather, farOf, Fleet, vehicleOf, MODEL_OF } from './assets.js';
import { drawTown, drawPass, drawPlots, metres, scaled, NEAR } from './scenery.js';
import { Sky } from './sky.js';
import { PROPS } from './level.js';
import { WetRoad, Fire, Finish, Breakage, rain } from './fx.js';
import { dent } from './carbody.js';
import { X, Z, H, V, STEER, SLOPE, TRAIL, WHEELS, RAD, MOVER } from './core.js';

const EXTERIOR = 1, INTERIOR = 2;
const THEMES = {
  street: { sky: ['#8fc3dc', '#f7dfb8'], fog: '#f1dcb9', near: 40, far: 120, sun: '#ffe2ae', power: 3.1, dir: [-14, 17, 12], fill: ['#cfe6f2', '#a98a68', 1.1], ground: '#c8a983', road: '#67646a' },
  lot: { sky: ['#7fbbe0', '#e9efe9'], fog: '#e3e9e4', near: 45, far: 130, sun: '#fff1d2', power: 3.2, dir: [12, 20, 10], fill: ['#d5e9f5', '#9c927f', 1.2], ground: '#bfae92', road: '#6f6d70' },
  wet: { sky: ['#8c9aa6', '#cfd3d0'], fog: '#c3c9c8', near: 22, far: 85, sun: '#f2f1ea', power: 1.2, dir: [8, 20, 9], fill: ['#d7e0e6', '#7c776e', 1.9], ground: '#8f8069', road: '#5a5b61', wet: 0.9, rain: 0.6 },
  night: { sky: ['#0b1630', '#3b3a58'], fog: '#28304a', near: 18, far: 85, sun: '#9db8ff', power: 0.7, dir: [-9, 18, 8], fill: ['#6d82b4', '#3d3328', 0.95], ground: '#7a6a58', road: '#4c4b52', night: true },
  storm: { sky: ['#0a1220', '#2c3444'], fog: '#222b3a', near: 14, far: 62, sun: '#a9bbdd', power: 0.6, dir: [7, 18, 9], fill: ['#7d90b2', '#3a3430', 1.15], ground: '#5d5449', road: '#434349', night: true, wet: 1, rain: 1 },
  clear: { sky: ['#2f6db3', '#c6dcea'], fog: '#c3d6e2', near: 110, far: 620, sun: '#fff0d6', power: 3.6, dir: [-16, 24, 14], fill: ['#bcd7ee', '#7f7a68', 0.7], cover: 0.5, cloud: ['#ffffff', '#a9b8c8'] },
  dusk: { sky: ['#3a4f86', '#f2b27a'], fog: '#d9ab8a', near: 70, far: 480, sun: '#ffb066', power: 2.9, dir: [-22, 7.5, 9], fill: ['#a7a9cc', '#7d6350', 0.75], cover: 0.6, cloud: ['#ffc9a0', '#75698a'], dim: true },
  rain: { sky: ['#6d7a86', '#b4bcc0'], fog: '#a9b2b6', near: 30, far: 260, sun: '#eef1f2', power: 1.0, dir: [8, 22, 9], fill: ['#c3ced6', '#6f6d66', 1.25], wet: 0.9, rain: 0.7, cover: 0.95, cloud: ['#a9b2b8', '#6f7a84'], dim: true },
  nightfall: { sky: ['#070d1f', '#28304c'], fog: '#1d2742', near: 40, far: 330, sun: '#a9c0ff', power: 1.15, dir: [-9, 18, 8], fill: ['#7285bd', '#3a3530', 1.35], night: true, cover: 0.42, cloud: ['#2c3550', '#10162a'] },
  mist: { sky: ['#a9b9c3', '#dfe3e0'], fog: '#d5dad8', near: 8, far: 135, sun: '#fff3dc', power: 1.7, dir: [-18, 12, 12], fill: ['#dbe5ea', '#8d897c', 1.2], cover: 0.8, cloud: ['#eceeea', '#c3ccd0'], mist: true, dim: true },
  tempest: { sky: ['#0b111c', '#2a313d'], fog: '#1d2430', near: 14, far: 150, sun: '#b4c6e6', power: 0.9, dir: [7, 18, 9], fill: ['#7f90b5', '#3a3632', 1.5], night: true, wet: 1, rain: 1, cover: 1, cloud: ['#2b3340', '#10151e'] },
  basement: { sky: ['#34383c', '#34383c'], fog: '#34383c', near: 16, far: 46, sun: '#fff4dc', power: 0.9, dir: [2, 14, 3], fill: ['#e9efe9', '#6f6a60', 1.25], ground: '#83807a', road: '#83807a' },
};

import { Phone } from './phone.js';
export class View {
  constructor(canvas, core) {
    const r = this.r = new THREE.WebGLRenderer({ canvas, antialias: true, stencil: false, powerPreference: 'high-performance' });
    r.shadowMap.enabled = true; r.shadowMap.type = THREE.PCFSoftShadowMap; r.shadowMap.autoUpdate = false;
    r.toneMapping = THREE.ACESFilmicToneMapping; r.toneMappingExposure = 1.05; r.autoClear = false;
    this.cam = new THREE.PerspectiveCamera(60, 1, 0.06, 1200); this.sky = new Sky(); this.chase = false;
    this.soft = this.software(); this.wet = new WetRoad(); this.finish = new Finish(); this.broken = new Breakage(core); this.fires = []; this.quality = this.software() ? 0 : matchMedia('(pointer: coarse)').matches ? 1 : 3; this.slow = 0; this.still = matchMedia('(prefers-reduced-motion: reduce)').matches; this.lit = true;
    this.look = { yaw: 0, pitch: 0 }; this.shake = 0; this.top = this.hero = false; this.topPos = new THREE.Vector3(); this.marks = [];
    this.hud = new THREE.Scene(); this.hudCam = new THREE.OrthographicCamera(0, 1, 1, 0, -10, 10);
    this.mirrors = [['centre', 26, 3.5], ['left', 34, 1.45], ['right', 34, 1.45]].map(([name, fov, aspect]) => {
      const rt = new THREE.WebGLRenderTarget(name === 'centre' ? 672 : 384, name === 'centre' ? 192 : 265, { type: THREE.HalfFloatType, samples: this.soft ? 0 : 4 });
      const cam = new THREE.PerspectiveCamera(fov, aspect, 0.06, 500);
      cam.layers.enable(name === 'centre' ? 0 : EXTERIOR);
      const g = new THREE.Group();
      const shell = new THREE.Mesh(rounded(aspect, 1, 0.24, 0.075), new THREE.MeshBasicMaterial({ color: '#17181a', toneMapped: false }));
      const face = new THREE.Mesh(rounded(aspect, 1, 0.2, 0, true), new THREE.MeshBasicMaterial({ map: rt.texture, fog: false }));
      face.position.z = 1; g.add(shell, face); this.hud.add(g);
      return { name, rt, cam, g, aspect };
    });
    this.resize();
  }
  // No graphics card, so every pixel is drawn by the processor: start at the lowest detail.
  software() { const gl = this.r.getContext(), x = gl.getExtension('WEBGL_debug_renderer_info'); return /swiftshader|llvmpipe|softpipe|basic render|software/i.test(gl.getParameter(x ? x.UNMASKED_RENDERER_WEBGL : gl.RENDERER)); }
  resize() {
    const c = this.r.domElement, w = c.clientWidth || innerWidth, h = c.clientHeight || innerHeight;
    const ratio = Math.min(devicePixelRatio || 1, [0.5, 0.85, 1.25, 2][this.quality]); this.r.setPixelRatio(ratio); this.r.setSize(w, h, false);
    const W = Math.round(w * ratio), Hh = Math.round(h * ratio); this.finish.resize(W, Hh, this.quality > 1 ? 4 : 0, this.quality === 0); this.wet.resize(W, Hh);
    this.w = w; this.h = h; this.cam.aspect = w / h;
    Object.assign(this.hudCam, { right: w, top: h }); this.hudCam.updateProjectionMatrix();
    const wide = w > h, cw = Math.min(w * (wide ? 0.3 : 0.4), 430), sh = Math.min(h * (wide ? 0.21 : 0.13), wide ? 170 : w * 0.215 / this.mirrors.find(m => m.name === 'left').aspect), pad = Math.max(12, w * 0.014, parseFloat(getComputedStyle(document.getElementById('top')).left) || 0);
    for (const m of this.mirrors) {
      m.cam.far = [140, 220, 340, 500][this.quality]; m.cam.updateProjectionMatrix();
      const k = m.name === 'centre' ? cw / m.aspect : sh; m.g.scale.set(k, k, 1);
      const y = wide ? h * 0.57 : h - 126 - sh / 2;
      m.g.position.set(m.name === 'centre' ? w / 2 : m.name === 'left' ? pad + sh * m.aspect / 2 + 6 : w - pad - sh * m.aspect / 2 - 6, m.name === 'centre' ? h - k / 2 - (wide ? 14 : 126) : y, 0);
    }
  }
  // Fetch the models and surfaces a street needs, then build it.
  async load(level, built, tell) {
    const want = new Set([built.vehicle.model, 'arms']); if (built.vehicle.cab) want.add('cab');
    built.things.forEach((t, i) => { t.model ??= { car: ['hatch', 'modern', 'sedan', 'classic'][i % 4], suv: 'safari', auto: 'auto', bike: 'bike' }[t.t]; if (t.model) { const m = MODEL_OF[t.model]; want.add(m); if (farOf(m)) want.add(farOf(m)); } if (t.t === 'cow') want.add('cow'); });
    for (const b of built.buildings ?? []) want.add('b_' + b.m); if (built.map === 'town') for (const m of ['t_birch', 't_ash', 't_beech', 's_lamp', 's_bench', 's_hydrant']) want.add(m); else if (built.map === 'pass') want.add('t_pine'); else { if (built.things.some(t => t.t === 'building')) for (const m of ['brick', 'villa', 'corner', 'loft', 'old']) want.add('b_' + m); if (built.things.some(t => t.t === 'tree')) want.add('t_ash'); if (built.things.some(t => t.t === 'lamp')) want.add('s_lamp'); }
    const run = this.run = (this.run ?? 0) + 1, art = await gather([...want], built.map === 'town' ? ['road', 'pavement', 'grass', 'stone'] : built.map === 'pass' ? ['road', 'hill', 'rock', 'stone'] : ['road', 'pavement', 'hill', 'stone'], tell); if (run !== this.run) return false;
    this.build(level, built, art); return true;
  }
  build(level, built, art) {
    this.bay = this.sign = null; this.scene?.traverse(o => { if (!o.isInstancedMesh && !o.userData.shared) o.geometry?.dispose(); else o.dispose?.(); });
    this.halos = [];
    const T = this.T = THEMES[level.theme] ?? THEMES.street, s = this.scene = new THREE.Scene();
    this.level = level; this.built = built; this.art = art; this.far = !!built.map; this.sky.set(T); s.add(this.sky.mesh);
    s.fog = new THREE.Fog(T.fog, T.near, T.far);
    s.environment = this.sky.light(this.r); s.environmentIntensity = T.night ? 0.9 : level.theme === 'basement' ? 0.5 : 0.85;
    s.add(new THREE.HemisphereLight(...T.fill));
    const sun = this.sun = new THREE.DirectionalLight(T.sun, T.power);
    sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.03;
    const reach = this.far ? 46 : 22; Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 1, far: 190 }); s.add(sun, sun.target);

    // A fixed set of lamps, moved to wherever they matter most, so shaders never recompile mid-drive.
    this.pool = Array.from({ length: 4 }, () => { const l = new THREE.PointLight('#ffc27a', 0, 15, 1.7); s.add(l); return l; }); this.sources = []; this.fires = [];
    const beam = this.beam = new THREE.SpotLight('#fff0d0', 0, this.far ? 70 : 34, 0.5, 0.6, 1.25); beam.castShadow = true; beam.shadow.mapSize.set(1024, 1024); beam.shadow.bias = -0.002; beam.shadow.camera.near = 0.4; s.add(beam, beam.target);
    this.brakeGlow = new THREE.PointLight('#ff2a18', 0, 7, 1.8); s.add(this.brakeGlow);
    this.wet.u.uWet.value = T.wet ?? 0; this.wet.u.uRain.value = T.rain ?? 0; this.wet.setPools((level.zones ?? []).filter(z => z.t === 'water'));
    if (T.rain) s.add(this.drops = rain(Math.round(1700 * T.rain))); else this.drops = null;
    this.broken.clear(); s.add(this.broken.group);
    if (built.map === 'town') drawTown(s, built, art, this.wet, T.night); else if (built.map === 'pass') drawPass(s, built, art, this.wet); else {
      this.flat(0, 0, 500, 500, 0, -0.03, new THREE.MeshStandardMaterial({ ...scaled(art.surfaces.hill, 6), color: T.ground, roughness: 1 }), true);
      level.ground.forEach((p, i) => {
        const paved = p.t === 'concrete' && level.theme !== 'basement';
        this.flat(p.x, p.z, p.w, p.l, p.r, -0.02 + i * 0.004, this.wet.material({ ...scaled(art.surfaces[paved ? 'pavement' : 'road'], paved ? 3 : 5), color: paved ? '#cfcabf' : '#9a9a9e', roughness: 0.95 }), true);
        if (p.t === 'road') this.centreLine(p);
      });
      drawPlots(s, built.things, art, T.night);
    }
    for (const b of level.bays ?? []) for (let i = 0; i <= b.n; i++) this.flat(b.x + (i - 0.5) * b.w, b.z, 0.09, b.l, 0, 0.006, mat('#efeadb'));
    for (const z of level.zones ?? []) this.zone(z);
    this.goal(level.goal);
    this.tall = [];
    this.fleet = new Fleet(art.models, built.things); s.add(this.fleet.group); this.still0 = built.things.map(p => [p.x, 0, p.z, (p.r ?? 0) * RAD, 0]);
    this.things = built.things.map((p, i) => {
      const a = (p.r ?? 0) * RAD, night = T.night || T.dim; let g = null;
      if (p.t === 'cow') g = this.cow(art.models.cow);
      else if (p.t === 'tree' && !built.map) g = vehicleOf(art.models.t_ash, 0.7).group;
      else if (p.t === 'lamp' && !built.map) { g = new THREE.Group(); const l = vehicleOf(art.models.s_lamp).group; l.rotation.y = -Math.PI / 2; g.add(l); }
      else if (!p.model && !['tree', 'lamp', 'building', 'stone', 'rail', 'bench'].includes(p.t) && !(p.t === 'wall' && p.h <= 2)) g = prop(p);
      if (g) { g.position.set(p.x, built.map ? 0.0 : 0, p.z); g.rotation.y = a; s.add(g); if (g.userData.tall || p.t === 'tree' || p.t === 'lamp') this.tall.push(g); }
      if (p.t === 'lamp' && T.night) this.sources.push({ p: new THREE.Vector3(p.x - Math.sin(a) * 1.2, 4.7, p.z - Math.cos(a) * 1.2), c: '#ffc27a', i: built.map ? 60 : 34 });
      if (p.t === 'brazier') { const f = new Fire(0.62); f.u.uPower.value = 1; f.mesh.position.set(p.x, 0.62, p.z); s.add(f.mesh); this.fires.push(f); this.sources.push({ p: new THREE.Vector3(p.x, 1.35, p.z), c: '#ff8a35', i: 16, fire: f }); }
      if (p.mover && p.model && p.model !== 'trailer' && night) { const h = new THREE.Group(); h.position.set(p.x, 0, p.z); this.headlamps(h, p); s.add(h); (this.halos ??= []); this.halos[i] = h; }
      return g;
    });
    this.wreck = new Fire(0.95); s.add(this.wreck.mesh); this.fires.push(this.wreck); this.wreckLight = { p: new THREE.Vector3(), c: '#ff7a2a', i: 30, fire: this.wreck }; this.sources.push(this.wreckLight);
    this.roof = null; if (level.theme === 'basement') this.ceiling();
    const v = built.vehicle;
    this.car = new THREE.Group(); this.car.rotation.order = 'YXZ'; s.add(this.car); this.rolled = 0;
    // The same car twice over: from outside, and, if the model has a cabin, from the driver's seat.
    this.body = vehicleOf(art.models[v.model], v.scale ?? 1); this.shell = this.body.group; this.shell.position.z = -v.axle; this.shell.traverse(o => { o.layers.set(EXTERIOR); if (!v.cab) o.layers.enable(INTERIOR); }); this.dents = []; this.car.add(this.shell);
    if (v.color === '#c22a1e') this.shell.traverse(o => { if (/PaintClean/.test(o.material?.name)) { o.material = o.material.clone(); o.material.metalness = 0.4; o.material.roughness = 0.28; } });
    this.glow = new THREE.Mesh(new THREE.PlaneGeometry(9, 26).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ map: canvasTexture(128, 256, c => { const im = c.createImageData(128, 256); for (let y = 0; y < 256; y++) for (let x = 0; x < 128; x++) { const far = 1 - y / 256, w = 0.2 + far * 0.75, u = Math.abs(x / 64 - 1) / w, a = Math.max(0, 1 - u * u) ** 2 * Math.min(1, far * 9) * (1 - far) ** 1.4 * 0.62, k = (y * 128 + x) * 4; im.data[k] = 255; im.data[k + 1] = 230; im.data[k + 2] = 186; im.data[k + 3] = a * 255; } c.putImageData(im, 0, 0); }), blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3 })); this.glow.position.set(0, 0.05, -v.front - 11.5); this.car.add(this.glow);
    this.trailer = null; if (v.tow) { const t = vehicleOf(art.models[v.model], 1, { trailer: true }); this.trailer = new THREE.Group(); this.trailer.rotation.order = 'YXZ'; t.group.position.z = -(5.04 - v.tow.axle); t.group.traverse(o => o.layers.set(EXTERIOR)); this.trailer.add(t.group); this.trailer.userData = t; s.add(this.trailer); }
    this.cockpit = cabin(v, art.models, this.body); this.phone ??= new Phone(); this.cockpit.group.add(this.phone.group); this.phone.group.visible = !!built.map; this.phone.seat(this.cockpit.eye, 58, 1.8); this.cockpit.group.traverse(o => o.layers.set(INTERIOR)); this.car.add(this.cockpit.group); this.panes = []; this.car.traverse(o => { if (o.userData.glass) { o.material = o.material.clone(); this.panes.push(o.material); o.userData.opacity = o.material.opacity; } });
    const e = this.cockpit.eye, place = { centre: v.cab ? [0, v.height - 0.35, v.rear + (v.tow ? 13.2 : 0.1), 0, -0.12] : [0, e.y + 0.12, e.z - 0.1, 0, -0.035], left: [-v.halfW - 0.16, e.y - 0.1, e.z - 0.62, -0.2, -0.13], right: [v.halfW + 0.16, e.y - 0.1, e.z - 0.62, 0.2, -0.13] };
    for (const m of this.mirrors) { const [x, y, z, yaw, pitch] = place[m.name]; this.car.add(m.cam); m.cam.position.set(x, y, z); m.cam.rotation.set(pitch, Math.PI + yaw, 0, 'YXZ'); }
    this.marks = []; this.topPos.set(0, 0, 0); s.traverse(o => { if (o.isLight) o.layers.enableAll(); }); this.look.yaw = this.look.pitch = 0; this.snap = this.snap2 = true; this.ignite = 0;
  }
  // A real cow, whose legs swing in the vertex shader as she walks.
  cow(kit) {
    const { group } = vehicleOf(kit), u = { uWalk: { value: 0 }, uStep: { value: 0 } }; group.traverse(o => { if (!o.isMesh) return; o.material = o.material.clone(); o.material.onBeforeCompile = s => { Object.assign(s.uniforms, u); s.vertexShader = s.vertexShader.replace('#include <common>', '#include <common>\nuniform float uWalk,uStep;').replace('#include <begin_vertex>', `#include <begin_vertex>
      float leg=smoothstep(.62,.0,position.y)*step(abs(position.z),.95), ph=uWalk*6.0+(position.x>0.?0.:3.1416)+(position.z>0.?1.571:0.); transformed.z+=sin(ph)*leg*.17*uStep; transformed.y+=max(0.,cos(ph))*leg*.06*uStep; transformed.y+=sin(uWalk*12.)*.008*uStep*(1.-leg); if(position.z<-.75&&position.y>.6){ transformed.y+=sin(uWalk*6.)*.02*uStep; }`); }; });
    const g = new THREE.Group(); g.add(group); group.scale.setScalar(1.25); g.userData.walk = (run, t, going) => { u.uWalk.value = run; u.uStep.value += ((going ? 1 : 0) - u.uStep.value) * 0.05; group.rotation.z = Math.sin(t * 0.9) * 0.006; }; return g;
  }
  flat(x, z, w, l, r, y, m, tiled = false) {
    const g = new THREE.PlaneGeometry(w, l).rotateX(-Math.PI / 2), f = new THREE.Mesh(tiled ? metres(g) : g, m);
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
    } else if (z.t === 'water') return;   // drawn by the road itself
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
  seatPhone() { const wide = this.w > this.h; if (this.cockpit) this.phone.seat(this.cockpit.eye, wide ? 58 : 80, this.w / this.h, this.h < 500); }
  goal(g) {
    for (const o of [this.bay, this.sign]) if (o) o.removeFromParent(); const y = this.built.height?.(g.x, g.z) ?? 0; this.signY = y;
    const t = canvasTexture(256, Math.round(256 * g.l / g.w), (c, w, h) => {
      c.fillStyle = 'rgba(28,98,196,.62)'; c.fillRect(0, 0, w, h); c.strokeStyle = '#fff'; c.lineWidth = 12; c.strokeRect(10, 10, w - 20, h - 20);
      c.fillStyle = '#fff'; c.textAlign = 'center'; c.textBaseline = 'middle';
      if (g.type === 'park') { c.font = '800 150px Overpass, sans-serif'; c.fillText('P', w / 2, h * 0.55); }
      if (g.type === 'reach' || g.nose) for (const y of g.type === 'reach' ? [0.28, 0.5, 0.72] : [0.2]) { c.beginPath(); c.moveTo(w / 2 - 60, h * y + 26); c.lineTo(w / 2, h * y - 26); c.lineTo(w / 2 + 60, h * y + 26); c.lineWidth = 18; c.stroke(); }
    });
    this.bay = this.flat(g.x, g.z, g.w, g.l, g.r, y + 0.03, new THREE.MeshBasicMaterial({ map: t, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4 }));
    if (this.built.height) { const h = (g.r ?? 0) * RAD, k = this.built.height, f = g.l / 2; this.bay.rotation.set(Math.atan((k(g.x - Math.sin(h) * f, g.z - Math.cos(h) * f) - k(g.x + Math.sin(h) * f, g.z + Math.cos(h) * f)) / g.l), h, 0, 'YXZ'); }
    const sign = new THREE.Sprite(new THREE.SpriteMaterial({ fog: false, map: canvasTexture(128, 128, c => {
      c.fillStyle = '#fff'; c.beginPath(); c.roundRect(0, 0, 128, 128, 20); c.fill(); c.fillStyle = '#1c62c4'; c.beginPath(); c.roundRect(7, 7, 114, 114, 15); c.fill();
      c.fillStyle = c.strokeStyle = '#fff'; c.textAlign = 'center'; c.textBaseline = 'middle'; c.font = '800 92px Overpass, sans-serif';
      if (g.type === 'park') c.fillText('P', 64, 70); else { c.lineWidth = 13; c.beginPath(); c.moveTo(64, 100); c.lineTo(64, 32); c.moveTo(34, 60); c.lineTo(64, 30); c.lineTo(94, 60); c.stroke(); }
    }) }));
    sign.scale.setScalar(this.far ? 1.5 : 0.62); sign.position.set(g.x, y + 2.35, g.z); this.scene.add(sign); this.sign = sign;
  }
  ceiling() {
    const c = this.roof = new THREE.Group(), g = this.level.ground[0], tube = new THREE.MeshBasicMaterial({ color: '#fffbe9' });
    c.add(box(g.w, 0.2, g.l, mat('#8f8d86'), 0, 3.1, 0));
    for (let x = -9; x <= 9; x += 4.5) c.add(box(1.5, 0.05, 0.12, tube, x, 2.95, 0));
    for (const y of [-1.9, 1.9]) c.add(box(g.w, 0.14, 0.14, mat('#c3392d'), 0, 2.8, y));
    c.traverse(o => { o.castShadow = false; }); this.scene.add(c);
    for (const x of [-9, -3, 3, 9]) this.sources.push({ p: new THREE.Vector3(x, 2.6, 0), c: '#fff3d6', i: 13, faulty: x === 3 });
  }
  // Oncoming lights: a hot core, a soft halo that faces you, and a pool of light on the road.
  headlamps(g, p) {
    const kind = p.t === 'car' && p.model === 'bike' ? 'bike' : p.t;
    const soft = (r, gg, b) => canvasTexture(64, 64, c => { const l = c.createRadialGradient(32, 32, 0, 32, 32, 32); l.addColorStop(0, `rgba(${r},${gg},${b},1)`); l.addColorStop(0.25, `rgba(${r},${gg},${b},.35)`); l.addColorStop(1, `rgba(${r},${gg},${b},0)`); c.fillStyle = l; c.fillRect(0, 0, 64, 64); });
    const m = this.lampMats ??= { halo: new THREE.SpriteMaterial({ map: soft(255, 236, 200), blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0.75, fog: true }), tail: new THREE.SpriteMaterial({ map: soft(255, 50, 30), blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0.6, fog: true }), pool: new THREE.MeshBasicMaterial({ map: soft(255, 226, 176), blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, opacity: 0.34 }) };
    const w = p.w ?? PROPS[p.t][0], L = p.l ?? PROPS[p.t][1], one = kind === 'auto' || kind === 'bike';
    for (const x of one ? [0] : [-w * 0.33, w * 0.33]) for (const [mt, z, r] of [[m.halo, -L / 2 - 0.12, 0.75], [m.tail, L / 2 + 0.1, 0.5]]) { const q = new THREE.Sprite(mt); q.scale.set(r, r, 1); q.position.set(x, 0.72, z); g.add(q); }
    const pool = new THREE.Mesh(new THREE.PlaneGeometry(4.4, 8).rotateX(-Math.PI / 2), m.pool); pool.position.set(0, 0.035, -L / 2 - 3.4); g.add(pool);
  }
  // Break what was hit, bend the car where it touched, and light the fire if it was a hard one.
  impact(sim, index, speed, sign) {
    const s = sim.s, v = this.built.vehicle, thing = this.built.things[index], o = sim.obs.slice(index * 6, index * 6 + 6), n = this.dents.length;
    // Where the two shapes meet: the car's outline points closest to the obstacle.
    const L = v.front + v.rear, pts = []; for (let i = 0; i <= 10; i++) { const t = i / 10; pts.push([-v.halfW + 2 * v.halfW * t, -v.front], [-v.halfW + 2 * v.halfW * t, v.rear], [-v.halfW, -v.front + L * t], [v.halfW, -v.front + L * t]); }
    const sh = Math.sin(s[H]), ch = Math.cos(s[H]), so = Math.sin(o[4]), co = Math.cos(o[4]), world = ([x, z]) => [s[X] + x * ch + z * sh, s[Z] - x * sh + z * ch];
    const near = pts.map(q => { const [x, z] = world(q), dx = x - o[0], dz = z - o[1], u = dx * co - dz * so, w = dx * so + dz * co; return { q, d: Math.hypot(Math.max(Math.abs(u) - o[2], 0), Math.max(Math.abs(w) - o[3], 0)), u, w }; }), least = Math.min(...near.map(a => a.d)), touch = near.filter(a => a.d < least + 0.12), avg = f => touch.reduce((a, t) => a + f(t), 0) / touch.length;
    const local = [avg(t => t.q[0]), avg(t => t.q[1])], at = world(local), front = local[1] < (v.rear - v.front) / 2, mid = (v.front - v.rear) / 2, inward = [Math.abs(local[0]) > v.halfW * 0.9 ? -Math.sign(local[0]) : 0, 0, Math.abs(local[1] + mid) > L * 0.42 ? (front ? 1 : -1) : 0];
    this.broken.group.position.y = this.wreckY = this.built.height?.(at[0], at[1]) ?? 0;
    const away = [-sh * sign, -ch * sign], depth = Math.min(0.34, 0.05 + speed * 0.035), y = 0.62;
    this.shell.updateMatrixWorld(true); const f = (m, p) => dent(m, p, inward, depth, 0.75);
    this.shell.traverse(m => { if (m.userData.skin) f(m, [local[0], y, local[1] + v.axle]); });
    this.dents.push({ x: local[0] / v.halfW, z: (local[1] + mid) / (L / 2), k: Math.min(1, 0.35 + speed / 9) });
    const base = { seed: 17 + n * 31 + index, away, speed, count: 0 }, hot = speed > 4.2, lamps = mat('#e8f2f6', { roughness: 0.05, metalness: 0.2, transparent: true, opacity: 0.75 });
    // Lamp glass and a strip of bumper always go.
    this.broken.burst({ ...base, at, y: 0.66, half: [0.28, 0.11, 0.05], turn: s[H], count: 16, material: lamps, spread: 1.6 });
    this.broken.burst({ ...base, seed: base.seed + 5, at, y: 0.42, half: [0.4, 0.09, 0.05], turn: s[H], count: 7, material: mat(v.color, { roughness: 0.5 }), spread: 1.4 });
    const deep = Math.min(o[2], o[3]), wide = Math.min(0.95, Math.max(o[2], o[3])), t = thing.t;
    const colour = { wall: '#c9876a', building: thing.c ?? '#d9c48a', pillar: '#c7c4bb', kerb: '#8b8882', cone: '#e8541e', bin: '#2f7a45', bollard: '#f0bf2c', brazier: '#4a3b33', tree: '#6e5440', lamp: '#6b7478', stone: '#77736b', rail: '#b9bfc4', bench: '#6e4a30' }[t] ?? thing.c ?? '#d9d4c5';
    if (t !== 'cow') {
      const solid = ['wall', 'building', 'pillar', 'stone'].includes(t), alongX = o[2] >= o[3], cu = Math.max(-o[2] + wide, Math.min(o[2] - wide, avg(a => a.u))), cw = Math.max(-o[3] + wide, Math.min(o[3] - wide, avg(a => a.w))), thick = solid ? Math.min(deep, 0.09) : Math.min(deep, 0.12), hgt = t === 'kerb' ? 0.08 : t === 'wall' ? Math.min((thing.h ?? 1.6) / 2, 0.62) : solid ? 0.6 : 0.3;
      // The slab that breaks is the face of the thing, facing the car.
      const du = at[0] - o[0], dw = at[1] - o[1], fu = du * co - dw * so, fw = du * so + dw * co, onX = Math.abs(fw) - o[3] > Math.abs(fu) - o[2], cx = onX ? (o[2] > wide ? cu : 0) : Math.sign(fu) * (o[2] - thick), cz = onX ? Math.sign(fw) * (o[3] - thick) : (o[3] > wide ? cw : 0), half = onX ? [Math.min(wide, o[2]), hgt, thick] : [thick, hgt, Math.min(wide, o[3])], p = [o[0] + cx * co + cz * so, o[1] - cx * so + cz * co];
      const back = solid ? -0.45 : 1; this.broken.burst({ ...base, seed: base.seed + 9, at: p, y: hgt + 0.02, half, turn: o[4], count: Math.min(46, 12 + Math.round(speed * 4)), away: [away[0] * back, away[1] * back], material: mat(colour, { roughness: 0.95 }), focus: [0, -0.1, 0], spread: solid ? 1.5 : 1 });
      if (solid) this.crater(p, o[4] + (onX ? (fw > 0 ? 0 : Math.PI) : fu > 0 ? Math.PI / 2 : -Math.PI / 2), hgt, Math.min(wide, onX ? o[2] : o[3]), base.seed, thick + 0.004);
      const small = ['cone', 'bin', 'bollard', 'bike'].includes(t), body = this.things[index]; if (small && body) { const old = [body.position.clone(), body.rotation.clone()]; body.position.x += away[0] * (0.3 + speed * 0.13); body.position.z += away[1] * (0.3 + speed * 0.13); body.position.y += 0.18; body.rotation.set(away[1] * 1.45, body.rotation.y, -away[0] * 1.45); this.broken.holes.push(() => { body.position.copy(old[0]); body.rotation.copy(old[1]); }); }
    }
    if (hot && t !== 'cow') { const fz = front ? -v.front + 0.55 : v.rear - 0.4, [wx, wz] = world([local[0] * 0.55, fz]); const hy = v.eye[1] + this.wreckY; this.wreck.mesh.position.set(wx, front ? hy - 0.45 : this.wreckY + 0.8, wz); this.wreckLight.p.set(wx, hy + 0.5, wz); this.ignite = Math.min(1.25, 0.6 + (speed - 4.2) * 0.16); }
  }
  crater(p, turn, y, wide, seed, out) {
    const s = new THREE.Shape(); for (let i = 0; i < 22; i++) { const a = i / 22 * Math.PI * 2, r = 0.62 + 0.36 * Math.abs(Math.sin(seed + i * 2.7)); s[i ? 'lineTo' : 'moveTo'](Math.cos(a) * r * wide, Math.sin(a) * r * y * 0.92); }
    const m = new THREE.Mesh(new THREE.ShapeGeometry(s), mat('#5d4c43', { roughness: 1, side: 2, polygonOffset: true, polygonOffsetFactor: -2 })); m.position.set(p[0] + Math.sin(turn) * out, y + (this.wreckY ?? 0), p[1] + Math.cos(turn) * out); m.rotation.y = turn; m.receiveShadow = true; this.scene.add(m); this.broken.holes.push(() => this.scene.remove(m));
  }
  // New attempt: rubble swept up, fire out. Dents stay.
  tidy() { this.broken.clear(); this.ignite = 0; if (this.wreck) this.wreck.u.uPower.value = 0; }
  lights(s, t, braking) {
    this.glow.visible = this.lit && !!(this.T.night || this.T.dim); this.glow.material.opacity = this.T.night ? 1 : 0.35;
    const v = this.built.vehicle, sh = Math.sin(s[H]), ch = Math.cos(s[H]), up = this.car.position.y, tip = Math.tan(this.car.rotation.x), at = (x, y, z) => [s[X] + x * ch + z * sh, y + up - z * tip, s[Z] - x * sh + z * ch], dim = this.T.night || this.T.dim || this.level.theme === 'basement', far = this.far ? 26 : 11;
    this.beam.intensity = dim && this.lit ? (this.far ? (this.T.night ? 900 : 120) : 46) : 0; this.beam.position.set(...at(0, 0.78, -v.front + 0.25)); this.beam.target.position.set(...at(0, -0.3, -v.front - far));
    this.brakeGlow.intensity = braking ? 5 : dim ? 0.9 : 0; this.brakeGlow.position.set(...at(0, 0.8, v.rear + 0.35));
    const near = this.sources.filter(q => !q.fire || q.fire.u.uPower.value > 0.02).sort((a, b) => a.p.distanceToSquared(this.car.position) - b.p.distanceToSquared(this.car.position) + ((b === this.wreckLight) - (a === this.wreckLight)) * 1e4);
    this.pool.forEach((l, i) => { const q = near[i]; if (!q) { l.intensity = 0; return; } const buzz = q.faulty && Math.sin(t * 3.1) + Math.sin(t * 7.7) + Math.sin(t * 23) > 1.2 ? 0.08 : 1; l.position.copy(q.p); if (q.fire) l.position.x += Math.sin(t * 13) * 0.05; l.color.set(q.c); l.intensity = q.i * (q.fire ? q.fire.flicker : 1) * buzz; });
  }
  // Watch the clock and trade detail for smoothness, never the other way round mid-street.
  pace(dt) { if (dt <= 0 || document.hidden || this.fixed) return; const k = Math.min(0.12, dt * 1.2); this.slow += ((dt > 0.026 ? 1 : 0) - this.slow) * k; if (this.slow > 0.7 && this.quality > 0) { this.quality--; this.slow = 0; this.resize(); } }
  mark(s) {
    if (this.far) return; const w = this.built.vehicle, p = w.front * 0.5, x = s[X] - Math.sin(s[H]) * p, z = s[Z] - Math.cos(s[H]) * p;
    for (const a of [45, -45]) this.marks.push(this.flat(x, z, 0.16, 1.5, a + s[H] / RAD, 0.02, mat('#d3342b', { transparent: true, opacity: 0.75 })));
    while (this.marks.length > 16) this.scene.remove(this.marks.shift());
  }
  get inside() { return !this.top && !this.hero && !this.chase; }
  draw(sim, dt, braking = false) {
    const t = this.t = (this.t ?? 0) + dt; this.pace(dt);
    const s = sim.s, r = this.r, ck = this.cockpit, [fl, fr, rl, rr] = s.subarray(WHEELS, WHEELS + 4), v = this.built.vehicle;
    const high = this.built.height, rise = high ? high(s[X], s[Z]) : 0, tilt = Math.atan(s[SLOPE]);
    this.car.position.set(s[X], rise + (fl + fr + rl + rr) / 4, s[Z]);
    const squat = this.squat = (this.squat ?? 0) * 0.9 + ((s[V] - (this.v0 ?? 0)) / Math.max(dt, 0.004)) * 0.1; this.v0 = s[V];
    this.car.rotation.set(tilt + ((fl + fr) - (rl + rr)) / 2 / v.wheelbase + Math.max(-0.02, Math.min(0.02, squat * 0.003)), s[H], ((fr + rr) - (fl + rl)) / 2 / (v.halfW * 2));
    this.rolled += s[V] * dt; this.body.roll(this.rolled, s[STEER]); ck.drive(s[STEER] / (v.lock * RAD) * 5.2);
    if (this.trailer) { const t = v.tow, hx = s[X] - Math.sin(s[H]) * t.hitch, hz = s[Z] - Math.cos(s[H]) * t.hitch, ax = hx + Math.sin(s[TRAIL]) * t.axle, az = hz + Math.cos(s[TRAIL]) * t.axle, y0 = high ? high(hx, hz) : 0, y1 = high ? high(ax, az) : 0; this.trailer.position.set(hx, y0, hz); this.trailer.rotation.set(Math.atan((y0 - y1) / t.axle), s[TRAIL], 0); this.trailer.userData.roll(this.rolled, 0); }
    const first = sim.nObs - sim.nMover, o = sim.obs, mv = sim.movers, lie = this.pose ??= [0, 0, 0, 0, 0];
    const pose = i => { if (i < first) return this.still0[i]; const q = i * 6, x = o[q], z = o[q + 1], h = o[q + 4]; lie[0] = x; lie[2] = z; lie[3] = h; lie[1] = 0; lie[4] = 0; if (high) { const f = 1.6, a = high(x - Math.sin(h) * f, z - Math.cos(h) * f), b = high(x + Math.sin(h) * f, z + Math.cos(h) * f); lie[1] = (a + b) / 2; lie[4] = Math.atan((a - b) / (2 * f)); } return lie; };
    this.fleet.draw(pose, i => i < first ? 0 : mv[(i - first) * MOVER + 12] * dt, [s[X], s[Z]], this.quality ? Math.min(this.T.far, 330) : 130, [8, 16, 24, 34][this.quality]);
    for (let i = 0; i < sim.nMover; i++) { const k = first + i, g = this.things[k], q = this.halos?.[k]; if (!g && !q) continue; const [x, y, z, h, p] = pose(k), v1 = mv[i * MOVER + 12]; if (q) { q.position.set(x, y, z); q.rotation.set(p, h, 0, 'YXZ'); } if (g) { g.position.set(x, y, z); g.rotation.y = h; g.userData.run = (g.userData.run ?? i * 0.3) + v1 * dt; g.userData.walk?.(g.userData.run, t + i, v1 > 0.02); } }
    for (const [i, g] of this.things.entries()) if (g?.userData.walk && !this.built.things[i].mover) g.userData.walk(0, t + i, false);
    for (const m of this.panes) m.opacity = this.inside ? 0.07 : 0.42; this.sky.u.uTime.value = t;
    this.broken.step(Math.min(dt, 0.033) * 0.75); const w = this.wreck.u; w.uPower.value += ((this.ignite ?? 0) - w.uPower.value) * (1 - Math.exp(-dt * 2.2));
    for (const f of this.fires) { f.update(t); f.u.uSteps.value = [10, 14, 24, 34][this.quality]; f.u.uLight.value = this.T.night ? 0.5 : 2.2; } this.lights(s, t, braking);
    this.wet.u.uTime.value = t; if (this.drops) { this.drops.material.uniforms.uTime.value = t; this.drops.material.uniforms.uAt.value.set(s[X], 0, s[Z]); }
    const k0 = this.far ? 3 : 1, gx = Math.round(s[X] / 2) * 2, gz = Math.round(s[Z] / 2) * 2; this.sun.position.set(gx + this.T.dir[0] * k0, rise + this.T.dir[1] * k0, gz + this.T.dir[2] * k0); this.sun.target.position.set(gx, rise, gz);
    this.shake *= Math.exp(-dt * 7);
    this.cam.clearViewOffset();
    const j = () => (Math.random() - 0.5) * this.shake, c = this.cam;
    for (const g of this.tall) g.scale.y = this.top && !this.hero ? 0.12 : 1;
    if (this.roof) this.roof.visible = (this.hero || !this.top) && this.level.theme === 'basement';
    this.scene.updateMatrixWorld();
    if (this.hero) {
      const w = this.w > this.h, big = (v.front + v.rear) / 4.2, y = rise, a = s[H] + (this.level.hero ?? 0.62) + Math.sin(performance.now() / 9000) * 0.12, d = (w ? 6.2 : 5.9) * (this.far ? big ** 0.8 : 1), mx = s[X] - Math.sin(s[H]) * (this.far ? (v.front - v.rear) / 2 : 0), mz = s[Z] - Math.cos(s[H]) * (this.far ? (v.front - v.rear) / 2 : 1);
      NEAR.value = d * 0.8; c.fov = w ? 42 : 74; c.up.set(0, 1, 0); c.position.set(mx - Math.sin(a) * d - (this.far ? 0 : 0.4), y + (w ? 1.6 : 1.9) * big ** 0.6, mz - Math.cos(a) * d); c.lookAt(mx, y + 0.8 * big ** 0.6, mz); c.layers.set(0); c.layers.enable(EXTERIOR);
      if (w) c.setViewOffset(this.w, this.h, -this.w * 0.2, 0, this.w, this.h); else c.setViewOffset(this.w, this.h, 0, this.h * 0.31, this.w, this.h); this.scene.fog.near = this.T.near; this.scene.fog.far = this.T.far;
    } else if (this.top) {
      NEAR.value = 0;
      const roomy = this.far ? 1.9 : 1, high = rise + (this.w > this.h ? 21 : 30) * roomy, goal = this.far ? { x: s[X] - Math.sin(s[H]) * 24, z: s[Z] - Math.cos(s[H]) * 24 } : this.level.goal, k = this.snap ? 1 : 1 - Math.exp(-dt * 5), tx = s[X] * 0.65 + goal.x * 0.35, tz = s[Z] * 0.65 + goal.z * 0.35;
      this.topPos.x += (Math.max(s[X] - 8, Math.min(s[X] + 8, tx)) - this.topPos.x) * k; this.topPos.z += (Math.max(s[Z] - 5, Math.min(s[Z] + 5, tz)) - this.topPos.z) * k;
      c.fov = 48; c.position.set(this.topPos.x + j(), high, this.topPos.z + 1.5 + j()); c.up.set(0, 0, -1); c.lookAt(this.topPos.x, rise, this.topPos.z); c.layers.set(0); c.layers.enable(EXTERIOR);
      this.scene.fog.near = 600; this.scene.fog.far = 1200;
    } else if (this.chase) {
      NEAR.value = 0.85 * (3.4 + (v.front + v.rear + (v.tow ? 9 : 0)) * 0.95); const l = v.front + v.rear + (v.tow ? 9 : 0), d = 3.4 + l * 0.95, k = this.snap ? 1 : 1 - Math.exp(-dt * 5), yaw = s[H] + this.look.yaw; this.swing = this.snap ? yaw : (this.swing ?? yaw) + Math.atan2(Math.sin(yaw - this.swing), Math.cos(yaw - this.swing)) * k;
      const x = s[X] + Math.sin(this.swing) * d, z = s[Z] + Math.cos(this.swing) * d, y = Math.max(rise, high ? high(x, z) : 0) + 1.2 + v.height * 0.95 - this.look.pitch * 3; this.chaseY = this.snap ? y : (this.chaseY ?? y) + (y - (this.chaseY ?? y)) * k; c.fov = this.w > this.h ? 50 : 68; c.up.set(0, 1, 0); c.position.set(x + j(), this.chaseY + j(), z); c.lookAt(s[X] - Math.sin(s[H]) * 3.5, rise + v.height * 0.62 + s[SLOPE] * 3.5, s[Z] - Math.cos(s[H]) * 3.5); c.layers.set(0); c.layers.enable(EXTERIOR); this.scene.fog.near = this.T.near; this.scene.fog.far = this.T.far;
    } else {
      NEAR.value = 0;
      this.scene.fog.near = this.T.near; this.scene.fog.far = this.T.far;
      this.seatPhone(); c.fov = this.w > this.h ? 58 : 80; c.up.set(0, 1, 0);
      const e = ck.eye; c.position.set(e.x + j() * 0.3, e.y + j() * 0.3, e.z).applyMatrix4(this.car.matrixWorld);
      c.quaternion.copy(this.car.quaternion).multiply(new THREE.Quaternion().setFromEuler(new THREE.Euler(this.look.pitch - (this.w > this.h ? 0.07 : 0.2) + j() * 0.06, this.look.yaw - 0.05, j() * 0.06, 'YXZ')));
      c.layers.set(0); c.layers.enable(INTERIOR);
    }
    this.snap = false;
    this.sign.position.y = this.signY + (this.far ? 4.2 : 2.35) + Math.sin(performance.now() / 500) * 0.05;
    c.updateProjectionMatrix();
    const T = this.scene, cut = this.snap2 ?? true; this.snap2 = false; c.updateMatrixWorld();
    this.count = (this.count ?? 0) + 1; if (this.quality || cut || this.count % 4 === 0) r.shadowMap.needsUpdate = true; this.wet.u.uReflectOn.value = 0;
    // On the lowest setting the side mirrors take turns.
    if (this.inside) { this.turn = (this.turn ?? 0) + 1; for (const m of [...this.mirrors].reverse()) { if (this.turn > 3 && !cut && (this.quality < 3 ? !this.quality && this.count % 3 || ['centre', 'left', 'centre', 'right'][this.turn % 4] !== m.name : m.name !== 'centre' && this.turn % 2 === (m.name === 'left' ? 1 : 0))) continue; r.setRenderTarget(m.rt); r.clear(); r.render(T, m.cam); } }
    const seat = this.inside && c.layers.isEnabled(INTERIOR); if (seat) c.layers.disable(INTERIOR);
    if (this.T.wet && this.quality) this.wet.reflect(r, T, c);
    r.setRenderTarget(this.finish.rt); r.clear(); r.render(T, c); r.setRenderTarget(null); r.clear();
    if (cut) this.finish.ready = false;
    this.finish.u.uBloom.value = this.T.night ? 0.16 : 0.05; this.finish.draw(r, c, this.still || this.hero ? 0 : Math.min(1.6, 0.8 * 0.0167 / Math.max(dt, 0.0167) * 2));
    // The cabin moves with you, so it is drawn after the blur and stays sharp.
    if (seat) { const sky = T.background; T.background = null; c.layers.set(INTERIOR); r.clearDepth(); const env = T.environmentIntensity, fog = T.fog; T.environmentIntensity = this.T.night ? 2.6 : 1.5; T.fog = null; this.sky.mesh.visible = false; r.render(T, c); this.sky.mesh.visible = true; T.environmentIntensity = env; T.fog = fog; T.background = sky; }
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
