// Engine, sensors and bad news, synthesised so there is nothing to download.
export class Audio {
  constructor() { this.on = true; this.nextBeep = 0; }
  start() {
    if (this.ctx) return void this.ctx.resume();
    const C = window.AudioContext || window.webkitAudioContext;
    if (!C) return;
    const c = this.ctx = new C(), out = this.out = c.createGain(); out.gain.value = this.on ? 0.5 : 0; out.connect(c.destination);
    const f = this.filter = c.createBiquadFilter(); f.type = 'lowpass'; f.frequency.value = 260;
    const g = this.engine = c.createGain(); g.gain.value = 0; f.connect(g).connect(out);
    this.osc = [1, 0.5, 1.51].map((k, i) => { const o = c.createOscillator(), a = c.createGain(); o.type = i === 1 ? 'square' : 'sawtooth'; a.gain.value = [0.3, 0.22, 0.08][i]; o.connect(a).connect(f); o.start(); o.k = k; return o; });
    const n = this.noise = c.createBuffer(1, c.sampleRate, c.sampleRate), d = n.getChannelData(0); for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
  }
  mute(m) { this.on = !m; if (this.ctx) this.out.gain.setTargetAtTime(m ? 0 : 0.5, this.ctx.currentTime, 0.03); }
  run(speed, throttle, live) {
    if (!this.ctx) return;
    const t = this.ctx.currentTime, hz = 44 + Math.abs(speed) * 11 % 60 + Math.abs(throttle) * 16;
    for (const o of this.osc) o.frequency.setTargetAtTime(hz * o.k, t, 0.09);
    this.filter.frequency.setTargetAtTime(200 + Math.abs(throttle) * 420 + Math.abs(speed) * 40, t, 0.1);
    this.engine.gain.setTargetAtTime(live ? 0.2 + Math.abs(throttle) * 0.12 : 0, t, 0.12);
  }
  // Closer means quicker; a steady tone means stop.
  sensor(gap) {
    if (!this.ctx || gap > 1.6 || this.ctx.currentTime < this.nextBeep) return;
    this.tone(1150, 0.06, 0.12); this.nextBeep = this.ctx.currentTime + (gap < 0.25 ? 0.07 : 0.1 + gap * 0.36);
  }
  tone(hz, len, vol, type = 'sine', to = hz, at = 0) {
    if (!this.ctx) return;
    const c = this.ctx, t = c.currentTime + at, o = c.createOscillator(), g = c.createGain();
    o.type = type; o.frequency.setValueAtTime(hz, t); o.frequency.exponentialRampToValueAtTime(to, t + len);
    g.gain.setValueAtTime(vol, t); g.gain.exponentialRampToValueAtTime(0.001, t + len); o.connect(g).connect(this.out); o.start(t); o.stop(t + len + 0.02);
  }
  hiss(len, vol, hz) {
    if (!this.ctx) return;
    const c = this.ctx, s = c.createBufferSource(), f = c.createBiquadFilter(), g = c.createGain(); s.buffer = this.noise; f.type = 'bandpass'; f.frequency.value = hz; f.Q.value = 0.6;
    g.gain.setValueAtTime(vol, c.currentTime); g.gain.exponentialRampToValueAtTime(0.001, c.currentTime + len); s.connect(f).connect(g).connect(this.out); s.start(); s.stop(c.currentTime + len);
  }
  crash() { this.hiss(0.7, 1.4, 700); this.hiss(0.25, 1, 3200); this.tone(120, 0.35, 0.9, 'square', 38); }
  scuff() { this.hiss(0.35, 0.5, 1800); }
  thud() { this.tone(80, 0.18, 0.8, 'sine', 40); this.hiss(0.1, 0.4, 300); }
  honk() { for (const h of [392, 494]) { this.tone(h, 0.42, 0.16, 'sawtooth'); this.tone(h, 0.2, 0.12, 'sawtooth', h, 0.55); } }
  ticket() { this.tone(660, 0.12, 0.25, 'triangle'); this.tone(440, 0.24, 0.25, 'triangle', 440, 0.13); }
  blues() { for (let i = 0; i < 4; i++) { this.tone(620, 0.32, 0.14, 'sine', 960, i * 0.64); this.tone(960, 0.32, 0.14, 'sine', 620, i * 0.64 + 0.32); } }
  win() { [523, 659, 784].forEach((h, i) => this.tone(h, 0.28, 0.22, 'triangle', h, i * 0.11)); }
}
