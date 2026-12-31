// Keyboard, touch and pointer turned into three numbers: wheel, throttle, brake.
const KEYS = { ArrowLeft: 'left', KeyA: 'left', ArrowRight: 'right', KeyD: 'right', ArrowUp: 'go', KeyW: 'go', ArrowDown: 'back', KeyS: 'back', Space: 'brake', KeyQ: 'lookL', KeyE: 'lookR' };

export class Input {
  constructor(canvas, wheel, pedals) {
    this.held = new Set(); this.clear(); this.drag = { yaw: 0, pitch: 0, on: false };
    addEventListener('keydown', e => { const k = KEYS[e.code]; if (!k || e.ctrlKey || e.metaKey || e.altKey) return; if (this.live) e.preventDefault(); this.held.add(k); });
    addEventListener('keyup', e => this.held.delete(KEYS[e.code]));
    addEventListener('blur', () => this.held.clear());
    for (const p of pedals) {
      const k = p.dataset.pedal, off = () => { this.held.delete(k); p.classList.remove('down'); };
      p.addEventListener('pointerdown', e => { e.preventDefault(); try { p.setPointerCapture(e.pointerId); } catch {} this.held.add(k); p.classList.add('down'); });
      for (const t of ['pointerup', 'pointercancel', 'lostpointercapture']) p.addEventListener(t, off);
      p.addEventListener('contextmenu', e => e.preventDefault());
    }
    const angle = e => { const b = wheel.getBoundingClientRect(); return Math.atan2(e.clientY - b.top - b.height / 2, e.clientX - b.left - b.width / 2); };
    let last = null;
    wheel.addEventListener('pointerdown', e => { e.preventDefault(); wheel.setPointerCapture(e.pointerId); last = angle(e); this.gripping = true; });
    wheel.addEventListener('pointermove', e => { if (last === null) return; const a = angle(e), d = Math.atan2(Math.sin(a - last), Math.cos(a - last)); last = a; this.steer = Math.max(-1, Math.min(1, this.steer - d / 2.4)); });
    for (const t of ['pointerup', 'pointercancel']) wheel.addEventListener(t, () => { last = null; this.gripping = false; });
    let from = null;
    canvas.addEventListener('pointerdown', e => { from = [e.clientX, e.clientY]; canvas.setPointerCapture(e.pointerId); this.drag.on = true; });
    canvas.addEventListener('pointermove', e => { if (!from) return; this.drag.yaw = (from[0] - e.clientX) / 220; this.drag.pitch = (from[1] - e.clientY) / 400; });
    for (const t of ['pointerup', 'pointercancel']) canvas.addEventListener(t, () => { from = null; this.drag = { yaw: 0, pitch: 0, on: false }; });
  }
  clear() { this.held.clear(); this.steer = 0; this.throttle = 0; this.latch = null; this.gripping = false; }
  read(v, dt) {
    const h = this.held, side = (h.has('left') ? 1 : 0) - (h.has('right') ? 1 : 0), go = (h.has('go') ? 1 : 0) - (h.has('back') ? 1 : 0);
    if (side) this.steer = Math.max(-1, Math.min(1, this.steer + side * dt * (side * this.steer < 0 ? 2.6 : 1.5)));
    // Let go of a rolling car's wheel and it straightens itself; a parked car's wheel stays put.
    else if (!this.gripping) this.steer -= Math.sign(this.steer) * Math.min(Math.abs(this.steer), Math.abs(v) * 0.42 * dt);
    let brake = h.has('brake') ? 1 : 0, want = 0;
    if (go) {
      // The pedal against your motion is the brake. It only changes direction after a full stop.
      if (go * v < -0.02) { this.latch = go; brake = Math.max(brake, 0.8); this.pause = 0.22; }
      else if (this.latch === go && (this.pause -= dt) > 0) brake = 1;
      else { this.latch = null; want = go; }
    } else this.latch = null;
    this.throttle += Math.max(-dt * 6, Math.min(dt * 1.7, want - this.throttle));
    if (want <= 0) this.throttle = want < 0 ? Math.max(-1, Math.min(0, this.throttle) - 0) : 0;
    if (want < 0) this.reverse = Math.min(1, (this.reverse ?? 0) + dt * 1.7); else this.reverse = 0;
    return [this.steer, want < 0 ? -this.reverse : this.throttle, brake];
  }
}
