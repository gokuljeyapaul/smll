// Thin wrapper over the Blood/WASM simulation core. All driving rules live in core/sim.blood.
import { WASM_BASE64 } from './core-wasm.js';

export const STATE = 32, OBS = 6, ZONE = 6, MOVER = 16, DEBRIS = 16;
// Indices into the car state array (see core/sim.blood).
export const X = 0, Z = 1, H = 2, V = 3, STEER = 4, SLIP = 7, JOLT = 8, WHEELS = 24;
export const RAD = Math.PI / 180;

// Distances are measured from the rear axle, as on a real car.
export const VEHICLES = {
  hatch: { name: 'Hatchback', wheelbase: 2.45, front: 3.2, rear: 0.62, halfW: 0.86, lock: 36, accel: 2.6, vmax: 11, vrev: 3.2, height: 1.5, eye: 1.18, color: '#d8432b' },
  suv: { name: 'SUV', wheelbase: 2.75, front: 3.65, rear: 0.85, halfW: 0.95, lock: 35, accel: 2.5, vmax: 11, vrev: 3.0, height: 1.8, eye: 1.46, color: '#e9e4d6' },
  van: { name: 'Delivery van', wheelbase: 3.1, front: 3.95, rear: 0.95, halfW: 0.97, lock: 37, accel: 2.0, vmax: 9, vrev: 2.6, height: 2.1, eye: 1.62, color: '#f0b429' },
};

export async function loadCore() {
  const bytes = Uint8Array.from(atob(WASM_BASE64), c => c.charCodeAt(0));
  const { instance } = await WebAssembly.instantiate(bytes, {});
  const e = instance.exports;
  e.__wasm_call_ctors?.();
  return e;
}

export class Sim {
  constructor(core, vehicle, { obstacles = [], zones = [], movers = [], start = { x: 0, z: 0, r: 0 } }) {
    this.e = core;
    this.blocks = [];
    this.nObs = obstacles.length; this.nZone = zones.length; this.nMover = movers.length;
    this.pS = this.alloc(STATE); this.pO = this.alloc(obstacles.length * OBS);
    this.pZ = this.alloc(zones.length * ZONE); this.pM = this.alloc(movers.length * MOVER);
    this.pB = this.alloc(5);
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
    s.set([v.wheelbase, v.front, v.rear, v.halfW, v.lock * RAD, v.accel, v.vmax, v.vrev], 10);
    if (this.nObs) this.obs.set(this.initial.obs);
    if (this.nZone) this.view(this.pZ, this.nZone * ZONE).set(this.initial.zones);
    if (this.nMover) this.movers.set(this.initial.movers);
  }
  // 0 = clear, n > 0 = crashed into obstacle n-1, n < 0 = scuffed obstacle -n-1.
  step(steer, throttle, brake, dt) {
    if (this.nMover) this.e.omd_movers(this.pM, this.nMover * MOVER, this.pO, this.nObs * OBS, this.pS, STATE, dt);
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
