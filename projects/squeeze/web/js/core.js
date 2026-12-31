// Thin wrapper over the Blood/WASM simulation core. All driving rules live in core/sim.blood.
import { WASM_BASE64 } from './core-wasm.js';

export const STATE = 32, OBS = 6, ZONE = 6, MOVER = 16, DEBRIS = 16;
// Indices into the car state array (see core/sim.blood).
export const X = 0, Z = 1, H = 2, V = 3, STEER = 4, SLOPE = 5, BRAKE = 6, SLIP = 7, JOLT = 8, TRAIL = 19, WHEELS = 24;
export const RAD = Math.PI / 180;

// Distances are measured from the rear axle, as on a real car, and match the 3D models.
// `axle` is where the rear axle sits behind the model's middle; `eye` is the driver's head in the model.
export const VEHICLES = {
  hatch: { name: 'Hatchback', model: 'hatch', wheelbase: 2.42, front: 3.26, rear: 0.76, halfW: 0.82, lock: 36, accel: 3.4, vmax: 30, vrev: 4, brake: 7.5, height: 1.4, axle: 1.25, eye: [-0.35, 1.12, 0.06], color: '#c22a1e' },
  sedan: { name: 'Saloon', model: 'sedan', wheelbase: 2.6, front: 3.5, rear: 1.28, halfW: 0.87, lock: 38, accel: 3.0, vmax: 30, vrev: 4, brake: 7, height: 1.45, axle: 1.11, eye: [-0.37, 1.13, -0.03], color: '#b3a886' },
  suv: { name: 'Off-roader', model: 'safari', wheelbase: 2.95, front: 3.89, rear: 0.71, halfW: 0.97, lock: 38, accel: 3.0, vmax: 27, vrev: 3.6, brake: 7, height: 2.1, axle: 1.59, eye: [-0.4, 1.62, 0.05], cab: true, color: '#c9b13a' },
  taxi: { name: 'Taxi', model: 'taxi', wheelbase: 3.04, front: 4.07, rear: 1.31, halfW: 0.94, lock: 40, accel: 3.2, vmax: 30, vrev: 4, brake: 7, height: 1.5, axle: 1.38, eye: [-0.38, 1.17, -0.12], color: '#cfdc4a' },
  van: { name: 'Parcel truck', model: 'pickup', scale: 1.265, wheelbase: 2.53, front: 3.41, rear: 0.89, halfW: 0.92, lock: 38, accel: 2.5, vmax: 24, vrev: 3.4, brake: 6.5, height: 2.25, axle: 1.26, eye: [-0.4, 1.72, -0.95], cab: true, color: '#ddd8cc' },
  ambulance: { name: 'Ambulance', model: 'ambulance', wheelbase: 4.0, front: 4.69, rear: 1.91, halfW: 1.14, lock: 42, accel: 3.2, vmax: 32, vrev: 3.6, brake: 6.5, height: 2.6, axle: 1.39, eye: [-0.48, 1.62, -1.35], cab: true, color: '#e8e6e0' },
  bus: { name: 'School bus', model: 'bus', wheelbase: 5.34, front: 7.9, rear: 2.9, halfW: 1.26, lock: 46, accel: 1.9, vmax: 23, vrev: 2.6, brake: 5.5, height: 3.3, axle: 2.5, eye: [-0.62, 1.95, -4.45], cab: true, color: '#f0b11e' },
  lorry: { name: 'Lorry', model: 'lorry', wheelbase: 3.47, front: 4.95, rear: 1.4, halfW: 1.25, lock: 44, accel: 1.8, vmax: 23, vrev: 2.4, brake: 5, height: 4.1, axle: -3.15, eye: [-0.6, 2.55, -6.75], cab: true, color: '#e0a11c', tow: { axle: 8.35, hitch: 0.2, nose: 1.25, tail: 3.06, halfW: 1.25 } },
};

export async function loadCore() {
  const bytes = Uint8Array.from(atob(WASM_BASE64), c => c.charCodeAt(0));
  const { instance } = await WebAssembly.instantiate(bytes, {});
  const e = instance.exports;
  e.__wasm_call_ctors?.();
  return e;
}

export class Sim {
  constructor(core, vehicle, { obstacles = [], zones = [], movers = [], lanes = [], start = { x: 0, z: 0, r: 0 } }) {
    this.e = core;
    this.blocks = [];
    this.nObs = obstacles.length; this.nZone = zones.length; this.nMover = movers.length;
    this.pS = this.alloc(STATE); this.pO = this.alloc(obstacles.length * OBS);
    this.pZ = this.alloc(zones.length * ZONE); this.pM = this.alloc(movers.length * MOVER);
    this.pB = this.alloc(5); this.nLane = lanes.length; this.pL = this.alloc(lanes.length); if (lanes.length) this.view(this.pL, lanes.length).set(lanes);
    this.initial = { obs: obstacles.flat(), zones: zones.flat(), movers: movers.flat() };
    this.vehicle = vehicle;
    this.reset(start);
  }
  alloc(n) {
    if (!n) return 0;
    const p = this.e.blood_alloc(n * 8, 16) >>> 0;
    if (!p) throw new Error('simulation core is out of memory');
    this.blocks.push([p, n * 8]);
    return p;
  }
  free() { for (const [p, n] of this.blocks) this.e.blood_free(p, n); this.blocks = []; }
  view(p, n) { return new Float64Array(this.e.memory.buffer, p, n); }
  get s() { return this.view(this.pS, STATE); }
  get obs() { return this.view(this.pO, this.nObs * OBS); }
  get movers() { return this.view(this.pM, this.nMover * MOVER); }
  reset({ x, z, r }) {
    const v = this.vehicle, s = this.s;
    s.fill(0);
    s[X] = x; s[Z] = z; s[H] = r * RAD;
    s.set([v.wheelbase, v.front, v.rear, v.halfW, v.lock * RAD, v.accel, v.vmax, v.vrev], 10); s[BRAKE] = v.brake; s[TRAIL] = s[H];
    if (v.tow) { s[18] = v.tow.axle; s.set([v.tow.hitch, v.tow.nose, v.tow.tail, v.tow.halfW], 20); }
    if (this.nObs) this.obs.set(this.initial.obs);
    if (this.nZone) this.view(this.pZ, this.nZone * ZONE).set(this.initial.zones);
    if (this.nMover) this.movers.set(this.initial.movers);
  }
  // Put the car somewhere else without disturbing the traffic.
  place({ x, z, r }) { const s = this.s; s[X] = x; s[Z] = z; s[H] = s[TRAIL] = r * RAD; s[V] = s[STEER] = s[SLIP] = s[JOLT] = s[SLOPE] = 0; }
  // 0 = clear, n > 0 = crashed into obstacle n-1, n < 0 = scuffed obstacle -n-1.
  step(steer, throttle, brake, dt) {
    if (this.nMover) this.e.omd_movers(this.pM, this.nMover * MOVER, this.pL, this.nLane, this.pO, this.nObs * OBS, this.pS, STATE, dt);
    return this.e.omd_step(this.pS, STATE, this.pO, this.nObs * OBS, this.pZ, this.nZone * ZONE, steer, throttle, brake, dt);
  }
  // Clearance in metres from the front (0) or rear (1) half of the car to the nearest obstacle.
  gap(end) { return this.e.omd_gap(this.pS, STATE, this.pO, this.nObs * OBS, end); }
  cornersIn(bay) { this.view(this.pB, 5).set(bay); return this.e.omd_corners_in(this.pS, STATE, this.pB, 5); }
}

// Loose pieces after an impact. Layout in core/sim.blood.
export class Debris {
  constructor(core, n) { this.e = core; this.n = n; this.p = core.blood_alloc(n * DEBRIS * 8, 16) >>> 0; this.clear(); }
  get a() { return new Float64Array(this.e.memory.buffer, this.p, this.n * DEBRIS); }
  clear() { const a = this.a; a.fill(0); for (let i = 0; i < this.n; i++) { a[i * DEBRIS + 6] = 1; a[i * DEBRIS + 15] = 1; } }
  set(i, { p, v, w, r, bounce = 0.3 }) { this.a.set([...p, 0, 0, 0, 1, ...v, ...w, r, bounce, 0], i * DEBRIS); }
  step(dt) { this.e.omd_debris?.(this.p, this.n * DEBRIS, dt); }
}
